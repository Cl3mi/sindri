"""numbering_check.py measures F1's rule on stored dumps. Synthetic dumps and
the sample drawing only; the output must hold counts and closed words, never
a doc id."""
import json
import shutil
from pathlib import Path

import pytest

import numbering_check as cli
from app.eval.dump import load_dump, save_dump
from app.eval.models import PredictionDump, RunConfig
from app.models import Characteristic, ExtractionResult

ROOT = Path(__file__).resolve().parents[1]
DOC = "DOC-1"
_DRAWING = ".p" + "df"


@pytest.fixture()
def corpus(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    rows = [Characteristic(pos=i + 1, id=f"r{i + 1}", raw_text=str(10 + i), nominal=str(10 + i),
                           kind="dimension",
                           target_region=(300 + 220 * (7 - i), 1500, 480 + 220 * (7 - i), 1560),
                           balloon_xy=(330 + 220 * i, 1450), confidence=0.995)
            for i in range(8)]
    runs, originals = tmp_path / "runs", tmp_path / "originals"
    originals.mkdir()
    save_dump(PredictionDump(doc_id=DOC, config=RunConfig(), scale=300 / 72.0,
                             page_rect=(0, 0, 842, 595),
                             result=ExtractionResult(characteristics=rows)),
              runs / "r5-control")
    shutil.copy(ROOT / "tests" / "fixtures" / ("sample" + _DRAWING),
                originals / (DOC + _DRAWING))
    return tmp_path, runs, originals


def _class_check(tmp, parts):
    path = tmp / "class-check.json"
    path.write_text(json.dumps({"kind": "feedback-class-check", "parts": parts}))
    return path


def _args(tmp, runs, originals, *extra, parts=None, class_check=None):
    cc = class_check or _class_check(tmp, parts or {})
    return ["--run", "r5-control", "--runs", str(runs), "--originals", str(originals),
            "--class-check", str(cc), "--out", str(tmp / "out.json"), *extra]


def _strings(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)
    elif isinstance(node, str):
        yield node


def test_an_agent_session_is_refused_and_writes_nothing(corpus, monkeypatch):
    tmp, runs, originals = corpus
    monkeypatch.setenv("CLAUDECODE", "1")
    assert cli.main(_args(tmp, runs, originals)) == 2
    assert not (tmp / "out.json").exists()


def test_the_output_holds_counts_and_closed_words_only(corpus):
    from app.eval.digest_scan import _WORD
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    out = json.loads((tmp / "out.json").read_text())
    assert out["kind"] == "numbering-check" and out["feedback"] == {}
    (h, doc), = out["runs"]["r5-control"]["docs"].items()
    assert doc["n"] == 8 and {"old", "new", "views", "views_method", "title_box"} <= set(doc)
    assert set(doc["old"]) == {"n", "long_jumps", "path"}
    assert out["runs"]["r5-control"]["totals"]["docs"] == 1
    assert all(_WORD.match(s) for s in _strings(out))
    assert DOC not in json.dumps(out)


def test_the_renumbered_run_differs_from_its_source_only_in_pos(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-")) == 0
    name = f"{DOC}{cli._PRED}"
    src = load_dump(runs / "r5-control" / name).model_dump()
    new = load_dump(runs / "f1renum-r5-control" / name).model_dump()
    poses = [c["pos"] for c in new["result"]["characteristics"]]
    assert sorted(poses) == list(range(1, 9))
    # The fixture's boxes run right to left while its stored pos runs the
    # other way, so a renumbering that did nothing would fail here.
    assert poses != [c["pos"] for c in src["result"]["characteristics"]]
    for d in (src, new):
        for c in d["result"]["characteristics"]:
            c.pop("pos")
    assert src == new


def test_a_missing_drawing_is_a_skip(corpus):
    tmp, runs, originals = corpus
    (originals / (DOC + _DRAWING)).unlink()
    assert cli.main(_args(tmp, runs, originals)) == 1
    out = json.loads((tmp / "out.json").read_text())
    (doc,) = out["runs"]["r5-control"]["docs"].values()
    assert doc == {"skipped": "no_drawing"}


def _out(tmp):
    return json.loads((tmp / "out.json").read_text())


def test_a_missing_class_check_file_is_a_skip_not_a_silent_pass(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, class_check=tmp / "absent.json")) == 1
    assert _out(tmp)["feedback_status"] == "no_class_check"


def test_a_feedback_part_is_measured_and_a_part_without_a_dump_is_a_skip(corpus):
    tmp, runs, originals = corpus
    parts = {DOC: {"run": "r5-control"}}
    assert cli.main(_args(tmp, runs, originals, parts=parts,
                          *("--manifest-out", str(tmp / "m.json")))) == 0
    out = _out(tmp)
    (fh, fb), = out["feedback"].items()
    assert fb["n"] == 8 and fb["run"] == "r5-control"
    man = json.loads((tmp / "m.json").read_text())
    (entry,) = man["runs"]
    assert entry["run"] == "r5-control" and fh in entry["hashes"]
    assert len(entry["hashes"]) == 1     # the same document, listed once
    parts["MISSING"] = {"run": "r5-control"}
    assert cli.main(_args(tmp, runs, originals, parts=parts)) == 1
    assert "no_dump" in {v.get("skipped") for v in _out(tmp)["feedback"].values()}


def test_totals_count_methods_and_views_per_balloon(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    t = _out(tmp)["runs"]["r5-control"]["totals"]
    assert set(t["methods"]) == {"ink", "clusters", "none"}
    assert sum(t["methods"].values()) == t["docs"] == 1
    assert t["views_per_balloon"] > 0


def test_an_unmeasurable_dump_is_copied_unchanged_into_the_renumbered_run(corpus):
    tmp, runs, originals = corpus
    (originals / (DOC + _DRAWING)).unlink()
    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-",
                          "--write-reversed-prefix", "f1rev-")) == 1
    name = f"{DOC}{cli._PRED}"
    src = load_dump(runs / "r5-control" / name).model_dump()
    for prefix in ("f1renum-", "f1rev-"):
        assert load_dump(runs / (prefix + "r5-control") / name).model_dump() == src
    assert _out(tmp)["runs"]["r5-control"]["totals"]["copied_unchanged"] == 1


def test_the_reversed_control_reverses_pos_and_changes_nothing_else(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, "--write-reversed-prefix", "f1rev-")) == 0
    name = f"{DOC}{cli._PRED}"
    src = load_dump(runs / "r5-control" / name).model_dump()
    rev = load_dump(runs / "f1rev-r5-control" / name).model_dump()
    assert [c["pos"] for c in rev["result"]["characteristics"]] == list(range(8, 0, -1))
    for d in (src, rev):
        for c in d["result"]["characteristics"]:
            c.pop("pos")
    assert src == rev


def test_a_dump_that_does_not_load_is_a_skip_with_a_fixed_word(corpus):
    tmp, runs, originals = corpus
    (runs / "r5-control" / f"BAD{cli._PRED}").write_text('{"doc_id": "Ø12 secret"}')
    assert cli.main(_args(tmp, runs, originals)) == 1
    docs = _out(tmp)["runs"]["r5-control"]["docs"]
    assert {"skipped": "load_failed"} in docs.values()
    assert "secret" not in json.dumps(_out(tmp))


def test_a_refused_output_is_a_fixed_message_not_a_traceback(corpus, monkeypatch, capsys):
    from app.eval.outputs import OutputRefused
    tmp, runs, originals = corpus

    def refuse(*a, **k):
        raise OutputRefused("refused: fixed sentence")
    monkeypatch.setattr("app.eval.outputs.check_client_dir_out", refuse)
    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-")) == 1
    assert "refused: fixed sentence" in capsys.readouterr().err


# --- F1.3b: banded / v2 / v4 side by side, with the rank metric --------------

ORDERS = ("banded", "v2", "v4")


def test_each_doc_reports_jump_and_rank_stats_for_banded_v2_and_v4(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    (doc,) = _out(tmp)["runs"]["r5-control"]["docs"].values()
    for order in ORDERS:
        assert set(doc[order]) == {"jump", "rank"}
        assert set(doc[order]["jump"]) == {"n", "long_jumps", "path"}
        assert set(doc[order]["rank"]) == {"steps", "rank_sum", "rank_mean", "rank_p90", "hard_steps"}
        assert doc[order]["rank"]["steps"] == 7
    # F1's keys stay readable: old = the banded order, new = the v2 control.
    assert doc["old"] == doc["banded"]["jump"] and doc["new"] == doc["v2"]["jump"]
    # F1.3a is closed; its counters live in its result doc, not here.
    assert not {"v3", "views_v2", "rows_reassigned", "membership_none"} & set(doc)


def test_measure_refreshes_by_v4(corpus, monkeypatch):
    import export_share
    tmp, runs, originals = corpus
    seen = []
    real = export_share.refresh_result

    def spy(*a, **k):
        seen.append(k.get("rule"))
        return real(*a, **k)
    monkeypatch.setattr(export_share, "refresh_result", spy)
    assert cli.main(_args(tmp, runs, originals)) == 0
    # Three times: nearest, ring-v2 and the measured ring-v3, all v4.
    assert seen == ["v4", "v4", "v4"]


def test_measure_keeps_table_rows_like_every_recorded_measurement(corpus, monkeypatch):
    """Every recorded F1/F3 numbering and placement measurement ran without
    drop stage 4 (B3b), so this tool pins it off, as it pins the boxed drop
    on: a later default must not move what it measures."""
    import export_share
    tmp, runs, originals = corpus
    seen = []
    real = export_share.refresh_result

    def spy(*a, **k):
        seen.append(k.get("drop_tables"))
        return real(*a, **k)
    monkeypatch.setattr(export_share, "refresh_result", spy)
    assert cli.main(_args(tmp, runs, originals)) == 0
    assert seen and all(v is False for v in seen)


def test_measure_warns_on_a_dump_predicted_with_the_table_stage(corpus, capsys):
    """drop_tables=False reproduces the pre-B3b row set only on a pre-B3b dump;
    a dump predicted with stage 4 already holds its table rows in the tray,
    which the measurement must say (a flag, never a value)."""
    tmp, runs, originals = corpus
    path = runs / "r5-control" / f"{DOC}.pred.json"
    d = load_dump(path)
    d.config = RunConfig(extra={"table_drop": "b3b-v1"})
    path.unlink()
    save_dump(d, runs / "r5-control")
    assert cli.main(_args(tmp, runs, originals)) == 0
    err = capsys.readouterr().err
    assert "WARN" in err and "already in the tray" in err
    assert DOC not in err


def test_v2_is_run_on_the_same_points_and_views_with_no_outlines(corpus, monkeypatch):
    """v4's views carry outlines; the control must not see them, or v2 would
    silently become v4 and the comparison would measure nothing."""
    from app.pipeline import numbering
    tmp, runs, originals = corpus
    seen = []
    real = numbering.order_indices

    def spy(points, ids, views, title_box, membership=None, outlines=None):
        seen.append((len(points), views, membership, outlines))
        return real(points, ids, views, title_box, membership, outlines)
    monkeypatch.setattr(numbering, "order_indices", spy)
    assert cli.main(_args(tmp, runs, originals)) == 0
    # order() always passes a membership list; the one call with views, no
    # membership and no outlines is the v2 control.
    v2 = [c for c in seen if c[1] and c[2] is None and c[3] is None]
    assert len(v2) == 1 and v2[0][0] == 8


def test_totals_sum_long_jumps_and_hard_steps_per_order_and_pool_the_rank_mean(corpus, capsys):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    out = _out(tmp)
    t = out["runs"]["r5-control"]["totals"]
    (doc,) = out["runs"]["r5-control"]["docs"].values()
    for order in ORDERS:
        assert t["long_jumps"][order] == doc[order]["jump"]["long_jumps"]
        assert t["hard_steps"][order] == doc[order]["rank"]["hard_steps"]
        assert t["rank_mean"][order] == doc[order]["rank"]["rank_mean"]
    assert t["old_long_jumps"] == t["long_jumps"]["banded"]
    assert t["new_long_jumps"] == t["long_jumps"]["v2"]
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("r5-control:"))
    b, v2, v4 = (t["long_jumps"][o] for o in ORDERS)
    hb, h2, h4 = (t["hard_steps"][o] for o in ORDERS)
    assert f"long_jumps banded/v2/v4 {b}/{v2}/{v4}" in line
    assert f"hard_steps banded/v2/v4 {hb}/{h2}/{h4}" in line
    assert "closes v2/v4 " in line and "reassigned" not in line


def test_feedback_totals_carry_the_same_per_order_keys(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, parts={DOC: {"run": "r5-control"}})) == 0
    ft = _out(tmp)["feedback_totals"]
    assert set(ft["long_jumps"]) == set(ft["hard_steps"]) == set(ORDERS)
    assert set(ft["closes_on_start"]) == {"v2", "v4"}


def _doc_counts(steps, rank_sum, hard=(0, 0), closes=((1, 1), (1, 0)), bands=(2, 1)):
    r = {"steps": steps, "rank_sum": rank_sum, "rank_mean": round(rank_sum / steps, 3),
         "rank_p90": 0, "hard_steps": 0}
    j = {"n": steps + 1, "long_jumps": 0, "path": 0.0}
    c = {"n": steps + 1, "views": 1, "views_method": "ink", "old": j, "new": j,
         "views_with_outline": 1, "outline_none": 0,
         "bands_sum": bands[0], "bands_views": bands[1],
         "closes_on_start": {o: {"views": v, "closes": k}
                             for o, (v, k) in zip(("v2", "v4"), closes)},
         "order_changed": hard[0] != hard[1],
         "placement": {
             side: {"leader_crossings": x, "bubbles_on_ink": ink, "leaders_on_ink": li,
                    "leader_px_sum": px, "leader_n": 5, "leader_mm_sum": mm,
                    "rank": {**r, "hard_steps": hs},
                    "leaders_over_values": ov, "far_leaders": far, "ring_bubbles": rb,
                    "ring_fallback": rf, "forced": fo, "forced_overlapped": fov,
                    "leaders_over_callouts": oc, "v2_failed": vf,
                    "stretched": st, "forced_on_ink": foi, "v3_failed": v3f,
                    "far_leaders_240": f240}
             for side, x, ink, li, px, mm, hs, ov, far, rb, rf, fo, fov, oc, vf,
             st, foi, v3f, f240 in (
                 ("nearest", 3, 1, 2, 500.0, 10.0, 2, 4, 2, 0, 0, 0, 0, 3, 0, 0, 0, 0, 1),
                 ("ring-v2", 2, 0, 4, 650.0, 12.0, 2, 3, 1, 4, 1, 0, 0, 2, 0, 0, 0, 0, 0),
                 ("ring-v3", 1, 0, 3, 800.0, 16.0, 1, 0, 0, 3, 2, 2, 1, 0, 1, 2, 1, 1, 0))}}
    c.update({o: {"jump": j, "rank": r} for o in ORDERS})
    c["v2"] = {"jump": j, "rank": {**r, "hard_steps": hard[0]}}
    c["v4"] = {"jump": j, "rank": {**r, "hard_steps": hard[1]}}
    return c


def test_the_pooled_rank_mean_comes_from_the_raw_sum_not_rounded_means(corpus):
    from numbering_check import _Totals
    t = _Totals()
    # 6 steps with rank sums 3 and 4: the raw pool is 7/12 = 0.583, while the
    # rounded per-doc means (0.5, 0.667) pool to 0.584.
    t.add(_doc_counts(6, 3), "a")
    t.add(_doc_counts(6, 4, bands=(3, 1)), "b")
    done = t.done()
    assert done["rank_mean"]["v2"] == 0.583
    # The F1.3b counters are summed across documents.
    assert (done["views_with_outline"], done["outline_none"],
            done["bands_sum"], done["bands_views"]) == (2, 0, 5, 2)
    assert done["closes_on_start"] == {"v2": {"views": 2, "closes": 2},
                                       "v4": {"views": 2, "closes": 0}}
    # Mean bands per outlined view with balloons, pooled: 5 / 2.
    assert done["bands_mean"] == 2.5


def test_the_line_prints_closes_outline_counts_and_bands_mean():
    from numbering_check import _Totals
    t = _Totals()
    t.add(_doc_counts(6, 3), "a")
    t.done()
    line = t.line()
    # F3's placement part follows the F1.3b counters.
    assert "closes v2/v4 1/0 of 1 outline 1 none 0 bands_mean 2.0 crossings " in line


def test_bands_mean_is_none_without_an_outlined_view():
    from numbering_check import _Totals
    t = _Totals()
    t.add(_doc_counts(6, 3, closes=((0, 0), (0, 0)), bands=(0, 0)), "a")
    assert t.done()["bands_mean"] is None
    assert " bands_mean None crossings " in t.line()


# --- F3: nearest against ring placement on the same v4 numbering -------------

SIDES = ("nearest", "ring-v2", "ring-v3")


def test_totals_sum_the_placement_counts_and_pool_leader_mm_and_rank():
    from numbering_check import _Totals
    t = _Totals()
    t.add(_doc_counts(6, 3), "a")
    t.add(_doc_counts(6, 4), "b")
    done = t.done()
    p = done["placement"]
    assert p["nearest"]["leader_crossings"] == 6 and p["ring-v3"]["leader_crossings"] == 2
    assert p["ring-v2"]["leader_crossings"] == 4
    assert p["nearest"]["bubbles_on_ink"] == 2 and p["ring-v3"]["bubbles_on_ink"] == 0
    assert p["nearest"]["leaders_on_ink"] == 4 and p["ring-v3"]["leaders_on_ink"] == 6
    assert p["nearest"]["leader_px_sum"] == 1000.0 and p["ring-v3"]["leader_n"] == 10
    assert p["nearest"]["hard_steps"] == 4 and p["ring-v3"]["hard_steps"] == 2
    # F3.1's counts are summed per side too.
    assert [p[s]["leaders_over_values"] for s in SIDES] == [8, 6, 0]
    assert [p[s]["far_leaders"] for s in SIDES] == [4, 2, 0]
    assert [p[s]["ring_bubbles"] for s in SIDES] == [0, 8, 6]
    assert [p[s]["ring_fallback"] for s in SIDES] == [0, 2, 4]
    assert [p[s]["forced"] for s in SIDES] == [0, 0, 4]
    assert [p[s]["forced_overlapped"] for s in SIDES] == [0, 0, 2]
    assert [p[s]["leaders_over_callouts"] for s in SIDES] == [6, 4, 0]
    # A ring side that fell back to an older rule is visible, not silent.
    assert [p[s]["v2_failed"] for s in SIDES] == [0, 0, 2]
    # F3.2's counts are summed per side too.
    assert [p[s]["stretched"] for s in SIDES] == [0, 0, 4]
    assert [p[s]["forced_on_ink"] for s in SIDES] == [0, 0, 2]
    assert [p[s]["v3_failed"] for s in SIDES] == [0, 0, 2]
    assert [p[s]["far_leaders_240"] for s in SIDES] == [2, 0, 0]
    # Pooled over every leader of every doc: mm sums over leader counts.
    assert p["nearest"]["leader_mean_mm"] == 2.0 and p["ring-v3"]["leader_mean_mm"] == 3.2
    assert p["ring-v3"]["rank_mean"] == 0.583
    assert t.line().endswith("crossings 6/4/2 over_values 8/6/0 over_callouts 6/4/0 "
                             "far 4/2/0 on_ink 2/0/0 "
                             "leaders_on_ink 4/8/6 leader_mm 2.0/2.4/3.2 bubble_hs 4/4/2 "
                             "ring 0/8/6 fallback 0/2/4 forced 0/0/4 forced_overlap 0/0/2 "
                             "v2_failed 0/0/2 stretched 0/0/4 forced_on_ink 0/0/2 "
                             "far240 2/0/0 v3_failed 0/0/2")


def test_leader_mean_mm_is_none_without_a_leader():
    from numbering_check import _Totals
    t = _Totals()
    done = t.done()
    assert all(done["placement"][s]["leader_mean_mm"] is None for s in SIDES)
    assert "leader_mm None/None/None" in t.line()


def test_measure_reports_three_placements_on_an_outlined_page(outlined):
    tmp, runs, originals = outlined
    counts, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None, reason
    p = counts["placement"]
    assert set(p) == set(SIDES)
    for side in SIDES:
        assert set(p[side]) == {"leader_crossings", "bubbles_on_ink", "leaders_on_ink",
                                "leader_px_sum", "leader_n", "leader_mm_sum", "rank",
                                "leaders_over_values", "far_leaders", "ring_bubbles",
                                "ring_fallback", "forced", "forced_overlapped",
                                "leaders_over_callouts", "v2_failed", "stretched",
                                "forced_on_ink", "v3_failed", "far_leaders_240"}
        assert 0 <= p[side]["leaders_on_ink"] <= p[side]["leader_n"]
        assert p[side]["leader_n"] == counts["n"] == 8
        assert p[side]["rank"]["steps"] == 7
        assert p[side]["leader_px_sum"] > 0
        assert all(p[side][k] >= 0 for k in ("leaders_over_values", "far_leaders", "forced",
                                            "forced_overlapped", "stretched",
                                            "forced_on_ink", "far_leaders_240"))
        # stretched and forced exclude each other, and on-ink hugs are forced.
        assert p[side]["stretched"] + p[side]["forced"] <= p[side]["leader_n"]
        assert p[side]["forced_on_ink"] <= p[side]["forced"]
    # Nearest has no ring pass and nothing forced.
    assert all(p["nearest"][k] == 0 for k in ("ring_bubbles", "ring_fallback", "forced",
                                              "forced_overlapped", "v2_failed", "stretched",
                                              "forced_on_ink", "v3_failed"))
    assert all(p[s][k] == 0 for s in SIDES for k in ("v2_failed", "v3_failed"))
    # ring-v2 has no off-ink resort: its counts stay 0.
    assert p["ring-v2"]["stretched"] == 0 and p["ring-v2"]["forced_on_ink"] == 0
    # The outlined part has a six-callout outer band: the rings place some.
    for side in ("ring-v2", "ring-v3"):
        assert p[side]["ring_bubbles"] >= 1
    # Same numbering, different bubbles: the sides must not be one run.
    assert p["ring-v2"]["leader_px_sum"] != p["nearest"]["leader_px_sum"]
    # The v4 numbering metrics are untouched by the placement addition.
    assert counts["order_changed"] is True and (counts["bands_sum"], counts["bands_views"]) == (2, 1)
    # forced_ids is only a working set for the skip: never written out.
    assert "forced_ids" not in json.dumps(counts)


def test_a_ring_v2_side_that_fell_back_to_ring_v1_says_so(outlined, monkeypatch):
    """Without v2_failed the "ring-v2" side would silently measure ring-v1;
    with the guard itself broken, ring-v3 falls to ring-v2 and on to ring-v1,
    and says both."""
    from app.pipeline.leaders import LeaderGuard

    def boom(self, *a, **kw):
        raise RuntimeError("guard breaks")
    monkeypatch.setattr(LeaderGuard, "ok", boom)
    tmp, runs, originals = outlined
    counts, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None, reason
    p = counts["placement"]
    assert p["ring-v2"]["v2_failed"] == 1 and p["ring-v2"]["v3_failed"] == 0
    assert p["ring-v3"]["v3_failed"] == 1 and p["ring-v3"]["v2_failed"] == 1
    assert p["nearest"]["v2_failed"] == 0 and p["nearest"]["v3_failed"] == 0


def test_a_ring_v3_side_that_fell_back_to_ring_v2_says_so(outlined, monkeypatch):
    """Without v3_failed the "ring-v3" side would silently measure ring-v2."""
    from app.pipeline.leaders import LeaderGuard
    real = LeaderGuard.ok

    def boom(self, *a, **kw):
        # Only the clustered guard (ring-v3's) breaks; the metric shares the
        # cluster helper, so that is patched nowhere.
        if self.cluster:
            raise RuntimeError("cluster guard breaks")
        return real(self, *a, **kw)
    monkeypatch.setattr(LeaderGuard, "ok", boom)
    tmp, runs, originals = outlined
    counts, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None, reason
    p = counts["placement"]
    assert p["ring-v3"]["v3_failed"] == 1 and p["ring-v3"]["v2_failed"] == 0
    assert p["ring-v2"]["v3_failed"] == 0 and p["ring-v2"]["v2_failed"] == 0


def test_only_the_ring_v3_side_is_measured_with_the_cluster_exemption(outlined, monkeypatch):
    """F3.2 §3: ring-v3 by its own definition; nearest and ring-v2 by F3.1's,
    so they stay comparable with that run."""
    import app.eval.numbering_metrics as nm
    seen = []
    for name in ("leaders_over_values", "leaders_over_callouts"):
        real = getattr(nm, name)

        def spy(*a, _real=real, _name=name, **k):
            seen.append((_name, k.get("cluster", False)))
            return _real(*a, **k)
        monkeypatch.setattr(nm, name, spy)
    tmp, runs, originals = outlined
    _, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None, reason
    # In SIDES order, two calls per side.
    assert [c for _, c in seen] == [False, False, False, False, True, True]


def test_a_blank_forced_id_is_dropped_before_the_skip():
    import numbering_check
    assert numbering_check._skip_ids(["a", "", "b"]) == ["a", "b"]


def test_each_side_is_its_own_refresh_and_the_page_render_is_temporary(outlined, monkeypatch):
    """Each placement is a separate refresh on fresh copies (placement is done
    in place), and the page kept for the ink check is a client render: it must
    live in a temporary directory, gone once the measurement ends, never in the
    repo or the client root. The page comes from the ring-v3 refresh."""
    import export_share
    tmp, runs, originals = outlined
    seen = []
    real = export_share.refresh_result

    def spy(rows, *a, **k):
        seen.append((k.get("placement"), k.get("rule"), k.get("page_out"),
                     id(rows), k.get("place_stats_out") is not None))
        return real(rows, *a, **k)
    monkeypatch.setattr(export_share, "refresh_result", spy)
    counts, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None, reason
    assert sorted(s[0] for s in seen) == sorted(SIDES)
    assert all(s[1] == "v4" for s in seen)
    assert len({s[3] for s in seen}) == 3
    by = {s[0]: s for s in seen}
    assert by["ring-v2"][4] and by["ring-v3"][4]
    page = by["ring-v3"][2]
    assert page is not None and by["nearest"][2] is None and by["ring-v2"][2] is None
    page = Path(page)
    assert not page.exists() and not page.parent.exists()
    assert ROOT not in page.parents and tmp not in page.parents


def test_the_output_carries_placement_per_doc_and_in_the_totals(outlined, capsys):
    from app.eval.digest_scan import _WORD
    tmp, runs, originals = outlined
    parts = {DOC: {"run": "r5-control"}}
    assert cli.main(_args(tmp, runs, originals, parts=parts)) == 0
    out = _out(tmp)
    (doc,) = out["runs"]["r5-control"]["docs"].values()
    t = out["runs"]["r5-control"]["totals"]["placement"]
    for side in SIDES:
        for k in ("leader_crossings", "leaders_on_ink", "leaders_over_values", "far_leaders",
                  "ring_bubbles", "ring_fallback", "forced", "forced_overlapped",
                  "leaders_over_callouts", "v2_failed", "stretched", "forced_on_ink",
                  "v3_failed", "far_leaders_240"):
            assert t[side][k] == doc["placement"][side][k]
        assert t[side]["hard_steps"] == doc["placement"][side]["rank"]["hard_steps"]
    assert set(out["feedback_totals"]["placement"]) == set(t) == set(SIDES)
    printed = capsys.readouterr().out
    assert "crossings " in printed.split("feedback ", 1)[1]
    assert " over_values " in printed and " forced_overlap " in printed
    assert all(_WORD.match(s) for s in _strings(out))
    assert DOC not in json.dumps(out)


def test_order_changed_is_ranked_by_the_hard_steps_change_then_hash():
    from numbering_check import _Totals
    t = _Totals()
    t.add(_doc_counts(6, 3, hard=(2, 3)), "b")      # changed by 1
    t.add(_doc_counts(6, 3, hard=(0, 0)), "z")      # same hard_steps: unchanged here
    t.add(_doc_counts(6, 3, hard=(5, 1)), "c")      # changed by 4 (fewer)
    t.add(_doc_counts(6, 3, hard=(1, 2)), "a")      # changed by 1
    done = t.done()
    assert done["docs_order_changed"] == 3
    assert done["order_changed"] == ["c", "a", "b"]
    assert cli._rank_changed([("r", "b", 1), ("r", "c", 4), ("q", "a", 1)]) == [
        ("r", "c", 4), ("q", "a", 1), ("r", "b", 1)]


# --- F1.3b: a page whose part has a traced outline ---------------------------

def _outlined(corpus, n_copies=0):
    """One outlined part (a frame short enough not to be a grid-line barrier)
    with an outer ring of six callouts and two deep inside, placed so v4's
    inner band starts where the ring ended (bottom left, going up) while v2's
    hull layer starts at its top-left-most point: the two orders differ. One
    more row sits exactly inside a small plain rectangle, so the boxed drop
    `_measure` pins removes it."""
    import fitz
    tmp, runs, originals = corpus
    mm = 72 / 25.4
    scale = 300 / 72.0
    w, h = 420 * mm, 297 * mm
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    page.draw_rect(fitz.Rect(100 * mm, 60 * mm, 250 * mm, 180 * mm),
                   color=(0, 0, 0), width=3 * mm)
    page.draw_rect(fitz.Rect(330 * mm, 240 * mm, 342 * mm, 248 * mm),  # boxed note
                   color=(0, 0, 0), width=0.5 * mm)
    doc.save(originals / (DOC + _DRAWING))
    doc.close()

    def box(x_mm, y_mm, dx=5, dy=3):
        return tuple(v * mm * scale for v in (x_mm - dx, y_mm - dy, x_mm + dx, y_mm + dy))
    anchors = [(110, 70), (175, 70), (240, 75), (240, 165), (175, 172), (110, 165),
               (160, 95), (135, 140)]
    rows = [Characteristic(pos=len(anchors) - i, id=f"r{i + 1}", raw_text="1", nominal="1",
                           kind="dimension", target_region=box(x, y), confidence=0.995)
            for i, (x, y) in enumerate(anchors)]
    rows.append(Characteristic(pos=len(rows) + 1, id="boxed", raw_text="7", nominal="7",
                               kind="note", target_region=box(336, 244, 5, 3),
                               confidence=0.995))
    dump = PredictionDump(doc_id=DOC, config=RunConfig(), scale=scale,
                          page_rect=(0, 0, w, h),
                          result=ExtractionResult(characteristics=rows))
    save_dump(dump, runs / "r5-control")
    for k in range(n_copies):    # more docs sharing the one drawing
        save_dump(dump.model_copy(update={"doc_id": f"DOC-X{k}"}), runs / "r5-control")
        shutil.copy(originals / (DOC + _DRAWING), originals / (f"DOC-X{k}" + _DRAWING))
    return corpus


@pytest.fixture()
def outlined(corpus):
    return _outlined(corpus)


def test_measure_counts_outlines_bands_and_closes_on_an_outlined_page(outlined):
    tmp, runs, originals = outlined
    counts, _, vo, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None, reason
    assert counts["views_method"] == "ink" and "v4" in counts and "v2" in counts
    assert counts["views_with_outline"] >= 1 and counts["outline_none"] == 0
    # One outlined view: the ring and the two inner callouts are two bands.
    assert (counts["bands_sum"], counts["bands_views"]) == (2, 1)
    # Eligible for both orders alike (geometry); neither ends beside its start.
    assert counts["closes_on_start"] == {"v2": {"views": 1, "closes": 0},
                                         "v4": {"views": 1, "closes": 0}}
    assert counts["order_changed"] is True
    assert counts["n"] == 8     # the boxed row was dropped


def test_outline_none_counts_ink_views_without_an_outline(outlined, monkeypatch):
    """An ink view whose trace failed falls back to hull layers; that is the
    population `outline_none` counts."""
    from app.pipeline import views as views_mod
    tmp, runs, originals = outlined
    monkeypatch.setattr(views_mod, "view_outlines",
                        lambda im, title_box, views, scale: [None] * len(views))
    counts, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None and counts["views_method"] == "ink"
    assert counts["views_with_outline"] == 0 and counts["outline_none"] >= 1
    assert (counts["bands_sum"], counts["bands_views"]) == (0, 0)
    assert counts["order_changed"] is False


def test_a_doc_whose_order_changed_is_listed_by_salted_id(outlined, capsys):
    tmp, runs, originals = outlined
    parts = {DOC: {"run": "r5-control"}}
    assert cli.main(_args(tmp, runs, originals, parts=parts)) == 0
    out = _out(tmp)
    (h, doc), = out["runs"]["r5-control"]["docs"].items()
    assert doc["order_changed"] is True
    t = out["runs"]["r5-control"]["totals"]
    assert t["docs_order_changed"] == 1 and t["order_changed"] == [h]
    ft = out["feedback_totals"]
    assert ft["docs_order_changed"] == 1 and len(ft["order_changed"]) == 1
    printed = capsys.readouterr().out
    assert f"order_changed {h} r5-control" in printed
    assert "view_count_changed" not in printed
    assert DOC not in json.dumps(out)


def test_changed_docs_join_the_manifest_after_the_picks_without_duplicates(outlined):
    tmp, runs, originals = outlined
    parts = {DOC: {"run": "r5-control"}}
    assert cli.main(_args(tmp, runs, originals, "--manifest-out", str(tmp / "m.json"),
                          parts=parts)) == 0
    (entry,) = json.loads((tmp / "m.json").read_text())["runs"]
    assert len(entry["hashes"]) == len(set(entry["hashes"])) == 1


def test_at_most_five_changed_docs_are_added_to_the_manifest(corpus):
    tmp, runs, originals = _outlined(corpus, n_copies=8)
    assert cli.main(_args(tmp, runs, originals, "--manifest-out", str(tmp / "m.json"))) == 0
    (entry,) = json.loads((tmp / "m.json").read_text())["runs"]
    # 3 dev picks (by balloon count), then up to 5 changed docs not already picked.
    assert len(entry["hashes"]) == 3 + 5
    assert len(entry["hashes"]) == len(set(entry["hashes"]))


# --- the identity twin carries v4's positions --------------------------------

def test_the_identity_twin_carries_the_v4_positions_and_numbers_dropped_rows_after(outlined):
    """Keep-rule term 4 certifies the order in the renumbered twin, so the twin
    must hold exactly the positions v4 gave the measured rows; a row the boxed
    drop removed has none and is numbered after them, so every pos stays
    unique."""
    from app.pipeline import numbering
    from export_share import refresh_result
    tmp, runs, originals = outlined
    src_path = runs / "r5-control" / f"{DOC}{cli._PRED}"
    counts, dump, vo, reason = cli._measure(src_path, originals)
    assert reason is None, reason
    src = [c for c in dump.result.characteristics if not c.suggested]
    vo4 = {}
    rows, _, _ = refresh_result([c.model_copy(deep=True) for c in src], originals / (DOC + _DRAWING),
                                dump.scale, strict=True, views_out=vo4, drop_boxed=True,
                                rule="v4")
    v4_pos = {r.id: r.pos for r in rows}
    assert "boxed" not in v4_pos and len(v4_pos) == len(src) - 1
    # v4 differs from v2 here, and from the stored pos, so the test can tell.
    pts = [numbering.point_of(r) for r in rows]
    v2_ids = [rows[i].id for i in numbering.order_indices(
        pts, [r.id for r in rows], vo4["views"], vo4["title_box"])]
    assert v2_ids != [r.id for r in rows]
    assert {c.id: c.pos for c in src if c.id in v4_pos} != v4_pos

    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-")) == 0
    twin = load_dump(runs / "f1renum-r5-control" / f"{DOC}{cli._PRED}")
    got = {c.id: c.pos for c in twin.result.characteristics}
    assert {k: got[k] for k in v4_pos} == v4_pos
    assert got["boxed"] == len(src)
    assert all(c.view is None for c in twin.result.characteristics)


def test_renumbered_orders_dropped_rows_with_the_outlines(outlined, monkeypatch):
    """Dropped rows are numbered by v4 too (the same outlines), not by v2."""
    from app.pipeline import numbering
    tmp, runs, originals = outlined
    counts, dump, vo, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None and any(o is not None for o in vo["view_outlines"])
    seen = []
    real = numbering.order

    def spy(rows, views=None, title_box=None, outlines=None):
        seen.append(outlines)
        return real(rows, views, title_box, outlines=outlines)
    monkeypatch.setattr(numbering, "order", spy)
    cli._renumbered(dump, vo)
    assert seen == [vo["view_outlines"]]


# --- F1.3a keep-rule term 3: a v2 render for the visual check ----------------

@pytest.fixture()
def l_shape(corpus):
    """An L whose bounding box covers a second, inked part (tests/test_views.py
    `test_membership_follows_ink_not_the_bounding_box`, drawn here as a real
    page): ink membership and the box rule disagree on the anchors in the inner
    part's margin. One more row sits exactly inside a small plain rectangle, so
    the boxed drop `_measure` pins removes it."""
    import fitz
    tmp, runs, originals = corpus
    mm = 72 / 25.4
    scale = 300 / 72.0
    w, h = 420 * mm, 297 * mm
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    for x0, y0, x1, y1 in ((40, 40, 60, 200), (40, 180, 260, 200)):     # the L
        page.draw_rect(fitz.Rect(x0 * mm, y0 * mm, x1 * mm, y1 * mm),
                       color=None, fill=(0, 0, 0))
    page.draw_rect(fitz.Rect(120 * mm, 60 * mm, 220 * mm, 150 * mm),
                   color=(0, 0, 0), width=3 * mm)
    page.draw_rect(fitz.Rect(300 * mm, 240 * mm, 312 * mm, 248 * mm),  # boxed note
                   color=(0, 0, 0), width=0.5 * mm)
    doc.save(originals / (DOC + _DRAWING))
    doc.close()

    def box(x_mm, y_mm, dx=5, dy=3):
        return tuple(v * mm * scale for v in (x_mm - dx, y_mm - dy, x_mm + dx, y_mm + dy))
    anchors = [(50, 100), (150, 190), (121, 100), (225, 100), (50, 60),
               (100, 190), (170, 60), (170, 150), (224, 130)]
    rows = [Characteristic(pos=i + 1, id=f"r{i + 1}", raw_text="1", nominal="1",
                           kind="dimension", target_region=box(x, y), confidence=0.995)
            for i, (x, y) in enumerate(anchors)]
    rows.append(Characteristic(pos=len(rows) + 1, id="boxed", raw_text="7", nominal="7",
                               kind="note", target_region=box(306, 244, 5, 3),
                               confidence=0.995))
    save_dump(PredictionDump(doc_id=DOC, config=RunConfig(), scale=scale,
                             page_rect=(0, 0, w, h),
                             result=ExtractionResult(characteristics=rows)),
              runs / "r5-control")
    return corpus


def _l_shape_rows(l_shape):
    tmp, runs, originals = l_shape
    dump = load_dump(runs / "r5-control" / f"{DOC}{cli._PRED}")
    return dump, [c for c in dump.result.characteristics if not c.suggested], \
        originals / (DOC + _DRAWING)


def test_refresh_result_rule_v2_numbers_by_v2_and_sets_no_membership(l_shape):
    """The visual check compares v3 renders with v2 renders, so the export must
    be able to number by v2: v2's own views, no ink membership."""
    from app.pipeline import numbering
    from export_share import refresh_result
    dump, src, drawing = _l_shape_rows(l_shape)
    vo, v2v = {}, {}
    v3, _, _ = refresh_result([c.model_copy(deep=True) for c in src], drawing, dump.scale,
                              strict=True, drop_boxed=True, v2_views_out=v2v, rule="v3")
    v2, _, _ = refresh_result([c.model_copy(deep=True) for c in src], drawing, dump.scale,
                              strict=True, drop_boxed=True, rule="v2", views_out=vo)
    assert all(r.view is None for r in v2)
    assert vo["views"] == v2v["views"]
    want = [r.id for r in numbering.order(
        [c.model_copy(update={"view": None}) for c in v2], v2v["views"], vo["title_box"])]
    assert [r.id for r in v2] == want and [r.pos for r in v2] == list(range(1, len(v2) + 1))
    # v3 orders this page differently (the default is v4: see
    # test_plain_rect.py test_refresh_result_defaults_to_v4_with_v2_views_and_outlines).
    assert [r.id for r in v3] != want


def test_refresh_result_refuses_an_unknown_rule(l_shape):
    from export_share import refresh_result
    dump, src, drawing = _l_shape_rows(l_shape)
    with pytest.raises(ValueError):
        refresh_result(src, drawing, dump.scale, rule="v5")


def test_export_share_numbering_flag_reaches_refresh_result(l_shape, monkeypatch):
    import export_share
    tmp, runs, originals = l_shape
    seen = []
    real = export_share.refresh_result

    def spy(*a, **k):
        seen.append(k.get("rule", "default"))
        return real(*a, **k)
    monkeypatch.setattr(export_share, "refresh_result", spy)
    base = ["--root", str(tmp / "client-root"), "--pdfs", str(originals), "--run", str(runs / "r5-control"),
            "--ids", DOC]
    assert export_share.main([*base, "--numbering", "v3", "--out", str(tmp / "v3")]) == 0
    assert export_share.main([*base, "--numbering", "v2", "--out", str(tmp / "v2")]) == 0
    assert seen == ["v3", "v2"]
