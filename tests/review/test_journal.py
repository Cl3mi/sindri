"""The review journal's pure rules (docs/plans/2026-10-07-hitl-review-grading-design.md §2).

The journal is what grading replays, so its invariants are the grading's:
an event is numbered, typed and self-contained; an undo is a retraction of
the event it undid; and only the NET operations survive a seal."""
import pytest

from app.review.journal import (
    EVENT_TYPES, REGION_REASONS, JournalError, contiguous_seq, net_events,
    validate_event)


def ev(seq, type_, **kw):
    return {"seq": seq, "type": type_, **kw}


def test_vocabulary_is_exactly_the_known_operations():
    assert EVENT_TYPES == {
        "add_row", "delete_row", "move_row", "edit_cell",
        "accept", "unaccept", "confirm_suggestions", "retract",
        "move_target", "set_note", "flag", "scan_read", "delete_region", "set_order"}


@pytest.mark.parametrize("bad", [
    {"type": "accept", "ids": []},                    # no seq
    {"seq": 0, "type": "accept", "ids": []},          # seq starts at 1
    {"seq": "3", "type": "accept", "ids": []},        # seq must be an int
    {"seq": True, "type": "accept", "ids": []},       # bool is not a seq
    {"seq": 1, "type": "teleport"},                   # unknown type
    "not a dict",
    {"seq": 2, "type": "retract"},                    # no target
    {"seq": 2, "type": "retract", "target": "1"},     # target must be an int
    {"seq": 2, "type": "retract", "target": True},    # bool is not a target
    {"seq": 2, "type": "retract", "target": 2},       # target equal to own seq
    {"seq": 2, "type": "retract", "target": 3},       # target above own seq
])
def test_validate_event_rejects_malformed(bad):
    with pytest.raises(JournalError):
        validate_event(bad)


def test_validate_event_accepts_a_wellformed_event():
    validate_event(ev(1, "edit_cell", id="a", field="nominal", old="1", new="2"))


def test_validate_event_accepts_a_wellformed_retract():
    validate_event(ev(2, "retract", target=1))


@pytest.mark.parametrize("bad", [
    {"seq": 1, "type": "edit_cell", "id": "r1", "new": "2"},                  # missing field
    {"seq": 1, "type": "edit_cell", "field": "nominal", "old": "1", "new": "2"},  # missing id
    {"seq": 1, "type": "edit_cell", "id": 5, "field": "nominal", "old": "1", "new": "2"},  # id not str
    # a cell edit must never rewrite review state through a forbidden field
    {"seq": 1, "type": "edit_cell", "id": "r1", "field": "reviewed", "old": "", "new": "yes"},
    {"seq": 1, "type": "edit_cell", "id": "r1", "field": "suggested", "old": "", "new": "yes"},
    {"seq": 1, "type": "edit_cell", "id": "r1", "field": "id", "old": "r1", "new": "r2"},
    {"seq": 1, "type": "edit_cell", "id": "r1", "field": "nominal", "old": 1, "new": "2"},  # old not str
    {"seq": 1, "type": "edit_cell", "id": "r1", "field": "nominal", "old": "1", "new": None},  # new not str
    {"seq": 1, "type": "accept", "ids": 5},                        # ids not a list
    {"seq": 1, "type": "unaccept", "ids": ["a", 5]},                # element not str
    {"seq": 1, "type": "confirm_suggestions", "ids": "a"},          # ids not a list
    {"seq": 1, "type": "flag", "ids": "a"},                         # ids not a list
    {"seq": 1, "type": "flag", "ids": ["a", 5]},                    # element not str
    {"seq": 1, "type": "add_row"},                                  # no row
    {"seq": 1, "type": "add_row", "row": "not a dict"},             # row not a dict
    {"seq": 1, "type": "add_row", "row": {}},                       # row missing id
    {"seq": 1, "type": "add_row", "row": {"id": 5}},                # row id not str
    {"seq": 1, "type": "move_row", "xy": [1, 2]},                   # missing id
    {"seq": 1, "type": "move_row", "id": "r1", "xy": None},         # xy missing/None
    {"seq": 1, "type": "move_row", "id": "r1", "xy": [1, 2, 3]},    # xy wrong length
    {"seq": 1, "type": "move_row", "id": "r1", "xy": [1, "2"]},     # xy element not a number
    {"seq": 1, "type": "move_row", "id": "r1", "xy": [1, True]},    # bool is not a number
    {"seq": 1, "type": "delete_row"},                               # no id
    {"seq": 1, "type": "delete_row", "id": 5},                      # id not str
])
def test_validate_event_rejects_malformed_fields_per_type(bad):
    with pytest.raises(JournalError):
        validate_event(bad)


def test_validate_event_accepts_wellformed_events_of_every_type():
    validate_event(ev(1, "edit_cell", id="r1", field="nominal", old="1", new="2"))
    validate_event(ev(1, "move_row", id="r1", xy=[1, 2.5]))
    validate_event(ev(1, "delete_row", id="r1"))
    validate_event(ev(1, "add_row", row={"id": "r1"}))
    validate_event(ev(1, "accept", ids=["a", "b"]))
    validate_event(ev(1, "unaccept", ids=[]))
    validate_event(ev(1, "flag", ids=["a"]))
    validate_event(ev(1, "confirm_suggestions", ids=["a"]))


def test_contiguous_seq_stops_at_the_first_gap():
    assert contiguous_seq({1, 2, 3, 5}) == 3
    assert contiguous_seq(set()) == 0
    # A seal compacts retracted pairs away, leaving holes BELOW the sealed
    # point; counting must resume from there or the next seal sees a gap.
    assert contiguous_seq({7, 8}, start=6) == 8
    assert contiguous_seq({8}, start=6) == 6


def test_net_events_removes_each_retraction_and_its_target():
    events = [ev(1, "accept", ids=["a"]), ev(2, "edit_cell", id="a", field="nominal", old="1", new="2"),
              ev(3, "retract", target=2), ev(4, "delete_row", id="b")]
    assert [e["seq"] for e in net_events(events)] == [1, 4]


def test_net_events_orders_by_seq_whatever_the_arrival_order():
    events = [ev(2, "delete_row", id="b"), ev(1, "accept", ids=["a"])]
    assert [e["seq"] for e in net_events(events)] == [1, 2]


def test_redo_after_undo_survives_as_a_fresh_event():
    events = [ev(1, "delete_row", id="b"), ev(2, "retract", target=1),
              ev(3, "delete_row", id="b")]
    assert [e["seq"] for e in net_events(events)] == [3]


@pytest.mark.parametrize("events", [
    [ev(1, "retract", target=9)],                                       # unknown target
    [ev(1, "accept", ids=["a"]), ev(2, "retract", target=1),
     ev(3, "retract", target=1)],                                       # retracted twice
])
def test_net_events_refuses_an_inconsistent_journal(events):
    with pytest.raises(JournalError):
        net_events(events)


from app.review.journal import DELETE_REASONS, EDIT_REASONS, NOTE_MAX


def test_move_target_needs_an_id_and_an_ordered_four_number_box():
    validate_event({"seq": 1, "type": "move_target", "id": "r1", "box": [1, 2, 30, 40]})
    for box in ([1, 2, 3], [5, 2, 3, 40], [1, 40, 30, 2], [1, 2, 30, True], "x"):
        with pytest.raises(JournalError):
            validate_event({"seq": 1, "type": "move_target", "id": "r1", "box": box})


def test_set_note_takes_a_bounded_string():
    validate_event({"seq": 1, "type": "set_note", "text": ""})
    validate_event({"seq": 1, "type": "set_note", "text": "x" * NOTE_MAX})
    for text in (None, 3, "x" * (NOTE_MAX + 1)):
        with pytest.raises(JournalError):
            validate_event({"seq": 1, "type": "set_note", "text": text})


def test_reasons_are_closed_vocabularies_and_optional():
    edit = {"seq": 1, "type": "edit_cell", "id": "r", "field": "nominal", "old": "1", "new": "2"}
    validate_event(edit)
    validate_event({**edit, "reason": "misread_digit"})
    with pytest.raises(JournalError):
        validate_event({**edit, "reason": "because"})
    delete = {"seq": 1, "type": "delete_row", "id": "r"}
    validate_event({**delete, "reason": "unballooned_real_dimension"})
    with pytest.raises(JournalError):
        validate_event({**delete, "reason": "misread_digit"})
    # identical to the phase-2 plan's lists (plan C1 decision 6)
    assert EDIT_REASONS == {"misread_digit", "wrong_tolerance", "wrong_char_type",
                            "wrong_sign_or_unit", "other"}
    assert DELETE_REASONS == {"duplicate", "not_a_characteristic",
                              "unballooned_real_dimension", "wrong_region",
                              "empty_extraction", "other"}
    validate_event({**delete, "reason": "empty_extraction"})


def test_coordinates_must_be_finite():
    """A non-finite coordinate is written to events.jsonl and then makes the
    JSON response of /open unserialisable (allow_nan=False), bricking the
    drawing, so the gate must refuse it before it reaches disk."""
    inf, nan = float("inf"), float("nan")
    for box in ([0, 0, inf, inf], [-inf, 0, 1, 1], [0, 0, nan, 5]):
        with pytest.raises(JournalError):
            validate_event({"seq": 1, "type": "move_target", "id": "r1", "box": box})
    for xy in ([inf, 1], [nan, 1]):
        with pytest.raises(JournalError):
            validate_event({"seq": 1, "type": "move_row", "id": "r1", "xy": xy})


SCAN = {"type": "scan_read", "row_id": "r1", "box": [10, 20, 110, 60],
        "text": "12 +0.1", "conf": 0.93, "ms": 412, "empty": False}


def test_scan_read_is_a_log_only_event_with_a_checked_shape():
    validate_event({**SCAN, "seq": 1})
    # An empty read and a failed request are attempts too: no row, no text.
    validate_event({**SCAN, "seq": 2, "row_id": None, "text": "", "conf": None,
                    "empty": True, "failed": True})


def test_scan_read_may_log_the_rotation_that_read_it():
    """Optional and log-only (2026-10-28): which orientation the scan tool
    kept, so the grader can later say whether sideways scans work. Old events
    have none, and replay ignores it either way."""
    for rotation in (0, -90, 90, 180, -45):
        validate_event({**SCAN, "seq": 1, "rotation": rotation})


@pytest.mark.parametrize("bad", [
    {"row_id": 5},                       # id must be a string or null
    {"box": [1, 2, 3]},                  # not 4 numbers
    {"box": [1, 2, 3, "x"]},
    {"text": None},                      # text is a string
    {"text": "x" * 501},                 # bounded, so one event cannot bloat the journal
    {"conf": float("nan")},              # non-finite breaks /open's serialisation
    {"conf": "high"},
    {"ms": -1},
    {"ms": True},
    {"empty": "no"},                     # a real bool
    {"failed": 1},
    {"rotation": "90"},                  # degrees applied to the crop: a finite number
    {"rotation": float("nan")},
    {"rotation": True},
    {"rotation": 361},                   # a real orientation, not an arbitrary number
])
def test_scan_read_refuses_a_malformed_shape(bad):
    with pytest.raises(JournalError):
        validate_event({**SCAN, **bad, "seq": 1})


def test_a_scan_read_survives_its_rows_undo_but_can_never_be_retracted():
    """The log-only exception to 'net operations only': an undone scan is the
    attempt that missed, so the add is compacted away and the attempt stays."""
    events = [ev(1, "scan_read", **{k: v for k, v in SCAN.items() if k != "type"}),
              ev(2, "add_row", row={"id": "r1"}), ev(3, "retract", target=2)]
    assert [e["seq"] for e in net_events(events)] == [1]
    with pytest.raises(JournalError):
        net_events([*events[:1], ev(4, "retract", target=1)])


def test_a_late_reason_pick_nets_to_the_single_explained_edit():
    """The reason card (batch 3) lets a reviewer pick a reason AFTER the edit
    was applied: the client undoes the unexplained edit and applies the same
    edit with the reason (state.js replaceTop). The journal holds edit,
    retract, edit(reason); the net operations, and so the sealed revision and
    the grade, are the one explained edit -- as if it had been picked up front."""
    events = [
        {"seq": 1, "type": "edit_cell", "id": "a", "field": "nominal", "old": "10", "new": "12"},
        {"seq": 2, "type": "retract", "target": 1},
        {"seq": 3, "type": "edit_cell", "id": "a", "field": "nominal", "old": "10", "new": "12",
         "reason": "misread_digit"},
    ]
    net = net_events(events)
    assert [e["seq"] for e in net] == [3]
    assert net[0]["reason"] == "misread_digit"


# B2 (docs/plans/2026-11-28-b2-region-removal-design.md §3): one event removes
# every row a drawn region caught. The ids are explicit -- replay never
# recomputes them from the box -- and the reason is required, from its own set.
GOOD_REGION = {"seq": 1, "type": "delete_region", "box": [10, 20, 300, 400],
               "ids": ["a", "s1"], "reason": "other_article"}


def test_region_reasons_are_their_own_vocabulary():
    """The single-balloon card must never offer 'Second article', and a
    delete_row must never carry a region reason: the sets are disjoint."""
    from app.review.journal import DELETE_REASONS
    assert REGION_REASONS == {"other_article", "excluded_table"}
    assert not REGION_REASONS & DELETE_REASONS


def test_a_wellformed_region_delete_validates():
    validate_event(GOOD_REGION)
    validate_event({**GOOD_REGION, "reason": "excluded_table"})


@pytest.mark.parametrize("patch", [
    {"ids": []},                                # an empty region journals nothing
    {"ids": "a"},                               # not a list
    {"ids": ["a", 5]},                          # element not a string
    {"box": [300, 20, 10, 400]},                # inverted
    {"box": [10, 20, 300]},                     # three numbers
    {"box": [10, 20, 300, float("inf")]},       # non-finite breaks /open forever
    {"box": [True, 20, 300, 400]},              # bool is not a coordinate
    {"reason": None},                           # the reason is required
    {"reason": "duplicate"},                    # a single-delete reason
    {"reason": "second_article"},               # not in the set
])
def test_a_malformed_region_delete_is_refused(patch):
    with pytest.raises(JournalError):
        validate_event({**GOOD_REGION, **patch})


def test_a_region_delete_without_a_reason_key_is_refused():
    bad = {k: v for k, v in GOOD_REGION.items() if k != "reason"}
    with pytest.raises(JournalError):
        validate_event(bad)


def test_a_region_reason_on_a_single_delete_is_refused():
    with pytest.raises(JournalError):
        validate_event({"seq": 1, "type": "delete_row", "id": "a", "reason": "other_article"})


def test_set_order_needs_a_string_id_and_a_string_or_null_anchor():
    """Manual balloon order: "put `id` directly after `after`" (null = first).
    A refused event fails the whole flush, so a malformed one must be caught
    here, at append, rather than stalling the reviewer's journal."""
    validate_event(ev(1, "set_order", id="r1", after="r2"))
    validate_event(ev(1, "set_order", id="r1", after=None))
    for bad in ({"id": "r1"}, {"id": "r1", "after": 3}, {"id": 7, "after": None},
                {"after": "r2"}, {"id": "r1", "after": True}):
        with pytest.raises(JournalError):
            validate_event(ev(1, "set_order", **bad))
