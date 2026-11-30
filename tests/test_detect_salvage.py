"""A truncated detection list must keep its complete items.

`VLMBackend.detect_regions` caps generation at a token budget, so a dense tile's
JSON array can end mid-item. The old parser sliced `find("[")..rfind("]")` and
json.loads'd it: with no closing bracket (or an `rfind` that lands inside an
item's own box array) the whole tile became `[]`, silently losing every
callout on it. These pin the salvage and the status that lets telemetry count it.
"""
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

    def detect_regions(self, image):
        raw = self.raws[self.i % len(self.raws)]
        self.i += 1
        items, status = parse_detections_status(raw)
        if self.with_status:
            self.last_detect_status = status
        return items


def test_detect_characteristics_accumulates_tile_status():
    stub = _Stub([f"[{_A}", f"[{_A}]", "nothing", "[ junk"])
    stats = {}
    dets = detect_characteristics(Image.new("RGB", (2000, 1500), "white"), stub,
                                  tile=1000, overlap=0.0, stats=stats)
    assert stats["tiles"] == 4
    assert stats["salvaged"] == 1 and stats["empty"] == 1 and stats["failed"] == 1
    assert stats["ok"] == 1 and stats["unknown"] == 0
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
