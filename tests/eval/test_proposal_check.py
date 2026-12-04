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
from app.eval.proposal_check import (RULES, DocContext, collect_lines,
                                     count_doc, dimension_lines, not_covered,
                                     paddle_lines, passes, proposal_check,
                                     rule_parses, select_filter,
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
    lines = [((0, 0, 80, 20), "Ø12 +0.1", 0.9),     # kept
             ((0, 0, 20, 80), "45°", 0.9),          # vertical, short side 20: kept
             ((0, 0, 80, 20), "SCHNITT A-A", 0.9),  # no digit
             ((0, 0, 400, 20), "1" * 3 + " x" * 12, 0.9),  # > 24 chars
             ((0, 0, 80, 20), "1234567", 0.9),      # drawing / part number
             ((0, 0, 80, 8), "12", 0.9),            # short side < 12
             ((0, 0, 400, 200), "12", 0.9)]         # short side > 120
    assert dimension_lines(lines) == [lines[0], lines[1]]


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
    assert lines == [((1500, 400, 1540, 420), "12", 0.9)]
    assert max(w for w, _ in b.sizes) <= 1600 and len(b.sizes) >= 2


def test_collect_lines_reads_both_orientations_and_keeps_one_per_line():
    page = Image.new("RGB", (600, 400), "white")
    ImageDraw.Draw(page).rectangle((100, 100, 179, 119), fill="black")
    seen = []

    def line_fn(image):
        seen.append(image.size)
        box = Image.eval(image.convert("L"), lambda v: 255 - v).getbbox()
        return [] if box is None else [(box, "12", 0.9)]

    assert collect_lines(page, line_fn) == [((100, 100, 180, 120), "12", 0.9)]
    assert seen == [(600, 400), (400, 600)]


def test_tesseract_lines_groups_words_into_lines(monkeypatch):
    data = {"text": ["Ø12", "+0.1", "", "low"],
            "conf": ["91", "88", "-1", "20"],
            "block_num": [1, 1, 1, 2], "par_num": [1, 1, 1, 1],
            "line_num": [1, 1, 1, 1],
            "left": [10, 60, 0, 300], "top": [5, 6, 0, 300],
            "width": [40, 30, 0, 20], "height": [20, 20, 0, 20]}
    import pytesseract
    monkeypatch.setattr(pytesseract, "image_to_data", lambda *a, **k: data)
    # The line's score is its words' mean confidence, on Paddle's 0-1 scale.
    assert tesseract_lines(Image.new("RGB", (10, 10))) == [
        ((10, 5, 90, 26), "Ø12 +0.1", 0.895)]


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


def _line(x, y, text, score=0.95):
    return (tuple(int(v) for v in _box(x, y)), text, score)


def test_proposal_check_wires_render_lines_and_count(tmp_path, monkeypatch):
    """No real PDF: the render and the line finder are injected. Lines on a box
    the pipeline already has -- a balloon OR a tray row -- are not proposals;
    every scored document is counted and totalled; far-per-doc is a mean."""
    tray = Characteristic(pos=9, nominal="9", raw_text="9",
                          target_region=_box(400, 400))
    dump, gold, s = _case(suggestions=[tray])
    png = tmp_path / "page.png"
    Image.new("RGB", (10, 10), "white").save(png)
    monkeypatch.setattr("app.eval.proposal_check.render_page",
                        _fake_render(png, dump.scale))
    lines = [_line(100, 100, "20"),          # on the balloon: calibration only
             _line(400, 400, "9"),           # on the tray row: not a proposal
             _line(705, 500, "Ø7 +0.1"),     # near gold 2, an isolated miss
             _line(300, 800, "Blatt 2")]     # far from all gold
    out = proposal_check({"D": dump}, {"D": gold}, [s], {"D": tmp_path / "d"},
                         MatchParams(), lambda image: lines, source="fake")
    assert out["source"] == "fake"
    assert (out["docs"], out["scale_mismatch"], out["page_mismatch"]) == (1, 0, 0)
    assert (out["proposals"], out["isolated"], out["isolated_covered"]) == (2, 2, 1)
    assert out["far_from_gold"] == 1 and out["far_per_doc"] == 1.0
    assert out["isolated_covered_frac"] == 0.5
    # Every non-empty subset of the rules is priced in the same pass.
    assert len(out["filters"]) == 2 ** len(RULES) - 1
    f = out["filters"]["parses"]
    assert (f["proposals"], f["isolated_covered"], f["far_from_gold"]) == (1, 1, 0)
    # A blank page has no views, rectangles or calibration: those rules cannot
    # judge and keep everything, so `parses` alone is the cheapest winner.
    assert out["filters"]["in_view"]["far_from_gold"] == 1
    assert out["selected"] == "parses"


def test_proposal_check_skips_mismatched_renders_without_reading(
        tmp_path, monkeypatch):
    dump, gold, s = _case()
    png = tmp_path / "page.png"
    Image.new("RGB", (10, 10), "white").save(png)

    def lines_fn(image):
        raise AssertionError("must not read a mismatched render")

    monkeypatch.setattr("app.eval.proposal_check.render_page",
                        _fake_render(png, dump.scale + 1.0))
    out = proposal_check({"D": dump}, {"D": gold}, [s], {"D": tmp_path / "d"},
                         MatchParams(), lines_fn, source="fake")
    assert (out["docs"], out["scale_mismatch"]) == (0, 1)

    monkeypatch.setattr("app.eval.proposal_check.render_page",
                        _fake_render(png, dump.scale, rect=(0, 0, 842, 1191)))
    out = proposal_check({"D": dump}, {"D": gold}, [s], {"D": tmp_path / "d"},
                         MatchParams(), lines_fn, source="fake")
    assert (out["docs"], out["page_mismatch"]) == (0, 1)


def test_a_document_without_a_drawing_is_counted_not_skipped_silently():
    dump, gold, s = _case()
    out = proposal_check({"D": dump}, {"D": gold}, [s], {}, MatchParams(),
                         lambda image: [], source="fake")
    assert (out["docs"], out["no_drawing"]) == (0, 1)
    assert out["selected"] is None


# ---- B-filter rules (docs/plans/2026-12-05-proposal-filter-registration.md) --

@pytest.mark.parametrize("text,keep", [
    ("Ø12 +0.1", True), ("R6 (2x)", True), ("M8x1.25", True), ("Ø20 H7", True),
    ("0.1 A", True), ("45°", True), ("18 MIN", True),
    # Amendment 1: parse_value finds a nominal in all of these.
    ("Blatt 2", False), ("Rev. 3", False), ("ISO 1302", False),
    ("DIN ISO 2768-mK", False), ("SCHNITT B-B 2", False)])
def test_parses_keeps_dimension_text_and_drops_words(text, keep):
    assert rule_parses(text) is keep


def _ctx(height=None, views=(), rects=()):
    return DocContext(height=height, views=list(views), rects=list(rects))


def test_confident_needs_a_finite_score_of_at_least_0_9():
    box = (0, 0, 120, 40)
    assert passes((box, "12", 0.9), _ctx())["confident"]
    assert not passes((box, "12", 0.89), _ctx())["confident"]
    # NaN would dodge a `<` comparison (CLAUDE.md §5): it must fail outright.
    assert not passes((box, "12", float("nan")), _ctx())["confident"]


def test_callout_height_is_relative_to_the_drawings_own_callouts():
    def h(px):
        return passes(((0, 0, 200, px), "12", 0.95), _ctx(height=40.0))["callout_height"]
    assert h(30) and h(53) and not h(29) and not h(54)
    # Too few calibration lines: the rule cannot judge and keeps the line.
    assert passes(((0, 0, 200, 5), "12", 0.95), _ctx())["callout_height"]


def test_in_view_keeps_lines_whose_centre_is_in_a_view():
    ctx = _ctx(views=[(0, 0, 100, 100)])
    assert passes(((40, 40, 60, 60), "12", 0.95), ctx)["in_view"]
    assert not passes(((140, 40, 160, 60), "12", 0.95), ctx)["in_view"]
    # No view found: the rule cannot judge and keeps the line.
    assert passes(((140, 40, 160, 60), "12", 0.95), _ctx())["in_view"]


def test_not_boxed_drops_the_content_of_a_plain_rectangle():
    ctx = _ctx(rects=[(38, 38, 62, 62)])
    assert not passes(((40, 40, 60, 60), "12", 0.95), ctx)["not_boxed"]
    assert passes(((140, 40, 160, 60), "12", 0.95), ctx)["not_boxed"]


def test_calibration_height_is_the_median_of_lines_on_existing_boxes():
    from app.eval.proposal_check import calibration_height
    existing = [(0, 0, 100, 50), (200, 0, 300, 50), (400, 0, 500, 50)]
    on = [((10, 10, 90, 30), "1", 1.0), ((210, 10, 290, 40), "1", 1.0),
          ((410, 10, 490, 50), "1", 1.0)]
    off = [((900, 900, 990, 990), "1", 1.0)]
    assert calibration_height(on + off, existing) == 30.0
    assert calibration_height(on[:2] + off, existing) is None


def test_select_filter_applies_the_registered_rule():
    f = {"a": {"isolated_covered": 70, "far_per_doc": 19.0},
         "b": {"isolated_covered": 70, "far_per_doc": 15.0},
         "a+b": {"isolated_covered": 70, "far_per_doc": 15.0},
         "c": {"isolated_covered": 90, "far_per_doc": 25.0},   # too noisy
         "d": {"isolated_covered": 30, "far_per_doc": 5.0}}    # under 20% of 204
    assert select_filter(f, isolated=204) == "b"
    assert select_filter({"c": f["c"]}, isolated=204) is None
