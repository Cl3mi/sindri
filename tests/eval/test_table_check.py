"""score --table-check prices B3b (docs/plans/2026-12-07-b3b-table-drop-registration.md):
the table regions come from the rendered page, the rule is applied to
class_check's pinned B3 control, and the copy is re-scored under B3a's keep
rule. Synthetic drawings only."""
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                             PredictionDump, ReviewCostWeights, RunConfig)
from app.eval.table_check import table_check
from app.models import Characteristic, ExtractionResult

SCALE = 300 / 72.0
RECT = (0.0, 0.0, 1191.0, 842.0)


def _box(x, y, w=15, h=5):
    return (SCALE * (x - w), SCALE * (y - h), SCALE * (x + w), SCALE * (y + h))


def _row(pos, x, y, raw, kind="dimension"):
    return Characteristic(pos=pos, kind=kind, raw_text=raw, confidence=0.995,
                          target_region=_box(x, y))


@dataclass
class _Render:
    png_path: Path
    scale: float
    page_rect: tuple
    width: int
    height: int


def _setup(tmp_path, monkeypatch, scale=SCALE):
    page = Image.new("RGB", (int(1191 * SCALE), int(842 * SCALE)), "white")
    d = ImageDraw.Draw(page)
    for r in range(4):                        # a 3 x 4 ruled table, 300 x 100 px cells
        for c in range(3):
            x, y = 2000 + 300 * c, 2000 + 100 * r
            d.rectangle((x, y, x + 300, y + 100), outline="black", width=3)
    png = tmp_path / "page.png"
    page.save(png)
    monkeypatch.setattr(
        "app.eval.table_check.render_page",
        lambda pdf, dpi=200, out_dir=None, **kw: _Render(png, scale, RECT,
                                                         page.width, page.height))
    chars = [_row(1, 300, 300, "20 ±0,1"),                   # correct, outside
             _row(2, 560, 500, "12 ±0,1"),                   # table cell, unflagged
             _row(3, 560, 540, "S235JR", kind="material")]   # table, exempt
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars))
    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=RECT, characteristics=[
        GoldCharacteristic(balloon=1, position_pt=(300, 300), char_type="Distance",
                           nominal="20", upper_tol="0,1", lower_tol="-0,1")])
    return {"D": dump}, {"D": gold}


def _run(dumps, golds, drawings=None):
    return table_check(dumps, golds, ["D"], drawings if drawings is not None
                       else {"D": Path("d")}, ReviewCostWeights(), MatchParams())


def test_a_table_cell_goes_to_the_tray_and_the_material_row_stays(tmp_path,
                                                                   monkeypatch):
    dumps, golds = _setup(tmp_path, monkeypatch)
    r = _run(dumps, golds)
    assert (r["tables"], r["docs_with_tables"]) == (1, 1)
    assert r["fired_by_kind"] == {"dimension": 1}
    assert r["exempt"] == {"material_core": 1, "gdt": 0}
    assert r["dropped"]["false_unflagged"] == 1
    c, a = r["control"], r["after"]
    assert a["counts"]["false_detection"] == c["counts"]["false_detection"] - 1
    assert a["phantom"] == c["phantom"] - 1
    assert a["delivered_precision"] > c["delivered_precision"]
    assert r["passes"] is True
    # The stored dump is never modified.
    assert len(dumps["D"].result.characteristics) == 3


def test_a_mismatched_render_finds_no_table_and_drops_nothing(tmp_path, monkeypatch):
    dumps, golds = _setup(tmp_path, monkeypatch, scale=SCALE + 1.0)
    r = _run(dumps, golds)
    assert (r["scale_mismatch"], r["tables"]) == (1, 0)
    assert r["dropped"]["fired"] == 0
    # The rule never ran here: not exercised, never a fail (registration §4).
    assert r["passes"] == "not_exercised"


def test_a_document_without_its_drawing_is_counted(tmp_path, monkeypatch):
    dumps, golds = _setup(tmp_path, monkeypatch)
    r = _run(dumps, golds, drawings={})
    assert (r["no_drawing"], r["tables"]) == (1, 0)
