"""Arm B (docs/plans/2026-12-04-paddle-proposals-registration.md): before any
tray pricing, do a text detector's proposals even land on the misses the VLM
detector never boxed? September asked this of tesseract (6 of 58 isolated dev
misses, NO-GO); this check asks it of any proposer with the SAME filter, so the
detector is the only variable. The counting core is tested with proposals
injected; the identity gate -- the isolated set reproduces
DocScore.missed_isolated exactly -- is what makes the coverage number
trustworthy. Synthetic drawings only."""
from dataclasses import dataclass
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                             PredictionDump, ReviewCostWeights, RunConfig)
from app.eval.proposal_check import (count_doc, dimension_lines, not_covered,
                                     paddle_lines, propose, proposal_check,
                                     tesseract_lines, unrotate_box)
from app.eval.score import score_doc
from app.models import Characteristic, ExtractionResult

SCALE = 300 / 72.0
RECT = (0.0, 0.0, 1191.0, 842.0)


def _box(x, y, w=15, h=5):
    return (SCALE * (x - w), SCALE * (y - h), SCALE * (x + w), SCALE * (y + h))


def _case(suggestions=()):
    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=RECT,
                   characteristics=[
        GoldCharacteristic(balloon=1, position_pt=(100, 100), nominal="20"),
        GoldCharacteristic(balloon=2, position_pt=(700, 500), nominal="7"),
        GoldCharacteristic(balloon=3, position_pt=(1000, 100), nominal="9"),
        # Contended: a prediction sits near it but pairs elsewhere is hard to
        # build; a second gold beside matched gold 1 is missed AND near a pred.
        GoldCharacteristic(balloon=4, position_pt=(110, 104), nominal="33"),
    ])
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=[
        Characteristic(pos=1, nominal="20", raw_text="20",
                       target_region=_box(100, 100))],
                          suggestions=list(suggestions)))
    s = score_doc(dump, gold, ReviewCostWeights(), MatchParams())
    return dump, gold, s


def test_coverage_counts_isolated_misses_with_a_proposal_in_the_gate():
    dump, gold, s = _case()
    assert (s.missed_isolated, s.missed_contended) == (2, 1)
    props = [_box(705, 500), _box(300, 800)]   # near gold 2; far from all
    c = count_doc(dump, gold, s, props, MatchParams())
    assert c == {"isolated": 2, "isolated_covered": 1, "contended": 1,
                 "contended_covered": 0, "isolated_near_tray": 0,
                 "proposals": 2, "near_unmatched_gold": 1,
                 "near_matched_gold": 0, "far_from_gold": 1}


def test_a_tray_row_near_an_isolated_miss_is_counted_apart():
    """A suggestion is not a prediction, so the miss stays isolated in the
    score; but the value is already in front of the reviewer, which says how
    much of the gap the tray reaches today."""
    tray = Characteristic(pos=9, nominal="9", raw_text="9",
                          target_region=_box(1002, 100))
    dump, gold, s = _case(suggestions=[tray])
    assert s.missed_isolated == 2
    c = count_doc(dump, gold, s, [], MatchParams())
    assert c["isolated_near_tray"] == 1


def test_identity_gate_refuses_a_diverging_isolated_set():
    dump, gold, s = _case()
    s.missed_isolated = 1          # simulate a drifted predicate
    with pytest.raises(AssertionError):
        count_doc(dump, gold, s, [], MatchParams())


def test_dimension_lines_keeps_only_callout_shaped_lines():
    """September's filter, unchanged, for every source: the detector must be
    the only variable between tesseract and Paddle."""
    lines = [((0, 0, 80, 20), "Ø12 +0.1"),          # kept
             ((0, 0, 20, 80), "45°"),               # vertical, short side 20: kept
             ((0, 0, 80, 20), "SCHNITT A-A"),       # no digit
             ((0, 0, 400, 20), "1" * 3 + " x" * 12),  # > 24 chars
             ((0, 0, 80, 20), "1234567"),           # drawing / part number
             ((0, 0, 80, 8), "12"),                 # short side < 12
             ((0, 0, 400, 200), "12")]              # short side > 120
    assert dimension_lines(lines) == [lines[0][0], lines[1][0]]


def test_unrotate_box_maps_a_box_from_the_rotated_pass_back():
    page = Image.new("L", (300, 200), 255)
    ImageDraw.Draw(page).rectangle((40, 120, 59, 179), fill=0)
    rotated = page.rotate(90, expand=True)
    found = Image.eval(rotated, lambda v: 255 - v).getbbox()
    assert unrotate_box(found, page.width) == (40, 120, 60, 180)


def test_not_covered_drops_proposals_touching_an_existing_box():
    existing = [(100, 100, 200, 140)]
    cands = [(205, 100, 250, 140),   # 5 px away: inside the 8 px margin
             (220, 100, 260, 140)]   # 20 px away
    assert not_covered(cands, existing) == [(220, 100, 260, 140)]


class InkBoxes:
    """Stand-in for PaddleBackend.detect_lines: one line per ink blob in the
    image it is shown, in THAT image's frame, so tiling offsets are observable."""

    def __init__(self):
        self.sizes = []

    def detect_lines(self, image):
        self.sizes.append(image.size)
        box = Image.eval(image.convert("L"), lambda v: 255 - v).getbbox()
        return [] if box is None else [(box, "12", 0.9)]


def test_paddle_lines_tiles_the_page_and_maps_boxes_back():
    """Paddle downsizes a whole drawing before detecting; tiles keep callout
    text at full resolution. A blob in the overlap is found twice, kept once."""
    page = Image.new("RGB", (3000, 1000), "white")
    ImageDraw.Draw(page).rectangle((1500, 400, 1539, 419), fill="black")
    b = InkBoxes()
    lines = paddle_lines(page, b, tile=1600, overlap=200)
    assert lines == [((1500, 400, 1540, 420), "12")]
    assert max(w for w, _ in b.sizes) <= 1600 and len(b.sizes) >= 2


def test_propose_reads_both_orientations_and_keeps_one_box_per_line():
    page = Image.new("RGB", (600, 400), "white")
    ImageDraw.Draw(page).rectangle((100, 100, 179, 119), fill="black")
    seen = []

    def line_fn(image):
        seen.append(image.size)
        box = Image.eval(image.convert("L"), lambda v: 255 - v).getbbox()
        return [] if box is None else [(box, "12")]

    assert propose(page, line_fn, existing=[]) == [(100, 100, 180, 120)]
    assert seen == [(600, 400), (400, 600)]
    # ...and nothing once the pipeline already has a box there.
    assert propose(page, line_fn, existing=[(95, 95, 185, 125)]) == []


def test_tesseract_lines_groups_words_into_lines(monkeypatch):
    data = {"text": ["Ø12", "+0.1", "", "low"],
            "conf": ["91", "88", "-1", "20"],
            "block_num": [1, 1, 1, 2], "par_num": [1, 1, 1, 1],
            "line_num": [1, 1, 1, 1],
            "left": [10, 60, 0, 300], "top": [5, 6, 0, 300],
            "width": [40, 30, 0, 20], "height": [20, 20, 0, 20]}
    import pytesseract
    monkeypatch.setattr(pytesseract, "image_to_data", lambda *a, **k: data)
    assert tesseract_lines(Image.new("RGB", (10, 10))) == [
        ((10, 5, 90, 26), "Ø12 +0.1")]


@dataclass
class _FakeRender:
    png_path: Path
    scale: float
    page_rect: tuple
    width: int
    height: int


def _fake_render(png, scale, rect=RECT):
    def render_page(pdf_path, dpi=200, out_dir=None, **kw):
        return _FakeRender(png_path=png, scale=scale, page_rect=rect,
                           width=10, height=10)
    return render_page


def test_proposal_check_wires_render_propose_and_count(tmp_path, monkeypatch):
    """No real PDF: the render and the proposer are injected. Tests that every
    scored document is counted and totalled, existing boxes (balloons AND tray
    rows) reach the proposer, and the far-per-doc noise figure is a mean."""
    tray = Characteristic(pos=9, nominal="9", raw_text="9",
                          target_region=_box(400, 400))
    dump, gold, s = _case(suggestions=[tray])
    png = tmp_path / "page.png"
    Image.new("RGB", (10, 10), "white").save(png)
    monkeypatch.setattr("app.eval.proposal_check.render_page",
                        _fake_render(png, dump.scale))
    got = {}

    def proposer(image, existing):
        got["existing"] = list(existing)
        return [_box(705, 500), _box(300, 800)]

    out = proposal_check({"D": dump}, {"D": gold}, [s], {"D": tmp_path / "d"},
                         MatchParams(), proposer, source="fake")
    assert got["existing"] == [_box(100, 100), _box(400, 400)]
    assert out["source"] == "fake"
    assert (out["docs"], out["scale_mismatch"], out["page_mismatch"]) == (1, 0, 0)
    assert (out["isolated"], out["isolated_covered"]) == (2, 1)
    assert out["far_from_gold"] == 1 and out["far_per_doc"] == 1.0
    assert out["isolated_covered_frac"] == 0.5


def test_proposal_check_skips_mismatched_renders_without_proposing(
        tmp_path, monkeypatch):
    dump, gold, s = _case()
    png = tmp_path / "page.png"
    Image.new("RGB", (10, 10), "white").save(png)

    def proposer(image, existing):
        raise AssertionError("must not propose on a mismatched render")

    monkeypatch.setattr("app.eval.proposal_check.render_page",
                        _fake_render(png, dump.scale + 1.0))
    out = proposal_check({"D": dump}, {"D": gold}, [s], {"D": tmp_path / "d"},
                         MatchParams(), proposer, source="fake")
    assert (out["docs"], out["scale_mismatch"]) == (0, 1)

    monkeypatch.setattr("app.eval.proposal_check.render_page",
                        _fake_render(png, dump.scale, rect=(0, 0, 842, 1191)))
    out = proposal_check({"D": dump}, {"D": gold}, [s], {"D": tmp_path / "d"},
                         MatchParams(), proposer, source="fake")
    assert (out["docs"], out["page_mismatch"]) == (0, 1)


def test_a_document_without_a_drawing_is_counted_not_skipped_silently():
    dump, gold, s = _case()
    out = proposal_check({"D": dump}, {"D": gold}, [s], {}, MatchParams(),
                         lambda i, e: [], source="fake")
    assert (out["docs"], out["no_drawing"]) == (0, 1)
