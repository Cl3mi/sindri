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


# --- F1.3a: banded / v2 / v3 side by side, with the rank metric --------------

def test_each_doc_reports_jump_and_rank_stats_for_banded_v2_and_v3(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    (doc,) = _out(tmp)["runs"]["r5-control"]["docs"].values()
    for order in ("banded", "v2", "v3"):
        assert set(doc[order]) == {"jump", "rank"}
        assert set(doc[order]["jump"]) == {"n", "long_jumps", "path"}
        assert set(doc[order]["rank"]) == {"steps", "rank_sum", "rank_mean", "rank_p90", "hard_steps"}
        assert doc[order]["rank"]["steps"] == 7
    # F1's keys stay readable: old = the banded order, new = today's (v2) rule.
    assert doc["old"] == doc["banded"]["jump"] and doc["new"] == doc["v2"]["jump"]


def test_v2_is_run_on_the_same_points_with_v2_views_and_no_membership(corpus, monkeypatch):
    """v3's rows carry ink membership; the control must not see it, or v2 would
    silently become v3 and the comparison would measure nothing."""
    from app.pipeline import numbering
    tmp, runs, originals = corpus
    seen = []
    real = numbering.order_indices

    def spy(points, ids, views, title_box, membership=None):
        seen.append((len(points), views, membership))
        return real(points, ids, views, title_box, membership)
    monkeypatch.setattr(numbering, "order_indices", spy)
    assert cli.main(_args(tmp, runs, originals)) == 0
    # The one call with views and no membership is the v2 control.
    v2 = [c for c in seen if c[1] and c[2] is None]
    assert len(v2) == 1 and v2[0][0] == 8


def test_totals_sum_long_jumps_and_hard_steps_per_order_and_pool_the_rank_mean(corpus, capsys):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    out = _out(tmp)
    t = out["runs"]["r5-control"]["totals"]
    (doc,) = out["runs"]["r5-control"]["docs"].values()
    for order in ("banded", "v2", "v3"):
        assert t["long_jumps"][order] == doc[order]["jump"]["long_jumps"]
        assert t["hard_steps"][order] == doc[order]["rank"]["hard_steps"]
        assert t["rank_mean"][order] == doc[order]["rank"]["rank_mean"]
    assert t["old_long_jumps"] == t["long_jumps"]["banded"]
    assert t["new_long_jumps"] == t["long_jumps"]["v2"]
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("r5-control:"))
    b, v2, v3 = (t["long_jumps"][o] for o in ("banded", "v2", "v3"))
    hb, h2, h3 = (t["hard_steps"][o] for o in ("banded", "v2", "v3"))
    assert f"long_jumps banded/v2/v3 {b}/{v2}/{v3}" in line
    assert f"hard_steps banded/v2/v3 {hb}/{h2}/{h3}" in line
    assert "reassigned 0 s2p 0 p2s 0 none" in line and "viasat" in line


def test_feedback_totals_carry_the_same_per_order_keys(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, parts={DOC: {"run": "r5-control"}})) == 0
    ft = _out(tmp)["feedback_totals"]
    assert set(ft["long_jumps"]) == set(ft["hard_steps"]) == {"banded", "v2", "v3"}


# --- views_v2: where v3's parts changed the view count ------------------------

@pytest.fixture()
def f1_differs(monkeypatch):
    """v2's detection finds one more view than v3's, whatever the drawing.
    detect_views_v3 never calls detect_views, so only the control is patched."""
    from app.pipeline import views as views_mod
    real = views_mod.detect_views

    def fake(image, title_box, anchors, scale, barriers=True, fold=True):
        views, method = real(image, title_box, anchors, scale, barriers, fold)
        if views:
            views = list(views) + [[0.0, 0.0, 1.0, 1.0]]
        return views, method
    monkeypatch.setattr(views_mod, "detect_views", fake)


def test_each_doc_records_the_v2_view_count_next_to_views(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    out = _out(tmp)
    (h, doc), = out["runs"]["r5-control"]["docs"].items()
    assert doc["views_v2"] == doc["views"]          # the sample has no satellite
    t = out["runs"]["r5-control"]["totals"]
    assert t["docs_view_count_changed"] == 0 and t["view_count_changed"] == []


def test_a_doc_whose_view_count_changed_is_listed_by_salted_id(corpus, f1_differs, capsys):
    tmp, runs, originals = corpus
    parts = {DOC: {"run": "r5-control"}}
    assert cli.main(_args(tmp, runs, originals, parts=parts)) == 0
    out = _out(tmp)
    (h, doc), = out["runs"]["r5-control"]["docs"].items()
    assert doc["views_v2"] == doc["views"] + 1
    t = out["runs"]["r5-control"]["totals"]
    assert t["docs_view_count_changed"] == 1 and t["view_count_changed"] == [h]
    ft = out["feedback_totals"]
    assert ft["docs_view_count_changed"] == 1 and len(ft["view_count_changed"]) == 1
    assert f"view_count_changed {h}" in capsys.readouterr().out
    assert DOC not in json.dumps(out)


def test_changed_docs_join_the_manifest_after_the_picks_without_duplicates(corpus, f1_differs):
    tmp, runs, originals = corpus
    parts = {DOC: {"run": "r5-control"}}
    assert cli.main(_args(tmp, runs, originals, "--manifest-out", str(tmp / "m.json"),
                          parts=parts)) == 0
    (entry,) = json.loads((tmp / "m.json").read_text())["runs"]
    assert len(entry["hashes"]) == len(set(entry["hashes"])) == 1


def test_at_most_five_changed_docs_are_added_to_the_manifest(corpus, f1_differs):
    tmp, runs, originals = corpus
    src = runs / "r5-control" / f"{DOC}{cli._PRED}"
    for k in range(8):       # eight more docs sharing the one sample drawing
        d = load_dump(src)
        d.doc_id = f"DOC-X{k}"
        save_dump(d, runs / "r5-control")
        shutil.copy(originals / (DOC + _DRAWING), originals / (f"DOC-X{k}" + _DRAWING))
    assert cli.main(_args(tmp, runs, originals, "--manifest-out", str(tmp / "m.json"))) == 0
    (entry,) = json.loads((tmp / "m.json").read_text())["runs"]
    # 3 dev picks (by balloon count), then up to 5 changed docs not already picked.
    assert 3 < len(entry["hashes"]) <= 3 + 5
    assert len(entry["hashes"]) == len(set(entry["hashes"]))


def test_the_pooled_rank_mean_comes_from_the_raw_sum_not_rounded_means(corpus):
    from numbering_check import _Totals
    t = _Totals()
    # 6 steps with rank sums 3 and 4: the raw pool is 7/12 = 0.583, while the
    # rounded per-doc means (0.5, 0.667) pool to 0.584.
    def doc(steps, rank_sum):
        r = {"steps": steps, "rank_sum": rank_sum, "rank_mean": round(rank_sum / steps, 3),
             "rank_p90": 0, "hard_steps": 0}
        j = {"n": steps + 1, "long_jumps": 0, "path": 0.0}
        c = {"n": steps + 1, "views": 1, "views_v2": 1, "views_method": "ink",
             "old": j, "new": j, "rows_reassigned": 2, "membership_none": 1,
             "islands_satellite_to_part": 1, "islands_part_to_satellite": 0,
             "members_via_satellite": 3, "parts_without_balloons": 1}
        c.update({o: {"jump": j, "rank": r} for o in ("banded", "v2", "v3")})
        return c
    t.add(doc(6, 3), "a")
    t.add(doc(6, 4), "b")
    done = t.done()
    assert done["rank_mean"]["v2"] == 0.583
    # The F1.3a counters are summed across documents.
    assert (done["rows_reassigned"], done["membership_none"],
            done["islands_satellite_to_part"], done["islands_part_to_satellite"],
            done["members_via_satellite"], done["parts_without_balloons"]) == (4, 2, 2, 0, 6, 2)


@pytest.fixture()
def two_parts(corpus):
    """Two equal rectangular parts, the second holding ONE balloon: v2 folds it
    away as a satellite, v3 keeps it as a part (it has as much ink)."""
    import fitz
    tmp, runs, originals = corpus
    mm = 72 / 25.4
    scale = 300 / 72.0
    doc = fitz.open()
    page = doc.new_page(width=842, height=595)
    for x0 in (40, 220):
        page.draw_rect(fitz.Rect(x0 * mm, 40 * mm, (x0 + 100) * mm, 140 * mm),
                       color=(0, 0, 0), width=3 * mm)
    doc.save(originals / (DOC + _DRAWING))
    doc.close()

    def box(x_mm, y_mm):
        return tuple(v * mm * scale for v in (x_mm - 5, y_mm - 3, x_mm + 5, y_mm + 3))
    rows = [Characteristic(pos=i + 1, id=f"r{i + 1}", raw_text="1", nominal="1",
                           kind="dimension", target_region=box(x, y), confidence=0.995)
            for i, (x, y) in enumerate([(60, 40), (70, 40), (80, 40), (270, 90)])]
    save_dump(PredictionDump(doc_id=DOC, config=RunConfig(), scale=scale,
                             page_rect=(0, 0, 842, 595),
                             result=ExtractionResult(characteristics=rows)),
              runs / "r5-control")
    return corpus


def test_measure_counts_an_island_that_v3_promotes_from_satellite_to_part(two_parts):
    tmp, runs, originals = two_parts
    counts, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None, reason
    assert "v3" in counts and "v2" in counts
    assert counts["islands_satellite_to_part"] == 1
    assert counts["islands_part_to_satellite"] == 0
    assert counts["rows_reassigned"] >= 0 and "members_via_satellite" in counts
    assert counts["membership_none"] >= 0 and counts["views_v2"] < counts["views"]



# --- F1.3a: the identity twin carries v3's positions -------------------------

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


def test_the_identity_twin_carries_the_v3_positions_not_the_box_rule(l_shape):
    """Keep-rule term 4 certifies the order in the renumbered twin, so the twin
    must hold v3's order. Stored rows predate v3 (no `view`), so ordering them
    with v3's views alone falls back to the box rule: v3's views, not v3."""
    from app.pipeline import numbering
    from export_share import refresh_result
    tmp, runs, originals = l_shape
    src_path = runs / "r5-control" / f"{DOC}{cli._PRED}"
    counts, dump, vo, reason = cli._measure(src_path, originals)
    assert reason is None, reason
    # The integration case: ink moved rows, and v3's order is not v2's.
    assert counts["rows_reassigned"] > 0
    src = [c for c in dump.result.characteristics if not c.suggested]
    v2v = {}
    rows, _, _ = refresh_result([c.model_copy(deep=True) for c in src], originals / (DOC + _DRAWING),
                                dump.scale, strict=True, v2_views_out=v2v, drop_boxed=True,
                                rule="v3")
    v3_pos = {r.id: r.pos for r in rows}
    assert "boxed" not in v3_pos and len(v3_pos) == len(src) - 1
    pts = [numbering.point_of(r) for r in rows]
    v2_ids = [rows[i].id for i in numbering.order_indices(
        pts, [r.id for r in rows], v2v["views"], vo["title_box"])]
    assert v2_ids != [r.id for r in rows]

    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-")) == 0
    twin = load_dump(runs / "f1renum-r5-control" / f"{DOC}{cli._PRED}")
    got = {c.id: c.pos for c in twin.result.characteristics}
    assert {k: got[k] for k in v3_pos} == v3_pos
    # The box rule on v3's views gives a different order, so the test can tell.
    box_rule = {c.id: k for k, c in enumerate(numbering.order(
        [c for c in src if c.id in v3_pos], vo["views"], vo["title_box"]), 1)}
    assert box_rule != v3_pos
    # The boxed row has no v3 position; it is numbered after them.
    assert got["boxed"] == len(src)
    assert all(c.view is None for c in twin.result.characteristics)


# --- F1.3a keep-rule term 3: a v2 render for the visual check ----------------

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
    # v3 orders this page differently (the default is v2: see
    # test_refresh_result_defaults_to_v2).
    assert [r.id for r in v3] != want


def test_refresh_result_refuses_an_unknown_rule(l_shape):
    from export_share import refresh_result
    dump, src, drawing = _l_shape_rows(l_shape)
    with pytest.raises(ValueError):
        refresh_result(src, drawing, dump.scale, rule="v4")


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


# --- F1.3a counters: populations and parts_without_balloons -------------------

def test_membership_none_counts_ink_documents_only(corpus, monkeypatch):
    """On a clusters/banded document there is no ink membership to fall back
    from, so its rows' None must not inflate the counter."""
    from app.pipeline import views as views_mod
    tmp, runs, originals = corpus

    def clusters(image, title_box, anchors, scale, stats=None):
        views, method = views_mod.detect_views(None, title_box, anchors, scale)
        return views, method, [None] * len(anchors)
    monkeypatch.setattr(views_mod, "detect_views_v3", clusters)
    counts, _, _, reason = cli._measure(runs / "r5-control" / f"{DOC}{cli._PRED}", originals)
    assert reason is None and counts["views_method"] != "ink"
    assert counts["membership_none"] == 0


def test_parts_without_balloons_is_measured_totalled_and_printed(two_parts, monkeypatch, capsys):
    from app.pipeline import views as views_mod
    tmp, runs, originals = two_parts
    real = views_mod.detect_views_v3

    def spy(*a, stats=None, **k):
        out = real(*a, stats=stats, **k)
        if stats is not None:
            stats["parts_without_balloons"] = 3
        return out
    monkeypatch.setattr(views_mod, "detect_views_v3", spy)
    assert cli.main(_args(tmp, runs, originals)) == 0
    out = _out(tmp)
    (doc,) = out["runs"]["r5-control"]["docs"].values()
    assert doc["parts_without_balloons"] == 3
    assert out["runs"]["r5-control"]["totals"]["parts_without_balloons"] == 3
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("r5-control:"))
    assert line.endswith("empty 3")
