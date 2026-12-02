"""A truncated detection list must keep its complete items.

`VLMBackend.detect_regions` caps generation at a token budget, so a dense tile's
JSON array can end mid-item. The old parser sliced `find("[")..rfind("]")` and
json.loads'd it: with no closing bracket (or an `rfind` that lands inside an
item's own box array) the whole tile became `[]`, silently losing every
callout on it. These pin the salvage and the status that lets telemetry count it.
"""
import pytest
from PIL import Image

from app.pipeline.detect import (detect_characteristics, parse_detections,
                                 parse_detections_status)

_A = '{"box": [10, 10, 50, 30], "kind": "dimension", "conf": 0.9}'
_B = '{"box": [60, 10, 90, 30], "kind": "gdt", "conf": 0.8}'


def _boxes(items):
    return [d.box for d in items]


def test_complete_array_is_ok():
    items, status = parse_detections_status(f"[{_A}, {_B}]")
    assert status == "ok" and _boxes(items) == [(10, 10, 50, 30), (60, 10, 90, 30)]


def test_empty_array_is_ok_not_empty():
    assert parse_detections_status("[]") == ([], "ok")


def test_cut_mid_item_keeps_the_complete_items():
    items, status = parse_detections_status(f'[{_A}, {{"box": [60, 10, 9')
    assert status == "salvaged" and _boxes(items) == [(10, 10, 50, 30)]


def test_cut_after_a_comma_is_salvaged():
    items, status = parse_detections_status(f"[{_A}, {_B},")
    assert status == "salvaged" and len(items) == 2


def test_rfind_inside_an_item_box_is_salvaged_not_lost():
    # The last "]" is the closing bracket of the second item's box array.
    items, status = parse_detections_status(f'[{_A}, {{"box": [60, 10, 90, 30]')
    assert status == "salvaged" and _boxes(items) == [(10, 10, 50, 30)]
    assert parse_detections(f'[{_A}, {{"box": [60, 10, 90, 30]') == items


def test_fences_and_prose_still_work():
    raw = f"Here you go:\n```json\n[{_A}]\n```\nDone."
    items, status = parse_detections_status(raw)
    assert status == "ok" and len(items) == 1


def test_fenced_and_truncated():
    items, status = parse_detections_status(f"```json\n[{_A}, {{\"box\": [1,")
    assert status == "salvaged" and len(items) == 1


def test_no_bracket_is_empty():
    assert parse_detections_status("no callouts here") == ([], "empty")
    assert parse_detections_status("") == ([], "empty")


def test_bracket_plus_garbage_is_failed():
    assert parse_detections_status("[ nonsense") == ([], "failed")
    assert parse_detections_status('[{"box": [1, 2') == ([], "failed")


def test_invalid_items_are_still_dropped_when_salvaging():
    bad = '{"box": [50, 50, 10, 10]}'          # inverted box
    items, status = parse_detections_status(f"[{bad}, {_A}, {{")
    assert status == "salvaged" and _boxes(items) == [(10, 10, 50, 30)]


class _Stub:
    """Backend whose tiles return a truncated list; sets the status the way
    VLMBackend does."""
    def __init__(self, raws, with_status=True):
        self.raws, self.with_status, self.i = list(raws), with_status, 0
        self.capped = [False]

    def detect_regions(self, image):
        raw = self.raws[self.i % len(self.raws)]
        self.i += 1
        items, status = parse_detections_status(raw)
        if self.with_status:
            self.last_detect_status = status
            self.last_detect_capped = self.capped[(self.i - 1) % len(self.capped)]
        return items


def test_detect_characteristics_accumulates_tile_status():
    stub = _Stub([f"[{_A}", f"[{_A}]", "nothing", "[ junk"])
    stub.capped = [True, False, False, False]
    stats = {}
    dets = detect_characteristics(Image.new("RGB", (2000, 1500), "white"), stub,
                                  tile=1000, overlap=0.0, stats=stats)
    assert stats["tiles"] == 4
    assert stats["salvaged"] == 1 and stats["empty"] == 1 and stats["failed"] == 1
    assert stats["ok"] == 1 and stats["unknown"] == 0 and stats["error"] == 0
    assert stats["capped"] == 1
    assert len(dets) >= 1


def test_backend_without_status_counts_as_unknown_not_zero():
    stub = _Stub([f"[{_A}]"], with_status=False)
    stats = {}
    detect_characteristics(Image.new("RGB", (1000, 1000), "white"), stub,
                           tile=1000, overlap=0.0, stats=stats)
    assert stats["tiles"] == 1 and stats["unknown"] == 1
    assert stats["salvaged"] == stats["failed"] == stats["empty"] == stats["ok"] == 0


def test_extract_stores_detect_stats_and_old_results_stay_unmeasured(tmp_path):
    import fitz
    from app.models import ExtractionResult
    from app.pipeline.extract import extract

    path = tmp_path / ("sheet" + ".p" + "df")
    doc = fitz.open()
    doc.new_page(width=842, height=595)
    doc.save(path)
    doc.close()
    stub = _Stub([f"[{_A}, {{\"box\": [1,"])
    result = extract(path, tmp_path / "work", dpi=72, backend=stub, detect_only=True)
    assert result.detect_stats["tiles"] == 1 and result.detect_stats["salvaged"] == 1
    # None, not a zero dict, is what every pre-D1 dump must read back as.
    assert ExtractionResult(characteristics=[]).detect_stats is None


def test_detect_max_tokens_is_a_recorded_knob_against_a_frozen_baseline():
    from app.pipeline.detect import active_knobs, resolve_detect_max_tokens
    assert resolve_detect_max_tokens({}) == 2048
    assert active_knobs(env={})["detect_max_tokens"] == 2048
    # The old budget records nothing, so every pre-D1 dump config still matches.
    assert "detect_max_tokens" not in active_knobs(env={"SINDRI_DETECT_MAX_TOKENS": "1024"})
    assert active_knobs(env={"SINDRI_DETECT_MAX_TOKENS": "3000"})["detect_max_tokens"] == 3000


def test_malformed_detect_max_tokens_is_refused_not_defaulted():
    """Like the crop knobs: a silent fallback would serve the control config
    under an arm's run name."""
    from app.pipeline.detect import resolve_detect_max_tokens
    for bad in ("lots", "0", "-5", "1.5"):
        with pytest.raises(ValueError, match="SINDRI_DETECT_MAX_TOKENS"):
            resolve_detect_max_tokens({"SINDRI_DETECT_MAX_TOKENS": bad})
    assert resolve_detect_max_tokens({"SINDRI_DETECT_MAX_TOKENS": ""}) == 2048


def test_active_knobs_refuses_a_malformed_cap():
    from app.pipeline.detect import active_knobs
    with pytest.raises(ValueError):
        active_knobs(env={"SINDRI_DETECT_MAX_TOKENS": "lots"})


def _scored(stats):
    from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                                 PredictionDump, ReviewCostWeights, RunConfig)
    from app.eval.score import score_doc
    from app.models import ExtractionResult
    rect = (0.0, 0.0, 600.0, 400.0)
    gold = GoldDoc(doc_id="D", pdf="d.pdf", excel="d.xlsx", page_rect=rect,
                   characteristics=[GoldCharacteristic(
                       balloon=1, position_pt=(100.0, 100.0), char_type="Distance",
                       nominal="10")])
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=300),
                          scale=300 / 72.0, page_rect=rect,
                          result=ExtractionResult(characteristics=[], detect_stats=stats))
    return score_doc(dump, gold, ReviewCostWeights(), MatchParams())


def test_digest_totals_detect_stats_and_counts_unmeasured_dumps():
    from app.eval.models import MatchParams, ReviewCostWeights, RunConfig
    from app.eval.report import aggregate, summarize
    a = {"tiles": 4, "ok": 2, "salvaged": 1, "failed": 0, "empty": 1, "unknown": 0,
         "error": 0, "capped": 1}
    b = {"tiles": 3, "ok": 3, "salvaged": 0, "failed": 0, "empty": 0, "unknown": 0,
         "error": 0, "capped": 0}
    report = aggregate("r", RunConfig(model_id="stub"), ReviewCostWeights(),
                       MatchParams(), [_scored(a), _scored(b), _scored(None)])
    digest = summarize(report, lambda d: "hashed")
    t = digest["detect_stats"]
    assert t["tiles"] == 7 and t["salvaged"] == 1 and t["ok"] == 5
    assert t["capped"] == 1
    assert digest["detect_not_measured"] == 1
    partition = ("ok", "salvaged", "failed", "empty", "unknown", "error")
    assert t["tiles"] == sum(t[k] for k in partition)


def test_a_closed_array_followed_by_a_later_bracket_is_ok_not_salvaged():
    """`rfind("]")` lands in the trailing note, the whole-slice parse fails, and
    the salvage path used to report a COMPLETE array as truncated -- inflating
    the one number that confirms or refutes the whole hypothesis."""
    items, status = parse_detections_status(f"[{_A}] (see note [1])")
    assert status == "ok" and len(items) == 1
    items, status = parse_detections_status(f"[{_A}]\n[{_B}]")
    assert status == "ok" and _boxes(items) == [(10, 10, 50, 30)]
    assert parse_detections_status("[] and a note [2]") == ([], "ok")


def test_a_bracket_in_leading_prose_does_not_hide_the_array():
    items, status = parse_detections_status(f"As in figure [1]:\n[{_A}, {_B}]")
    assert status == "ok" and len(items) == 2
    items, status = parse_detections_status(f"see [1] then [{_A}, {{\"box\": [1,")
    assert status == "salvaged" and len(items) == 1


def test_a_backend_exception_is_an_error_not_a_failed_parse():
    class Boom:
        def detect_regions(self, image):
            raise RuntimeError("cuda oom")

    stats = {}
    detect_characteristics(Image.new("RGB", (1000, 1000), "white"), Boom(),
                           tile=1000, overlap=0.0, stats=stats)
    assert stats["error"] == 1 and stats["failed"] == 0 and stats["tiles"] == 1


def test_the_hybrid_backend_proxies_the_detect_backends_telemetry():
    from app.pipeline.ocr.hybrid_backend import HybridBackend

    class Det:
        last_detect_status = "salvaged"
        last_detect_capped = True

    h = object.__new__(HybridBackend)
    h.detect_backend = Det()
    assert h.last_detect_status == "salvaged" and h.last_detect_capped is True
    h.detect_backend = object()
    assert h.last_detect_status is None and h.last_detect_capped is None


def test_a_detection_entirely_off_the_page_is_dropped_not_fatal(tmp_path):
    """r6, 2026-12-01: three documents failed whole with ValueError from
    `image.crop` in `_prep_crop`. The detector can return coordinates outside
    the tile it was shown (a runaway list cut by the token cap, now kept by the
    salvage), so a box can lie wholly past the page's right or bottom edge.
    `_clamp` clips each edge on its own, leaving x0 > x1; the read pad rescues
    an overshoot under 24 px and anything more crashed the document. A box with
    no area on the page can be neither read nor ballooned: drop it, keep the
    rest of the drawing."""
    import fitz
    from app.pipeline.detect import Detection
    from app.pipeline.extract import extract
    from tests.conftest import StubVLMBackend

    path = tmp_path / ("sheet" + ".p" + "df")
    doc = fitz.open()
    doc.new_page(width=842, height=595)          # 842 x 595 px at 72 dpi
    doc.save(path)
    doc.close()
    on_page = Detection(box=(100, 100, 220, 140), kind="dimension", conf=0.9)
    off_right = Detection(box=(900, 100, 960, 140), kind="dimension", conf=0.9)
    off_below = Detection(box=(100, 700, 220, 740), kind="dimension", conf=0.9)
    backend = StubVLMBackend(detections=[on_page, off_right, off_below])

    result = extract(path, tmp_path / "work", dpi=72, backend=backend)

    rows = [*result.characteristics, *result.suggestions]
    assert len(rows) == 1, [c.target_region for c in rows]
    x0, y0, x1, y1 = rows[0].target_region
    assert x1 > x0 and y1 > y0 and x1 <= 842 and y1 <= 595
