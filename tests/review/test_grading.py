"""Per-session grading (C2 design §Grading). The client's review is the truth:
a grade says what the client did to each proposed row, read from the SEALED
revision (rows + net_events), never from events.jsonl."""
from app.review.grading import GRADES, grade_session


def row(id, **kw):
    base = {"id": id, "pos": 1, "char_type": "Distance", "nominal": "10",
            "upper_tol": "+0.1", "lower_tol": "-0.1", "needs_review": False,
            "suggested": False, "balloon_xy": [100.0, 100.0],
            "target_region": [10.0, 10.0, 50.0, 30.0], "source": "auto"}
    return {**base, **kw}


def sealed(rows, events, mismatch=(), reviewed=()):
    # reviewed_ids must list what the events marked reviewed (accept,
    # confirm_suggestions), or Task 3's replay check reads the seal as
    # inconsistent -- the fixture must be a record the real store could write.
    return {"revision": 1, "rows": rows, "net_events": events,
            "reviewed_ids": list(reviewed), "replay_mismatch_ids": list(mismatch)}


def test_every_proposal_row_gets_exactly_one_grade():
    prop = [row("a"), row("b"), row("c"), row("s1", suggested=True, pos=0),
            row("s2", suggested=True, pos=0), row("s3", suggested=True, pos=0),
            row("s4", suggested=True, pos=0)]
    ev = [
        {"seq": 1, "type": "edit_cell", "id": "b", "field": "nominal",
         "old": "10", "new": "12", "reason": "misread_digit"},
        {"seq": 2, "type": "delete_row", "id": "c", "reason": "duplicate"},
        {"seq": 3, "type": "confirm_suggestions", "ids": ["s1", "s2"]},
        {"seq": 4, "type": "edit_cell", "id": "s2", "field": "upper_tol",
         "old": "+0.1", "new": "+0.2"},
        {"seq": 5, "type": "delete_row", "id": "s3"},
    ]
    final = [row("a"), row("b", nominal="12"),
             row("s1", suggested=False), row("s2", suggested=False, upper_tol="+0.2"),
             row("s4", suggested=True, pos=0)]
    g = grade_session(prop, sealed(final, ev, reviewed=["s1", "s2"]))
    by = {r["id"]: r for r in g["rows"]}
    assert g["ungradable"] is None
    assert {k: by[k]["grade"] for k in by} == {
        "a": "confirmed", "b": "edited", "c": "phantom",
        "s1": "suggestion_confirmed", "s2": "suggestion_edited",
        "s3": "suggestion_deleted", "s4": "suggestion_left"}
    assert by["b"]["fields"] == ["nominal"] and by["b"]["reason"] == "misread_digit"
    assert by["c"]["reason"] == "duplicate"
    assert by["s2"]["fields"] == ["upper_tol"]
    assert set(GRADES) >= {r["grade"] for r in g["rows"]}


def test_an_edit_undone_by_a_second_edit_is_confirmed():
    """Net state decides, not activity: 10 -> 12 -> 10 is still 10."""
    ev = [{"seq": 1, "type": "edit_cell", "id": "a", "field": "nominal", "old": "10", "new": "12"},
          {"seq": 2, "type": "edit_cell", "id": "a", "field": "nominal", "old": "12", "new": "10"}]
    g = grade_session([row("a")], sealed([row("a")], ev))
    assert g["rows"][0]["grade"] == "confirmed"


def test_rows_added_by_the_client_are_missed():
    added = row("m1", source="manual", nominal="5")
    ev = [{"seq": 1, "type": "add_row", "row": added}]
    g = grade_session([row("a")], sealed([row("a"), added], ev))
    assert [m["id"] for m in g["missed"]] == ["m1"]


def test_flagged_is_carried_for_flag_precision():
    g = grade_session([row("a", needs_review=True)],
                      sealed([row("a", needs_review=True)], []))
    assert g["rows"][0]["flagged"] is True


def _edit(seq, field, old, new, reason=None):
    e = {"seq": seq, "type": "edit_cell", "id": "a", "field": field,
         "old": old, "new": new}
    if reason:
        e["reason"] = reason
    return e


def test_a_reason_given_on_an_undone_edit_is_not_blamed_on_another_field():
    """nominal 10 -> 12 (misread_digit) -> 10, then upper_tol edited with no
    reason: the tolerance change must not be recorded as a digit misread."""
    ev = [_edit(1, "nominal", "10", "12", "misread_digit"),
          _edit(2, "nominal", "12", "10"),
          _edit(3, "upper_tol", "+0.1", "+0.2")]
    g = grade_session([row("a")], sealed([row("a", upper_tol="+0.2")], ev))
    r = g["rows"][0]
    assert r["grade"] == "edited" and r["fields"] == ["upper_tol"]
    assert r["reason"] is None


def test_a_single_explained_edit_keeps_its_reason():
    ev = [_edit(1, "nominal", "10", "12", "misread_digit")]
    g = grade_session([row("a")], sealed([row("a", nominal="12")], ev))
    assert g["rows"][0]["reason"] == "misread_digit"


def test_with_two_edited_fields_the_last_explained_edit_gives_the_reason():
    ev = [_edit(1, "nominal", "10", "12"),
          _edit(2, "upper_tol", "+0.1", "+0.2", "wrong_tolerance")]
    g = grade_session([row("a")], sealed([row("a", nominal="12", upper_tol="+0.2")], ev))
    assert g["rows"][0]["reason"] == "wrong_tolerance"


def test_suggestion_edit_reason_belongs_to_its_field_too():
    s = row("s", suggested=True, pos=0)
    ev = [{"seq": 1, "type": "edit_cell", "id": "s", "field": "nominal",
           "old": "10", "new": "12", "reason": "misread_digit"},
          {"seq": 2, "type": "edit_cell", "id": "s", "field": "nominal",
           "old": "12", "new": "10"},
          {"seq": 3, "type": "edit_cell", "id": "s", "field": "lower_tol",
           "old": "-0.1", "new": "-0.2"},
          {"seq": 4, "type": "confirm_suggestions", "ids": ["s"]}]
    g = grade_session([s], sealed([row("s", lower_tol="-0.2")], ev, reviewed=["s"]))
    r = g["rows"][0]
    assert r["grade"] == "suggestion_edited" and r["reason"] is None


def test_explicit_review_is_recorded_apart_from_silence():
    ev = [{"seq": 1, "type": "accept", "ids": ["a"]}]
    g = grade_session([row("a"), row("b")],
                      sealed([row("a"), row("b")], ev, reviewed=["a"]))
    by = {r["id"]: r for r in g["rows"]}
    assert by["a"]["reviewed"] is True and by["b"]["reviewed"] is False


from app.review.grading import iou


def test_iou_basics():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0
    assert abs(iou([0, 0, 10, 10], [5, 0, 15, 10]) - 1 / 3) < 1e-9
    assert iou(None, [0, 0, 1, 1]) is None


def test_placement_is_measured_against_the_proposal_not_the_events():
    """Events carry only the NEW position (C1 decision 8); the old one is the
    proposal's, so displacement is proposal -> sealed final."""
    ev = [{"seq": 1, "type": "move_row", "id": "a", "xy": [130.0, 140.0]},
          {"seq": 2, "type": "move_target", "id": "a", "box": [10.0, 10.0, 50.0, 30.0]}]
    final = [row("a", balloon_xy=[130.0, 140.0])]
    g = grade_session([row("a")], sealed(final, ev))
    r = g["rows"][0]
    assert r["bubble_px"] == 50.0           # (30, 40) -> 50
    assert r["anchor_iou"] == 1.0 and r["anchor_moved"] is False


def test_a_deleted_row_has_no_placement():
    g = grade_session([row("a")], sealed([], [{"seq": 1, "type": "delete_row", "id": "a"}]))
    assert g["rows"][0]["bubble_px"] is None and g["rows"][0]["anchor_iou"] is None


def test_iou_of_a_degenerate_or_inverted_box_is_none():
    assert iou([0, 0, 0, 10], [0, 0, 10, 10]) is None
    assert iou([0, 0, 10, 10], [5, 5, 5, 5]) is None
    assert iou([10, 0, 0, 10], [0, 0, 10, 10]) is None
    assert iou([0, 10, 10, 0], [0, 0, 10, 10]) is None


def test_a_moved_anchor_is_a_move_with_partial_overlap():
    final = [row("a", target_region=[20.0, 10.0, 60.0, 30.0])]
    r = grade_session([row("a")], sealed(final, []))["rows"][0]
    assert r["anchor_moved"] is True
    assert abs(r["anchor_iou"] - 0.6) < 1e-9  # 600 / (800 + 800 - 600)


def test_a_missing_final_balloon_is_none_not_zero():
    final = [row("a", balloon_xy=None)]
    r = grade_session([row("a")], sealed(final, []))["rows"][0]
    assert r["bubble_px"] is None


def test_a_drag_that_settles_back_within_ui_rounding_is_not_a_move():
    """settleBox rounds a journaled box to 0.1 px, so a drag returned to its
    start can land 0.1 px off; that is rounding, not a correction."""
    final = [row("a", target_region=[10.1, 10.0, 50.0, 29.9])]
    r = grade_session([row("a")], sealed(final, []))["rows"][0]
    assert r["anchor_moved"] is False


def test_a_moved_unconfirmed_suggestion_has_no_placement():
    """Moving a tray suggestion that was never confirmed is not a correction
    to a delivered balloon."""
    p = row("s", suggested=True)
    final = [row("s", suggested=True, balloon_xy=[300.0, 300.0],
                 target_region=[20.0, 10.0, 60.0, 30.0])]
    r = grade_session([p], sealed(final, []))["rows"][0]
    assert r["grade"] == "suggestion_left"
    assert r["bubble_px"] is None and r["anchor_iou"] is None
    assert r["anchor_moved"] is False


def test_a_seal_that_recorded_a_replay_mismatch_is_ungradable():
    g = grade_session([row("a")], sealed([row("a")], [], mismatch=["a"]))
    assert g["ungradable"] == "replay_mismatch"


def test_a_seal_whose_rows_disagree_with_replay_is_ungradable():
    """The sealed rows say 12, but no event changed the value: a record we
    cannot explain is never graded (design §Reconciliation)."""
    g = grade_session([row("a")], sealed([row("a", nominal="12")], []))
    assert g["ungradable"] == "replay_disagrees"


def test_ungradable_still_lists_rows_so_counts_reconcile():
    g = grade_session([row("a")], sealed([row("a")], [], mismatch=["a"]))
    assert len(g["rows"]) == 1


def test_a_consistent_seal_is_gradable():
    ev = [{"seq": 1, "type": "accept", "ids": ["a"]}]
    g = grade_session([row("a")], sealed([row("a")], ev, reviewed=["a"]))
    assert g["ungradable"] is None


def test_a_malformed_journal_is_reported_not_raised():
    """An event missing its keys (or a retract that should have been netted
    away) must not crash a whole campaign grade. Only the exception TYPE is
    kept: its text can quote a client value."""
    for ev in ([{"seq": 1, "type": "edit_cell"}],
               [{"seq": 1, "type": "retract", "target": 0}],
               [{"seq": 1}]):
        g = grade_session([row("a")], sealed([row("a")], ev))
        assert g["ungradable"] == "replay_error"
        assert len(g["rows"]) == 1


def test_a_stored_mismatch_stays_the_reason_even_when_the_journal_is_malformed():
    """The recorded cause wins over the one we would find ourselves, and
    reason extraction on the same bad events must not raise."""
    bad = [{"seq": 1, "type": "edit_cell", "id": "a"}]
    g = grade_session([row("a")], sealed([row("a")], bad, mismatch=["a"]))
    assert g["ungradable"] == "replay_mismatch"
    assert len(g["rows"]) == 1


def test_an_edit_with_a_reason_but_no_seq_is_reported_not_raised():
    ev = [{"type": "edit_cell", "id": "a", "field": "nominal",
           "old": "10", "new": "12", "reason": "misread_digit"}]
    g = grade_session([row("a")], sealed([row("a", nominal="12")], ev))
    assert g["ungradable"] == "replay_error"
    assert len(g["rows"]) == 1


def test_a_fieldless_edit_on_an_unknown_id_is_reported_not_raised():
    """replay skips an id it does not hold, so only reason extraction sees it."""
    ev = [{"seq": 1, "type": "edit_cell", "id": "zz"}]
    g = grade_session([row("a")], sealed([row("a")], ev))
    assert g["ungradable"] == "replay_error"
    assert len(g["rows"]) == 1


def test_sealed_rows_without_an_id_are_reported_not_raised():
    g = grade_session([row("a"), row("b")], sealed([{"nominal": "10"}], []))
    assert g["ungradable"] == "replay_error"
    assert [r["id"] for r in g["rows"]] == ["a", "b"]


def test_a_reviewer_flag_is_recorded_apart_from_the_pipelines():
    """Move-to-Review is the reviewer's own doubt about a delivered row. It is
    not the pipeline's flag (`flagged` stays the proposal's, or flag precision
    would credit the reviewer's judgement to the policy), so it has its own
    field, and it only ever marks balloons."""
    proposal = [row("a"), row("b", needs_review=True), row("c"),
                row("s", suggested=True)]
    final = [row("a", needs_review=True), row("b", needs_review=True), row("c"),
             row("s", suggested=True)]
    g = grade_session(proposal, sealed(final, [
        {"seq": 1, "type": "flag", "ids": ["a", "b", "s", "ghost"]}]))
    by = {r["id"]: r for r in g["rows"]}
    assert [by[i]["manual_flag"] for i in "abcs"] == [True, True, False, False]
    assert [by[i]["flagged"] for i in "abcs"] == [False, True, False, False]


def _scan(seq, row_id, empty=False, failed=False, text="12", ms=300):
    e = {"seq": seq, "type": "scan_read", "row_id": row_id, "box": [10, 10, 50, 30],
         "text": text, "conf": 0.9, "ms": ms, "empty": empty}
    if failed:
        e["failed"] = True
    return e


def test_every_scan_attempt_is_graded_by_what_became_of_its_row():
    """Hybrid scan logging (review UX plan task 5): the grade is derived from
    what the reviewer did next, so no extra click is asked of them. The five
    outcomes partition the attempts, and an UNDONE scan (its add compacted out
    of the net journal, its scan_read kept) is the attempt that missed."""
    add = lambda seq, rid: {"seq": seq, "type": "add_row",
                            "row": row(rid, source="manual", nominal="12")}
    events = [
        _scan(1, "s1"), add(2, "s1"),                               # kept, untouched
        _scan(3, "s2"), add(4, "s2"),                               # kept, edited + box moved
        {"seq": 5, "type": "edit_cell", "id": "s2", "field": "nominal", "old": "12",
         "new": "13", "reason": "misread_digit"},
        {"seq": 6, "type": "move_target", "id": "s2", "box": [10, 10, 50, 60]},
        _scan(7, "s3", empty=True, text=""), add(8, "s3"),          # kept, then deleted
        {"seq": 9, "type": "delete_row", "id": "s3", "reason": "empty_extraction"},
        _scan(10, "s4"),                                            # its add was undone
        _scan(11, None, empty=True, failed=True, text="", ms=900),  # the request failed
        add(12, "t1"),                                              # typed by hand, no scan
    ]
    final = [row("a"), row("s1", source="manual", nominal="12"),
             row("s2", source="manual", nominal="13", target_region=[10, 10, 50, 60]),
             row("t1", source="manual", nominal="12")]
    g = grade_session([row("a")], sealed(final, events))
    assert g["ungradable"] is None
    scans = g["scans"]
    assert [s["outcome"] for s in scans] == ["untouched", "edited", "deleted", "undone", "failed"]
    s1, s2, s3, s4, s5 = scans
    assert s2["fields"] == ["nominal"] and s2["reason"] == "misread_digit"
    assert s2["box_moved"] is True and 0 < s2["box_iou"] < 1
    assert s1["box_moved"] is False and s1["fields"] == []
    assert s3["reason"] == "empty_extraction" and s3["empty"] is True
    assert s4["row_id"] == "s4" and s5["row_id"] is None and s5["ms"] == 900
    # The client's manual adds split by how they got there.
    assert {m["id"]: m["via"] for m in g["missed"]} == {"s1": "scan", "s2": "scan", "t1": "typed"}


def test_a_session_without_scans_grades_with_an_empty_scan_list():
    g = grade_session([row("a")], sealed([row("a")], []))
    assert g["scans"] == []


def test_a_flagged_suggestion_is_graded_as_a_suggestion():
    """Stage-3 drops fire on flagged rows, so a tray row can have
    needs_review. Its grade is still a suggestion_* one, and the record keeps
    both facts so the digest can keep it out of the flag counts."""
    prop = [row("s1", suggested=True, pos=0, needs_review=True),
            row("s2", suggested=True, pos=0, needs_review=True)]
    ev = [{"seq": 1, "type": "confirm_suggestions", "ids": ["s1"]}]
    g = grade_session(prop, sealed([row("s1", needs_review=True),
                                    row("s2", suggested=True, pos=0, needs_review=True)],
                                   ev, reviewed=["s1"]))
    by = {r["id"]: r for r in g["rows"]}
    assert by["s1"]["grade"] == "suggestion_confirmed" and by["s1"]["flagged"]
    assert by["s2"]["grade"] == "suggestion_left" and by["s2"]["suggested"]


REGION = {"seq": 1, "type": "delete_region", "box": [0.0, 0.0, 60.0, 40.0],
          "ids": ["a", "b", "s"], "reason": "other_article"}


def test_a_region_delete_grades_each_row_with_the_region_reason():
    """B2: a region-removed balloon is still a phantom (it was delivered and
    the client had to remove it), a region-removed suggestion still a
    suggestion_deleted; `region` lets the digest count them apart."""
    prop = [row("a"), row("b", needs_review=True), row("s", suggested=True, pos=0),
            row("k"), row("c")]
    ev = [REGION, {"seq": 2, "type": "delete_row", "id": "c", "reason": "duplicate"}]
    g = grade_session(prop, sealed([row("k")], ev))
    by = {r["id"]: r for r in g["rows"]}
    assert g["ungradable"] is None
    assert [by[i]["grade"] for i in "absk" + "c"] == [
        "phantom", "phantom", "suggestion_deleted", "confirmed", "phantom"]
    assert {by[i]["reason"] for i in "abs"} == {"other_article"}
    assert by["c"]["reason"] == "duplicate"
    assert [by[i]["region"] for i in "absk" + "c"] == [True, True, True, False, False]
    assert g["regions"] == ["other_article"]


def test_a_session_without_regions_lists_none():
    g = grade_session([row("a")], sealed([row("a")], []))
    assert g["regions"] == []
    assert g["rows"][0]["region"] is False


def test_a_scanned_row_removed_by_a_region_is_a_deleted_scan():
    added = row("m1", source="manual")
    ev = [{"seq": 1, "type": "scan_read", "row_id": "m1", "box": [1.0, 2.0, 3.0, 4.0],
           "text": "", "conf": None, "ms": 10, "empty": True},
          {"seq": 2, "type": "add_row", "row": added},
          {"seq": 3, "type": "delete_region", "box": [0.0, 0.0, 9.0, 9.0],
           "ids": ["m1"], "reason": "excluded_table"}]
    g = grade_session([row("a")], sealed([row("a")], ev))
    [s] = g["scans"]
    assert s["outcome"] == "deleted" and s["reason"] == "excluded_table"


def test_a_region_reason_outside_the_vocabulary_lists_as_other():
    """replay does not check reasons and the seal is read raw: a free-text
    word must never reach the digest, so it is named `other`."""
    ev = [{**REGION, "reason": "Ø12 H7"}]
    g = grade_session([row("a")], sealed([row("k")], ev))
    assert g["regions"] == ["other"]


def test_a_reasonless_region_event_is_other_not_a_replay_error():
    ev = [{k: v for k, v in REGION.items() if k != "reason"}]
    g = grade_session([row("a")], sealed([], ev))
    assert g["regions"] == ["other"] and g["ungradable"] is None


def test_a_region_event_with_malformed_ids_is_ungradable_not_a_crash():
    ev = [{**REGION, "ids": 7}]
    g = grade_session([row("a")], sealed([row("a")], ev))
    assert g["ungradable"] == "replay_error"
