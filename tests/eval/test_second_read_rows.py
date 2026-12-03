"""read_rows: every scored row's crop rebuilt the way extract.py read it, with
the DUMP's crop knobs (a pad-6 dump must not be re-read at today's 24)."""
from app.eval.models import PredictionDump, RunConfig
from PIL import Image, ImageDraw

from app.eval.second_read import (SecondRead, crop_env, cv_read_box, read_rows,
                                  second_read_report)
from app.pipeline import boxes
from app.models import Characteristic, ExtractionResult
from app.pipeline.ocr.base import OcrResult

SCALE = 150 / 72.0
PAGE = (0.0, 0.0, 841.9200439453125, 595.3200073242188)   # the sample page, in points


class Recorder:
    def __init__(self, text="21", fail=False):
        self.sizes, self.text, self.fail = [], text, fail

    def read_region(self, image):
        self.sizes.append(image.size)
        if self.fail:
            raise RuntimeError("boom")
        return OcrResult(text=self.text, confidence=0.9)


def _dump(rows, extra=None, scale=SCALE):
    return PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=150,
                                                       extra=extra or {}),
                          scale=scale, page_rect=PAGE,
                          result=ExtractionResult(characteristics=rows, render_scale=scale))


def test_crop_env_uses_the_frozen_baseline_when_the_dump_recorded_nothing():
    assert crop_env({}) == {"SINDRI_CROP_PAD": 6, "SINDRI_CROP_MIN_H": 40,
                            "SINDRI_CROP_MAX_UPSCALE": 3.0}
    env = crop_env({"crop_pad": 24, "crop_min_h": 40, "crop_max_upscale": 3.0,
                    "crop_pad_tall": 48, "crop_tall_h": 120})
    assert env["SINDRI_CROP_PAD"] == 24 and env["SINDRI_CROP_PAD_TALL"] == 48


def test_reads_each_scored_row_with_the_dumps_pad(sample_pdf):
    box = (200.0, 200.0, 300.0, 240.0)       # 100 x 40 px, horizontal
    rows = [Characteristic(pos=1, target_region=box, kind="dimension"),
            Characteristic(pos=2, target_region=None, kind="dimension")]
    rec = Recorder()
    reads, status = read_rows(_dump(rows, extra={}), sample_pdf, rec)
    assert status == "ok" and set(reads) == {1}
    assert reads[1].text == "21" and not reads[1].error
    assert rec.sizes == [(100 + 2 * 6, 40 + 2 * 6)]     # baseline pad 6, not 24


def test_a_vertical_box_is_read_at_both_rotations(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 240.0, 320.0), kind="dimension")]
    rec = Recorder()
    read_rows(_dump(rows, extra={"crop_pad": 24, "crop_min_h": 40, "crop_max_upscale": 3.0}),
              sample_pdf, rec)
    # the box is 40 wide x 120 tall, padded 24 each side: 88 x 168, then read
    # rotated by -90 and +90, which swaps the sides
    assert rec.sizes == [(168, 88), (168, 88)]


def test_a_raising_reader_is_counted_not_hidden(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    reads, _ = read_rows(_dump(rows), sample_pdf, Recorder(fail=True))
    assert reads[1].error and reads[1].text == ""


def test_a_scale_mismatch_skips_the_document(sample_pdf):
    """The stored boxes are pixels at the dump's scale; a page that no longer
    renders at that scale would compare boxes in the wrong frame."""
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    d = _dump(rows)
    d.result.render_scale = None
    d.scale = 1e9          # an impossible scale: render_page clamps it to its pixel budget
    reads, status = read_rows(d, sample_pdf, Recorder())
    assert status == "scale_mismatch" and reads == {}


def test_normalizer_is_applied(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    reads, _ = read_rows(_dump(rows), sample_pdf, Recorder(text="∅5"),
                         normalize=lambda t: t.replace("∅", "Ø"))
    assert reads[1].text == "Ø5"


def test_the_tall_pad_applies_at_and_above_the_threshold(sample_pdf):
    extra = {"crop_pad": 6, "crop_min_h": 40, "crop_max_upscale": 3.0,
             "crop_pad_tall": 20, "crop_tall_h": 60}
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 400.0, 260.0), kind="dimension"),
            Characteristic(pos=2, target_region=(200.0, 300.0, 400.0, 359.0), kind="dimension")]
    rec = Recorder()
    read_rows(_dump(rows, extra=extra), sample_pdf, rec)
    # 60 px high is the first height that gets the tall pad; 59 keeps the base pad
    assert rec.sizes == [(200 + 40, 60 + 40), (200 + 12, 59 + 12)]


def test_the_cv_inset_is_pinned_against_detect_boxes_itself():
    """If boxes.detect_boxes ever changes its 4 px inset, the crop this check
    rebuilds for boxed callouts silently stops being the one extract read."""
    im = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(im).rectangle((100, 100, 180, 130), outline="black", width=2)
    dets = boxes.detect_boxes(im)
    assert dets
    for d in dets:
        assert cv_read_box(d.outer_box) == d.inner_box
    assert cv_read_box((0, 0, 6, 20)) == (0, 0, 6, 20)      # degenerate inset: the box


def test_a_gdt_row_is_read_upright_on_the_inner_box_without_pad(sample_pdf):
    # tall enough to be "vertical": a VLM row would be read twice, rotated
    box = (200.0, 200.0, 240.0, 320.0)
    rows = [Characteristic(pos=1, target_region=box, kind="gdt", subtype="gdt")]
    rec = Recorder()
    read_rows(_dump(rows, extra={"crop_pad": 24, "crop_min_h": 40, "crop_max_upscale": 3.0}),
              sample_pdf, rec)
    assert rec.sizes == [(32, 112)]          # inset 4 px a side, pad 0, one upright read


def test_a_theoretical_row_is_read_on_the_inner_box_with_the_rotation_search(sample_pdf):
    box = (200.0, 200.0, 240.0, 320.0)
    rows = [Characteristic(pos=1, target_region=box, kind="note", subtype="note_ref")]
    rec = Recorder()
    read_rows(_dump(rows), sample_pdf, rec)
    assert rec.sizes == [(112, 32), (112, 32)]       # inner 32 x 112, no pad, rotated


def test_a_degenerate_box_is_marked_not_read(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(300.0, 300.0, 300.0, 340.0), kind="dimension")]
    rec = Recorder()
    reads, status = read_rows(_dump(rows), sample_pdf, rec)
    assert status == "ok" and reads[1].degenerate and rec.sizes == []


def test_a_page_that_is_not_the_dumps_page_skips_the_document(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    d = _dump(rows)
    d.page_rect = (0.0, 0.0, 612.0, 792.0)
    reads, status = read_rows(d, sample_pdf, Recorder())
    assert status == "page_mismatch" and reads == {}


def test_rotations_are_chosen_on_the_normalised_text(sample_pdf):
    """Both orientations return text; only the normalised one parses. The pick
    must see what the report will parse."""
    texts = iter(["\u22055", "xx"])

    class Two:
        def read_region(self, image):
            return OcrResult(text=next(texts), confidence=0.5)
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 240.0, 320.0), kind="dimension")]
    reads, _ = read_rows(_dump(rows), sample_pdf, Two(),
                         normalize=lambda t: t.replace("\u2205", "\u00d8"))
    assert reads[1].text == "\u00d85"


def test_duplicate_positions_are_counted_and_the_last_row_is_read(sample_pdf):
    """The scorer's pred_by_pos keeps the LAST row of a shared pos, so that is
    the row whose crop is read (the two boxes differ in width to tell them apart)."""
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension"),
            Characteristic(pos=1, target_region=(200.0, 200.0, 350.0, 240.0), kind="dimension")]
    rec = Recorder()
    reads, status = read_rows(_dump(rows), sample_pdf, rec)
    assert status == "ok" and reads[1].duplicates == 1
    assert rec.sizes == [(150 + 2 * 6, 40 + 2 * 6)]


# --- arm A2 variants (docs/plans/2026-12-03-paddle-second-read-registration.md) ---

class Lines(Recorder):
    """A reader that also detects lines: `detect_lines` returns the given
    (box, text, score) in the WINDOW's frame and records the window size."""
    def __init__(self, lines=(), text="21", fail_detect=False):
        super().__init__(text=text)
        self.lines, self.windows, self.fail_detect = list(lines), [], fail_detect

    def detect_lines(self, image):
        self.windows.append(image.size)
        if self.fail_detect:
            raise RuntimeError("boom")
        return list(self.lines)


BOX = (200.0, 200.0, 300.0, 240.0)   # 100 x 40 px; dump pad 6 -> window (194,194,306,246)
# In window coords the unpadded box is (6, 6, 106, 46).
TOP = ((10, 8, 60, 24), "12", 0.9)        # centre (35, 16): inside
BOTTOM = ((10, 28, 90, 44), "+0.1", 0.9)  # centre (50, 36): inside
OUTSIDE = ((70, 46, 110, 52), "X", 0.9)   # centre (90, 49): below the box


def test_the_default_variant_is_pipeline():
    import inspect
    assert inspect.signature(read_rows).parameters["variant"].default == "pipeline"


def test_an_unknown_variant_is_refused(sample_pdf):
    import pytest
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension")]
    with pytest.raises(ValueError, match="unknown second-read variant"):
        read_rows(_dump(rows), sample_pdf, Recorder(), variant="loose")


def test_tight_reads_the_box_plus_3px_without_upscaling(sample_pdf):
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension"),
            # 20 px tall: the pipeline variant would upscale this toward min_h 40
            Characteristic(pos=2, target_region=(400.0, 400.0, 500.0, 420.0), kind="dimension")]
    rec = Recorder()
    reads, status = read_rows(_dump(rows), sample_pdf, rec, variant="tight")
    assert status == "ok" and reads[1].text == "21" and not reads[1].error
    assert rec.sizes == [(106, 46), (106, 26)]


def test_every_variant_leaves_cv_rows_on_their_inner_box(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 240.0, 320.0),
                           kind="gdt", subtype="gdt")]
    for variant in ("tight", "twopass", "lineselect"):
        rec = Lines([TOP])
        reads, _ = read_rows(_dump(rows, extra={"crop_pad": 24, "crop_min_h": 40,
                                                "crop_max_upscale": 3.0}),
                             sample_pdf, rec, variant=variant)
        assert rec.sizes == [(32, 112)] and rec.windows == []
        assert not reads[1].vertical          # only VLM rows carry the split


PAGE_W, PAGE_H = 1754, 1241   # the sample page rendered at 150 dpi


def test_twopass_maps_lines_from_a_window_clamped_at_the_top_left(sample_pdf):
    """The window's origin is the CLAMPED one: at the page edge it is (0, 0),
    not box - pad, and every line coordinate is relative to it."""
    rows = [Characteristic(pos=1, target_region=(2.0, 2.0, 102.0, 42.0), kind="dimension")]
    rec = Lines([((10, 8, 60, 24), "12", 0.9)])
    read_rows(_dump(rows), sample_pdf, rec, variant="twopass")
    assert rec.windows == [(108, 48)]
    assert rec.sizes == [(56, 22)]        # page (10,8,60,24) +3 -> (7,5,63,27)
    # A line touching the window's corner: its +3 px margin clamps at the page
    # edge only if the origin is right (box - pad would give 49 x 19).
    rec = Lines([((0, 0, 50, 20), "12", 0.9)])
    read_rows(_dump(rows), sample_pdf, rec, variant="twopass")
    assert rec.sizes == [(53, 23)]        # page (0,0,50,20) +3 -> (0,0,53,23)


def test_twopass_clamps_the_window_and_the_read_at_the_bottom_right(sample_pdf):
    box = (PAGE_W - 104.0, PAGE_H - 104.0, PAGE_W - 4.0, PAGE_H - 4.0)
    rows = [Characteristic(pos=1, target_region=box, kind="dimension")]
    # window (1644,1131) .. page edge: 110 x 110, the box is (6,6,106,106) in it
    rec = Lines([((50, 90, 110, 110), "12", 0.9)])
    read_rows(_dump(rows), sample_pdf, rec, variant="twopass")
    assert rec.windows == [(110, 110)]
    # page (1694,1221,1754,1241) +3 -> clamped (1691,1218,1754,1241)
    assert rec.sizes == [(63, 23)]


def test_twopass_reads_empty_when_the_kept_lines_clamp_to_nothing(sample_pdf):
    box = (PAGE_W - 104.0, PAGE_H - 104.0, PAGE_W - 4.0, PAGE_H - 4.0)
    rows = [Characteristic(pos=1, target_region=box, kind="dimension")]
    rec = Lines([((120, 120, 130, 130), "12", 0.9)])     # wholly past the page
    reads, _ = read_rows(_dump(rows), sample_pdf, rec, variant="twopass")
    assert reads[1].text == "" and not reads[1].error and rec.sizes == []


def test_vlm_rows_record_whether_their_box_is_vertical(sample_pdf):
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension"),
            Characteristic(pos=2, target_region=(400.0, 400.0, 440.0, 520.0), kind="dimension")]
    for variant in ("pipeline", "tight", "twopass", "lineselect"):
        reads, _ = read_rows(_dump(rows), sample_pdf, Lines([TOP]), variant=variant)
        assert not reads[1].vertical and reads[2].vertical


def test_twopass_reads_the_union_of_the_lines_inside_the_box(sample_pdf):
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension")]
    rec = Lines([TOP, OUTSIDE, BOTTOM])
    reads, _ = read_rows(_dump(rows), sample_pdf, rec, variant="twopass")
    assert rec.windows == [(112, 52)]          # box + dump pad 6, not upscaled
    # union (10,8,90,44) -> page (204,202,284,238), +3 px -> (201,199,287,241)
    assert rec.sizes == [(86, 42)]
    assert reads[1].text == "21" and not reads[1].error


def test_twopass_keeps_the_nearest_line_when_none_is_inside(sample_pdf):
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension")]
    far = ((0, 0, 4, 4), "Y", 0.9)            # centre (2, 2): further from (56, 26)
    rec = Lines([far, OUTSIDE])
    read_rows(_dump(rows), sample_pdf, rec, variant="twopass")
    # OUTSIDE (70,46,110,52) -> page (264,240,304,246), +3 px -> (261,237,307,249)
    assert rec.sizes == [(46, 12)]


def test_twopass_with_no_lines_is_an_empty_read_not_an_error(sample_pdf):
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension")]
    rec = Lines([])
    reads, _ = read_rows(_dump(rows), sample_pdf, rec, variant="twopass")
    assert reads[1].text == "" and not reads[1].error and rec.sizes == []


def test_lineselect_joins_the_kept_lines_in_reading_order_without_a_read(sample_pdf):
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension")]
    top = ((10, 8, 60, 24), "∅12", 0.9)
    rec = Lines([BOTTOM, OUTSIDE, top])
    reads, _ = read_rows(_dump(rows), sample_pdf, rec, variant="lineselect",
                         normalize=lambda t: t.replace("∅", "Ø"))
    assert reads[1].text == "Ø12 +0.1" and not reads[1].error
    assert rec.sizes == [] and rec.windows == [(112, 52)]


def test_a_raising_detect_lines_is_an_error_for_that_row_only(sample_pdf):
    rows = [Characteristic(pos=1, target_region=BOX, kind="dimension"),
            Characteristic(pos=2, target_region=(400.0, 400.0, 500.0, 440.0),
                           kind="gdt", subtype="gdt")]
    for variant in ("twopass", "lineselect"):
        reads, status = read_rows(_dump(rows), sample_pdf, Lines(fail_detect=True),
                                  variant=variant)
        assert status == "ok"
        assert reads[1].error and reads[1].text == ""
        assert not reads[2].error and reads[2].text == "21"


def test_variants_keep_the_degenerate_and_duplicate_semantics(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(300.0, 300.0, 300.0, 340.0), kind="dimension"),
            Characteristic(pos=2, target_region=BOX, kind="dimension"),
            Characteristic(pos=2, target_region=BOX, kind="dimension")]
    for variant in ("tight", "twopass", "lineselect"):
        rec = Lines([TOP])
        reads, _ = read_rows(_dump(rows), sample_pdf, rec, variant=variant)
        assert reads[1].degenerate and reads[2].duplicates == 1
        assert len(rec.windows) == (0 if variant == "tight" else 1)
