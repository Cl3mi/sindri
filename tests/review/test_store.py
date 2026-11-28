"""The durable review record (design §2). Every refusal here exists so that an
incomplete or foreign log is never graded as if it were whole."""
import json
import threading

import pytest

from app.review.store import (
    AlreadyReviewed, JournalGap, JournalInvalid, ReviewStore, StaleWriter, UnknownSession)

SID = "a" * 32


def row(id_, **kw):
    return {"id": id_, "char_type": "Distance", "nominal": "10", "upper_tol": "",
            "lower_tol": "", "balloon_xy": [5.0, 5.0], "suggested": False,
            "needs_review": True, **kw}


def ev(seq, type_, **kw):
    return {"seq": seq, "type": type_, **kw}


@pytest.fixture
def store(tmp_path):
    return ReviewStore(tmp_path / "reviews")


@pytest.fixture
def writer(store):
    return store.create(SID, {"h": 1}, {"rows": [row("a"), row("b")]})


def test_create_writes_header_and_proposal_and_returns_a_token(store, writer):
    d = store.root / SID
    assert json.loads((d / "header.json").read_text()) == {"h": 1}
    assert [r["id"] for r in json.loads((d / "proposal.json").read_text())["rows"]] == ["a", "b"]
    assert len(writer) >= 32


def test_append_is_idempotent_and_reports_the_contiguous_seq(store, writer):
    assert store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(3, "delete_row", id="b")]) == 1
    # A resend of seq 1 is ignored; seq 2 closes the gap.
    assert store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(2, "unaccept", ids=["a"])]) == 3
    lines = (store.root / SID / "events.jsonl").read_text().splitlines()
    assert sorted(json.loads(l)["seq"] for l in lines) == [1, 2, 3]


def test_append_refuses_a_stale_writer(store, writer):
    with pytest.raises(StaleWriter):
        store.append(SID, "not-the-token", [ev(1, "accept", ids=["a"])])


def test_append_refuses_an_unknown_session(store):
    with pytest.raises(UnknownSession):
        store.append("b" * 32, "t", [])


def test_append_refuses_a_malformed_event_and_writes_nothing(store, writer):
    with pytest.raises(JournalInvalid):
        store.append(SID, writer, [ev(1, "accept", ids=["a"]), {"seq": 2, "type": "teleport"}])
    assert not (store.root / SID / "events.jsonl").exists()


def test_seal_refuses_a_gap(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(3, "delete_row", id="b")])
    with pytest.raises(JournalGap):
        store.seal(SID, writer, 3, [row("a")], ["a"])


def test_seal_refuses_events_beyond_the_final_seq(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(2, "delete_row", id="b")])
    with pytest.raises(JournalInvalid):
        store.seal(SID, writer, 1, [row("a"), row("b")], ["a"])


def test_seal_writes_a_revision_compacts_the_journal_and_checks_replay(store, writer):
    store.append(SID, writer, [
        ev(1, "accept", ids=["a"]),
        ev(2, "delete_row", id="b"),
        ev(3, "retract", target=2),        # the reviewer undid the delete
    ])
    out = store.seal(SID, writer, 3, [row("a"), row("b")], ["a"])
    assert out == {"revision": 1, "replay_ok": True}
    sealed = json.loads((store.root / SID / "sealed" / "r1.json").read_text())
    assert sealed["final_seq"] == 3
    assert [e["seq"] for e in sealed["net_events"]] == [1]
    assert sealed["replay_mismatch_ids"] == []
    assert sealed["reviewed_ids"] == ["a"]
    # Net operations only are retained (operator decision): the raw journal
    # is rewritten to its net form.
    lines = (store.root / SID / "events.jsonl").read_text().splitlines()
    assert [json.loads(l)["seq"] for l in lines] == [1]


def test_seal_records_a_replay_mismatch_instead_of_hiding_it(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    out = store.seal(SID, writer, 1, [row("a", nominal="99"), row("b")], ["a"])
    assert out == {"revision": 1, "replay_ok": False}
    sealed = json.loads((store.root / SID / "sealed" / "r1.json").read_text())
    assert sealed["replay_mismatch_ids"] == ["a"]


def test_a_second_seal_continues_after_compaction_holes(store, writer):
    store.append(SID, writer, [ev(1, "delete_row", id="b"), ev(2, "retract", target=1)])
    store.seal(SID, writer, 2, [row("a"), row("b")], [])
    # seqs 1-2 are gone after compaction; seq 3 must still count as contiguous.
    assert store.append(SID, writer, [ev(3, "accept", ids=["a"])]) == 3
    assert store.seal(SID, writer, 3, [row("a"), row("b")], ["a"])["revision"] == 2


def test_create_again_before_any_seal_starts_over(store, writer):
    # An untouched, unsealed session (e.g. a retried extraction before any
    # review happened) may be replaced outright.
    w2 = store.create(SID, {"h": 2}, {"rows": [row("a")]})
    assert w2 != writer
    assert not (store.root / SID / "events.jsonl").exists()


def test_create_refuses_to_wipe_a_session_with_events(store, writer):
    # Once the reviewer has acted, a re-extraction must not silently erase
    # their work -- only a brand new session id may replace it.
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    with pytest.raises(JournalInvalid):
        store.create(SID, {"h": 2}, {"rows": [row("a")]})


def test_create_refuses_to_overwrite_a_sealed_session(store, writer):
    store.seal(SID, writer, 0, [row("a"), row("b")], [])
    with pytest.raises(JournalInvalid):
        store.create(SID, {"h": 2}, {"rows": []})


def test_append_tolerates_a_torn_trailing_line(store, writer):
    # A crash mid-append can only tear the LAST line, and that batch was
    # never acknowledged to the client, so it resends exactly this event.
    d = store.root / SID
    (d / "events.jsonl").write_text(
        json.dumps(ev(1, "accept", ids=["a"])) + "\n"
        + json.dumps(ev(2, "unaccept", ids=["a"])) + "\n"
        + '{"seq": 3, "type": "delete_row", "id": "b"'  # no closing brace, no newline
    )
    assert store.append(SID, writer, [ev(3, "delete_row", id="b")]) == 3
    assert store.seal(SID, writer, 3, [row("a")], [])["replay_ok"] is True


def test_a_malformed_middle_line_is_corruption_not_a_crash(store, writer):
    # Only the LAST line is forgiven; a broken line buried earlier in the
    # file was never the tail of an in-flight write and means the log
    # cannot be trusted.
    d = store.root / SID
    (d / "events.jsonl").write_text(
        json.dumps(ev(1, "accept", ids=["a"])) + "\n"
        + "not json at all\n"
        + json.dumps(ev(3, "delete_row", id="b")) + "\n"
    )
    with pytest.raises(JournalInvalid):
        store.append(SID, writer, [])


def test_concurrent_appends_of_the_same_batch_land_exactly_once(store):
    # FastAPI serves sync endpoints on a thread pool, and the UI's pagehide
    # beacon can race a normal flush for the same session; without a lock,
    # two threads can both read the same "have" set and both write the same
    # seq, duplicating a line (and, for a retract, corrupting net_events).
    # The race is probabilistic -- it passed about half the time on a single
    # try during development -- so it is looped over many fresh sessions:
    # a missing lock then fails near-certainly instead of flaking.
    events = [ev(1, "accept", ids=["a"]), ev(2, "unaccept", ids=["a"]),
              ev(3, "delete_row", id="b")]
    for i in range(25):
        sid = format(i, "032x")
        w = store.create(sid, {"h": i}, {"rows": [row("a"), row("b")]})
        barrier = threading.Barrier(2)
        results = []

        def go():
            barrier.wait()
            results.append(store.append(sid, w, events))

        threads = [threading.Thread(target=go) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert results == [3, 3]
        lines = [l for l in
                 (store.root / sid / "events.jsonl").read_text(encoding="utf-8").split("\n")
                 if l.strip()]
        assert sorted(json.loads(l)["seq"] for l in lines) == [1, 2, 3]
        assert store.seal(sid, w, 3, [row("a")], ["a"])["revision"] == 1


def test_append_survives_a_line_separator_character_in_a_value(store, writer):
    # str.splitlines() also breaks on U+2028/U+2029/U+0085 and others, which
    # an edit_cell's free-text value can legitimately contain. A single
    # valid JSON line holding one must not be sliced into fragments that
    # then fail to parse as a corrupt middle or last line.
    store.append(SID, writer, [
        ev(1, "edit_cell", id="a", field="nominal", old="x", new="1\u20280"),
        ev(2, "accept", ids=["a"]),
    ])
    assert store.append(SID, writer, [ev(3, "accept", ids=["b"])]) == 3
    out = store.seal(SID, writer, 3, [row("a", nominal="1\u20280"), row("b")], ["a", "b"])
    assert out == {"revision": 1, "replay_ok": True}


def test_a_trailing_special_whitespace_char_does_not_look_torn(store, writer):
    # Same bug from the other end: a torn-tail check built on splitlines()
    # can see a value ending in one of these characters as a fragment and
    # silently delete an already-acknowledged event.
    store.append(SID, writer, [ev(1, "edit_cell", id="a", field="nominal", old="x", new="x\x85y")])
    assert store.append(SID, writer, [ev(2, "accept", ids=["a"])]) == 2
    lines = [l for l in
             (store.root / SID / "events.jsonl").read_text(encoding="utf-8").split("\n")
             if l.strip()]
    assert len(lines) == 2
    assert json.loads(lines[0])["new"] == "x\x85y"


def test_repair_preserves_a_complete_line_missing_its_trailing_newline(store, writer):
    # A crash can also leave a COMPLETE line simply missing its "\n" (the
    # write returned before the separator landed). The old torn-tail check
    # only looked at whether the last line parsed, so it let this one through
    # unrepaired; the next append then ran straight onto it with no
    # separator, merging two JSON objects into one unparsable line -- which
    # then looked torn in turn and was erased, losing BOTH events.
    d = store.root / SID
    (d / "events.jsonl").write_text(json.dumps(ev(1, "accept", ids=["a"])), encoding="utf-8")
    assert store.append(SID, writer, [ev(2, "unaccept", ids=["a"])]) == 2
    assert store.seal(SID, writer, 2, [row("a"), row("b")], [])["revision"] == 1


def test_check_writer_handles_a_missing_writer_file(store, writer):
    (store.root / SID / "writer").unlink()
    with pytest.raises(StaleWriter):
        store.append(SID, writer, [])


def test_check_writer_refuses_a_non_string_token(store, writer):
    with pytest.raises(StaleWriter):
        store.append(SID, None, [])


def test_seal_refuses_a_non_int_final_seq(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    with pytest.raises(JournalInvalid):
        store.seal(SID, writer, "1", [row("a"), row("b")], ["a"])


def test_seal_refuses_a_final_seq_below_what_is_already_sealed(store, writer):
    # With no events pending, the older "events beyond final_seq" guard is
    # vacuous (there is nothing to be beyond it), so a regressive final_seq
    # could otherwise sail through and mint a bogus second revision.
    store.seal(SID, writer, 0, [row("a"), row("b")], [])
    with pytest.raises(JournalInvalid):
        store.seal(SID, writer, -1, [row("a"), row("b")], [])


def test_fsync_dir_does_not_raise_on_a_real_directory(tmp_path):
    # Smoke test for the helper itself -- the durability it buys (a rename
    # surviving power loss) is not observable from within one process, so
    # this only confirms it is wired up and safe to call.
    from app.review.store import _fsync_dir
    _fsync_dir(tmp_path)


def test_a_structurally_complete_but_invalid_event_is_corruption(store, writer):
    # json.loads("{}") succeeds -- a crash mid-append can only tear an
    # in-flight write into an INCOMPLETE fragment, never leave behind a
    # complete, syntactically valid object that is simply the wrong shape.
    # So this is external corruption, not something to forgive even though
    # it parses, and not something whose position (first/middle/last)
    # should matter.
    d = store.root / SID
    (d / "events.jsonl").write_text(
        json.dumps(ev(1, "accept", ids=["a"])) + "\n"
        + "{}\n"
        + json.dumps(ev(3, "delete_row", id="b")) + "\n",
        encoding="utf-8")
    with pytest.raises(JournalInvalid):
        store.append(SID, writer, [])


def test_events_reads_a_raw_line_separator_char_written_with_ensure_ascii_false(store, writer):
    # Isolates the READ side of C1 alone: even a line some other writer (or
    # an older version of this code) wrote with ensure_ascii=False, with the
    # separator character raw rather than escaped, must still be read back
    # as one whole event -- _events splits only on "\n".
    d = store.root / SID
    line = json.dumps(
        ev(1, "edit_cell", id="a", field="nominal", old="x", new="1 0"), ensure_ascii=False)
    (d / "events.jsonl").write_text(line + "\n", encoding="utf-8")
    events = store._events(d)
    assert len(events) == 1
    assert events[0]["new"] == "1 0"


def test_seal_refuses_a_corrupted_proposal_cleanly(store, writer):
    # A pre-existing bad record on disk (corruption, or a proposal.json
    # written by a different format/version) must come back as a clean 422,
    # never an unhandled KeyError -- seal() is reachable from the API and an
    # unhandled exception there is a 500 for the rest of the session.
    d = store.root / SID
    (d / "proposal.json").write_text(json.dumps({"rows": [{"not_id": "a"}]}), encoding="utf-8")
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    with pytest.raises(JournalInvalid):
        store.seal(SID, writer, 1, [row("a")], ["a"])


def test_create_is_not_blocked_by_an_empty_sealed_directory(store, writer):
    # A crash right after mkdir(sealed) but before any revision file lands
    # must not permanently lock the session as "sealed" -- _revisions counts
    # files on disk, not directory existence.
    (store.root / SID / "sealed").mkdir()
    w2 = store.create(SID, {"h": 2}, {"rows": [row("a")]})
    assert w2 != writer


# ----- reopen (batch design §3) -----------------------------------------

def test_open_rotates_the_writer_so_the_older_tab_is_refused(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    opened = store.open(SID)
    assert opened["writer"] != writer
    with pytest.raises(StaleWriter):
        store.append(SID, writer, [ev(2, "accept", ids=["b"])])
    assert store.append(SID, opened["writer"], [ev(2, "accept", ids=["b"])]) == 2


def test_open_returns_the_proposal_the_net_events_and_the_last_seq(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(2, "delete_row", id="b"),
                               ev(3, "retract", target=2)])
    opened = store.open(SID)
    assert [r["id"] for r in opened["proposal"]] == ["a", "b"]
    assert [e["seq"] for e in opened["events"]] == [1]
    assert opened["last_seq"] == 3


def test_open_after_a_seal_continues_from_the_sealed_seq(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(2, "unaccept", ids=["a"]),
                               ev(3, "retract", target=2)])
    rows = [{**row("a"), "reviewed": True}, row("b")]
    store.seal(SID, writer, 3, rows, ["a"])
    opened = store.open(SID)
    assert opened["last_seq"] == 3
    assert [e["seq"] for e in opened["events"]] == [1]


def test_open_drops_events_stranded_above_a_gap(store, writer):
    """An event above a hole was never acknowledged (acks are contiguous), so
    its tab still held it -- and that tab is the one this open just replaced.
    Left on disk it would collide with the new tab's seq numbers, and append
    keeps the FIRST write of a seq, silently discarding the new edit."""
    store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(3, "delete_row", id="b")])
    opened = store.open(SID)
    assert opened["last_seq"] == 1
    assert store.append(SID, opened["writer"], [ev(2, "accept", ids=["b"]),
                                                ev(3, "unaccept", ids=["b"])]) == 3
    lines = (store.root / SID / "events.jsonl").read_text().splitlines()
    assert [json.loads(l)["type"] for l in lines] == ["accept", "accept", "unaccept"]


def test_open_an_unknown_session_is_refused(store):
    with pytest.raises(UnknownSession):
        store.open(SID)


def test_a_refused_open_changes_nothing_on_disk(store, writer):
    """An open that cannot rebuild the review (here: a retract of a seq that
    is no longer live) must change nothing beyond the torn-tail repair, which
    runs first and is safe on its own. Rotating the writer first would lock
    the working tab out of a session nobody can reopen; trimming first would
    discard its stranded events for nothing."""
    store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(2, "retract", target=1),
                               ev(3, "retract", target=1), ev(5, "accept", ids=["b"])])
    before = (store.root / SID / "events.jsonl").read_text()
    with pytest.raises(JournalInvalid):
        store.open(SID)
    assert (store.root / SID / "events.jsonl").read_text() == before
    assert store.append(SID, writer, []) == 3


def test_revision_reads_a_sealed_revision_or_the_latest(store, writer):
    store.seal(SID, writer, 0, [row("a"), row("b")], [])
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    store.seal(SID, writer, 1, [{**row("a"), "reviewed": True}, row("b")], ["a"])
    assert store.revision(SID)["revision"] == 2
    assert store.revision(SID, 1)["reviewed_ids"] == []
    with pytest.raises(UnknownSession):
        store.revision(SID, 3)


def test_revision_refuses_when_nothing_is_sealed(store, writer):
    with pytest.raises(UnknownSession):
        store.revision(SID)
    with pytest.raises(UnknownSession):
        store.revision(SID, 0)
    with pytest.raises(UnknownSession):
        store.revision(SID, True)


def test_open_after_a_seal_trims_a_gap_above_the_sealed_seq(store, writer):
    """The contiguous run restarts at the sealed seq: 4 continues it and is
    kept, 6 sits above the hole at 5 and belongs to the replaced tab."""
    store.append(SID, writer, [ev(1, "accept", ids=["a"]), ev(2, "unaccept", ids=["a"]),
                               ev(3, "retract", target=2)])
    store.seal(SID, writer, 3, [{**row("a"), "reviewed": True}, row("b")], ["a"])
    store.append(SID, writer, [ev(4, "delete_row", id="b"), ev(6, "accept", ids=["b"])])
    opened = store.open(SID)
    assert opened["last_seq"] == 4
    assert [e["seq"] for e in opened["events"]] == [1, 4]
    lines = (store.root / SID / "events.jsonl").read_text().splitlines()
    assert [json.loads(l)["seq"] for l in lines] == [1, 4]
    assert store.append(SID, opened["writer"], [ev(5, "unaccept", ids=["a"])]) == 5


@pytest.mark.parametrize("op", ["open", "seal"])
def test_a_proposal_that_is_not_json_is_a_journal_error(store, writer, op):
    # json.JSONDecodeError is a ValueError, not a KeyError/TypeError -- left
    # uncaught it is a 500 on every open/seal of that session, forever.
    (store.root / SID / "proposal.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(JournalInvalid):
        if op == "open":
            store.open(SID)
        else:
            store.seal(SID, writer, 0, [], [])


def test_progress_counts_flagged_open_and_unchecked(tmp_path):
    """Mirrors state.js's progress(): flagged = non-suggested rows with
    needs_review; open = flagged not yet reviewed; unchecked = non-suggested,
    non-flagged rows. A fresh session has every flagged row open and no
    accepts yet."""
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [
        {"id": "a", "needs_review": True, "suggested": False},
        {"id": "b", "needs_review": True, "suggested": False},
        {"id": "c", "needs_review": False, "suggested": False},
        {"id": "d", "needs_review": False, "suggested": True},
    ]})
    assert store.progress("s1") == {"flagged_total": 2, "flagged_open": 2, "unchecked": 1}
    store.append("s1", writer, [{"seq": 1, "type": "accept", "ids": ["a"]}])
    assert store.progress("s1") == {"flagged_total": 2, "flagged_open": 1, "unchecked": 1}


def test_progress_counts_a_confirmed_suggestion_by_its_own_needs_review_flag(tmp_path):
    """confirm_suggestions turns a suggestion into a normal balloon
    (suggestion-tray design) -- but mirrors state.js's progress() EXACTLY
    (no new semantics): whether it lands in `flagged` or `unchecked`
    depends on the row's OWN needs_review, not on having just been
    confirmed. Confirming is not itself a reason to flag a row. (Stage-2
    suggestions have needs_review False; stage-3 ones may be flagged, see the
    next test.)"""
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [
        {"id": "a", "needs_review": False, "suggested": True},
    ]})
    assert store.progress("s1") == {"flagged_total": 0, "flagged_open": 0, "unchecked": 0}
    store.append("s1", writer, [{"seq": 1, "type": "confirm_suggestions", "ids": ["a"]}])
    # Still not flagged: needs_review on this row was False before AND after
    # confirming. It simply moves from "not a balloon yet" (a suggestion) to
    # an unchecked balloon -- exactly what state.js's progress() would count.
    assert store.progress("s1") == {"flagged_total": 0, "flagged_open": 0, "unchecked": 1}


def test_a_flagged_suggestion_is_no_open_flag_until_confirmed_and_then_resolved(tmp_path):
    """Stage-3 drops fire on flagged rows, so a tray row can carry
    needs_review. It is not ballooned, so it blocks nothing and is not
    counted (state.js's progress() skips suggestions); once the reviewer
    confirms it, it is a flagged balloon the confirmation has resolved."""
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [
        {"id": "a", "needs_review": True, "suggested": True, "reviewed": False},
    ]})
    assert store.progress("s1") == {"flagged_total": 0, "flagged_open": 0, "unchecked": 0}
    store.append("s1", writer, [{"seq": 1, "type": "confirm_suggestions", "ids": ["a"]}])
    assert store.progress("s1") == {"flagged_total": 1, "flagged_open": 0, "unchecked": 0}


def test_progress_does_not_rotate_the_writer_or_touch_the_journal(tmp_path):
    """Called every poll cycle (GET /api/documents): it must be safe to call
    from a tab that does not hold the writer, and must not trim an
    unacknowledged event the way open() does."""
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [{"id": "a", "needs_review": True, "suggested": False}]})
    store.progress("s1")
    # The original writer still works -- progress() did not rotate it.
    store.append("s1", writer, [{"seq": 1, "type": "accept", "ids": ["a"]}])


def test_has_events_is_false_for_an_untouched_session(tmp_path):
    store = ReviewStore(tmp_path)
    store.create("s1", {}, {"rows": []})
    assert store.has_events("s1") is False


def test_has_events_is_true_once_the_reviewer_has_acted(tmp_path):
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [{"id": "a", "needs_review": True, "suggested": False}]})
    store.append("s1", writer, [{"seq": 1, "type": "accept", "ids": ["a"]}])
    assert store.has_events("s1") is True


def test_has_events_is_true_for_a_sealed_session_with_zero_net_events(tmp_path):
    """Accept then retract nets to nothing -- seal() compacts events.jsonl to
    that empty net form. A re-extract gate built only on _events() would see
    an empty journal and call this session untouched, discarding the fact
    that a human already reviewed (and undid) a row here. has_events() must
    also look at whether anything was ever sealed."""
    store = ReviewStore(tmp_path)
    r = {"id": "a", "char_type": "Distance", "nominal": "10", "upper_tol": "",
         "lower_tol": "", "balloon_xy": [5.0, 5.0], "suggested": False,
         "needs_review": True}
    writer = store.create("s1", {}, {"rows": [r]})
    store.append("s1", writer, [
        {"seq": 1, "type": "accept", "ids": ["a"]},
        {"seq": 2, "type": "retract", "target": 1},
    ])
    store.seal("s1", writer, 2, [r], [])
    assert store.has_events("s1") is True


def test_unless_reviewed_runs_fn_and_returns_its_result_for_an_untouched_session(tmp_path):
    store = ReviewStore(tmp_path)
    store.create("s1", {}, {"rows": []})
    assert store.unless_reviewed("s1", lambda: "ran") == "ran"


def test_unless_reviewed_refuses_without_calling_fn_once_there_are_events(tmp_path):
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [{"id": "a", "needs_review": True, "suggested": False}]})
    store.append("s1", writer, [{"seq": 1, "type": "accept", "ids": ["a"]}])
    calls = []
    with pytest.raises(AlreadyReviewed):
        store.unless_reviewed("s1", lambda: calls.append(1))
    assert calls == []


def test_unless_reviewed_refuses_a_sealed_session_with_zero_net_events(tmp_path):
    """Same trap has_events() exists for: a session reviewed down to zero net
    events still counts as reviewed."""
    store = ReviewStore(tmp_path)
    r = row("a")
    writer = store.create("s1", {}, {"rows": [r]})
    store.append("s1", writer, [ev(1, "accept", ids=["a"]), ev(2, "retract", target=1)])
    store.seal("s1", writer, 2, [r], [])
    with pytest.raises(AlreadyReviewed):
        store.unless_reviewed("s1", lambda: None)


def test_unless_reviewed_blocks_a_concurrent_append_for_its_whole_duration(tmp_path):
    """The check (no events yet) and the caller's own transition must be one
    atomic unit: a concurrent append() must not be able to land in the
    window between them.

    Proven with an Event handshake, never a sleep whose length decides the
    result: `fn` runs on its own thread (unless_reviewed() blocks its caller
    for fn's whole duration, so it cannot also be the thread driving the
    append), signals `fn_entered` the moment it is running -- which only
    happens once the store's lock is actually held -- and then parks on
    `release_fn`. A second thread's append() is only started after that
    signal, and `append_done.wait(timeout=...)` returning False is a fact
    about the Lock enforcing mutual exclusion, not a guess about timing: the
    append CANNOT acquire a lock `fn` is holding, for any wait length, until
    `release_fn` lets `fn` finish and unless_reviewed releases the lock."""
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [{"id": "a", "needs_review": True, "suggested": False}]})
    fn_entered = threading.Event()
    release_fn = threading.Event()
    append_done = threading.Event()
    result = {}

    def slow_fn():
        fn_entered.set()
        release_fn.wait()
        return "done"

    def locker_thread():
        result["value"] = store.unless_reviewed("s1", slow_fn)

    def append_thread():
        store.append("s1", writer, [{"seq": 1, "type": "accept", "ids": ["a"]}])
        append_done.set()

    locker = threading.Thread(target=locker_thread)
    locker.start()
    assert fn_entered.wait(timeout=5), "fn never started"

    appender = threading.Thread(target=append_thread)
    appender.start()
    # Not a race: the append is blocked on the exact lock fn is holding
    # inside unless_reviewed, so it cannot complete regardless of how long
    # we wait here.
    assert not append_done.wait(timeout=1), \
        "append completed while unless_reviewed's fn still held the lock"

    release_fn.set()
    locker.join(timeout=5)
    appender.join(timeout=5)
    assert result["value"] == "done"
    assert append_done.is_set()
    assert store.has_events("s1") is True


def _sealed(store, n=1):
    return json.loads((store.root / SID / "sealed" / f"r{n}.json").read_text())


def test_seal_keeps_the_raw_timing_of_undone_work(store, writer):
    """H6: compaction drops a retracted pair and its timing, so review time
    read from net_events alone undercounts the time spent on undone work.
    The sealed revision keeps seq/type/t_ms of EVERY event (no values)."""
    store.append(SID, writer, [
        ev(1, "delete_row", id="b", t_ms=1000, reason="duplicate"),
        ev(2, "retract", target=1, t_ms=4000),
        ev(3, "accept", ids=["a"], t_ms=6000)])
    store.seal(SID, writer, 3, [row("a"), row("b")], ["a"])
    assert _sealed(store)["raw_timing"] == [
        {"seq": 1, "type": "delete_row", "t_ms": 1000},
        {"seq": 2, "type": "retract", "t_ms": 4000},
        {"seq": 3, "type": "accept", "t_ms": 6000}]


def test_a_later_seal_extends_the_raw_timing_it_cannot_recover(store, writer):
    """Events at or below the first seal are already compacted on disk, so the
    second revision must carry the first one's raw timing forward."""
    store.append(SID, writer, [
        ev(1, "delete_row", id="b", t_ms=1000), ev(2, "retract", target=1, t_ms=2000)])
    store.seal(SID, writer, 2, [row("a"), row("b")], [])
    store.append(SID, writer, [ev(3, "accept", ids=["a"], t_ms=9000)])
    store.seal(SID, writer, 3, [row("a"), row("b")], ["a"])
    assert [t["seq"] for t in _sealed(store, 2)["raw_timing"]] == [1, 2, 3]


def test_an_event_without_a_usable_t_ms_is_recorded_as_none(store, writer):
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    store.seal(SID, writer, 1, [row("a"), row("b")], ["a"])
    assert _sealed(store)["raw_timing"] == [{"seq": 1, "type": "accept", "t_ms": None}]


def test_seal_records_the_approve_moment_when_the_client_sends_one(store, writer):
    """H6: the seal is not a journal event, so the tail between the last edit
    and Approve was lost. The client's t_ms at Approve closes it."""
    store.append(SID, writer, [ev(1, "accept", ids=["a"], t_ms=500)])
    store.seal(SID, writer, 1, [row("a"), row("b")], ["a"], approve_t_ms=7000)
    assert _sealed(store)["approve_t_ms"] == 7000


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), True, "7", [1]])
def test_a_bad_approve_t_ms_is_stored_as_none_never_raised(store, writer, bad):
    store.append(SID, writer, [ev(1, "accept", ids=["a"])])
    store.seal(SID, writer, 1, [row("a"), row("b")], ["a"], approve_t_ms=bad)
    assert _sealed(store)["approve_t_ms"] is None


def _region_store(tmp_path):
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [
        {"id": "a", "needs_review": True, "suggested": False},
        {"id": "b", "needs_review": False, "suggested": False},
        {"id": "c", "needs_review": True, "suggested": False},
        {"id": "s", "needs_review": False, "suggested": True},
    ]})
    store.append("s1", writer, [{"seq": 1, "type": "delete_region", "box": [0, 0, 50, 50],
                                 "ids": ["a", "b", "s"], "reason": "other_article"}])
    return store, writer


def test_a_region_delete_counts_in_progress_and_seals_cleanly(tmp_path):
    """Progress and seal both replay the journal, so a region delete moves the
    work list's counts and seals without a mismatch."""
    store, writer = _region_store(tmp_path)
    assert store.progress("s1") == {"flagged_total": 1, "flagged_open": 1, "unchecked": 0}
    out = store.seal("s1", writer, 1, [{"id": "c", "needs_review": True, "suggested": False}], [])
    assert out == {"revision": 1, "replay_ok": True}


def test_an_undone_region_delete_restores_progress(tmp_path):
    """A retracted region delete never reaches replay: net_events cancels it
    like any op, so the work list's counts return to the proposal's and the
    seal sees every original row."""
    store, writer = _region_store(tmp_path)
    store.append("s1", writer, [{"seq": 2, "type": "retract", "target": 1}])
    assert store.progress("s1") == {"flagged_total": 2, "flagged_open": 2, "unchecked": 1}
    originals = [
        {"id": "a", "needs_review": True, "suggested": False},
        {"id": "b", "needs_review": False, "suggested": False},
        {"id": "c", "needs_review": True, "suggested": False},
        {"id": "s", "needs_review": False, "suggested": True},
    ]
    assert store.seal("s1", writer, 2, originals, []) == {"revision": 1, "replay_ok": True}
