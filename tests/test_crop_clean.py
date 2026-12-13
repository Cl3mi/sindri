"""The read crop without drawing lines (`SINDRI_CROP_CLEAN=lines`).

Registration: docs/plans/2026-12-13-crop-line-removal-registration.md. What
crowds the reader inside a crop is other BLACK ink -- dimension and extension
lines, hatching, the part's edges -- not colour, so the treatment removes long
straight strokes (and coloured pixels, the operator's original question) while
the short strokes text is made of survive. These tests pin both halves: a
cleaner that also ate digits would lose the arm for a reason unrelated to its
mechanism.
"""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.pipeline.crop_clean import line_length, remove_lines


def _dark(img, box=None):
    a = np.asarray(img.convert("L"))
    if box is not None:
        x0, y0, x1, y1 = box
        a = a[y0:y1, x0:x1]
    return int((a < 128).sum())


def _digits(size=(300, 100), text="12.5", at=(110, 30)):
    img = Image.new("RGB", size, "white")
    font = ImageFont.load_default(size=28)
    d = ImageDraw.Draw(img)
    d.text(at, text, fill="black", font=font)
    return img, d.textbbox(at, text, font=font)


# --- L -----------------------------------------------------------------------

def test_the_line_length_is_two_and_a_half_box_heights_with_a_60_px_floor():
    """A stroke is a "line" only well beyond what one callout could hold: a
    stacked tolerance or a GD&T frame is at most a few box heights wide, and
    the floor keeps a short box's own underline-length bars safe."""
    assert line_length(10) == 60
    assert line_length(24) == 60
    assert line_length(40) == 100
    assert line_length(41) == 103       # rounded UP: never shorter than 2.5 h


# --- what goes ---------------------------------------------------------------

def test_a_long_horizontal_line_through_the_digits_goes_and_the_digits_stay():
    """The registered mechanism: an extension line crossing the callout is
    removed, and every digit pixel off that line survives."""
    img, (bx0, by0, bx1, by1) = _digits()
    clean_digits = np.asarray(img.convert("L")) < 128
    d = ImageDraw.Draw(img)
    ly = (by0 + by1) // 2
    d.line([(0, ly), (299, ly)], fill="black", width=2)

    out = remove_lines(img, box_h_px=by1 - by0)

    a = np.asarray(out.convert("L")) < 128
    # Off the line's rows, every digit pixel is still dark.
    keep = clean_digits.copy()
    keep[ly - 1:ly + 2, :] = False
    assert keep.sum() > 50
    assert (a & keep).sum() == keep.sum()
    # The line is gone outside the digits' box.
    assert _dark(out, (0, ly - 1, bx0 - 2, ly + 2)) == 0
    assert _dark(out, (bx1 + 2, ly - 1, 300, ly + 2)) == 0


def test_a_long_vertical_line_goes():
    img, (bx0, by0, bx1, by1) = _digits(size=(300, 120))
    d = ImageDraw.Draw(img)
    d.line([(40, 0), (40, 119)], fill="black", width=2)
    out = remove_lines(img, box_h_px=by1 - by0)
    assert _dark(out, (36, 0, 46, 120)) == 0
    assert _dark(out, (bx0, by0, bx1, by1)) == _dark(img, (bx0, by0, bx1, by1))


def test_a_red_stroke_goes_even_when_short():
    """Coloured pixels go whatever their length: a coloured centre line or a
    stamp is never the client's black dimension text."""
    img, _ = _digits()
    ImageDraw.Draw(img).line([(10, 90), (30, 90)], fill=(220, 30, 30), width=3)
    out = remove_lines(img, box_h_px=30)
    a = np.asarray(out)[85:95, 5:35]
    assert (a == 255).all()


# --- what stays --------------------------------------------------------------

def test_a_bar_shorter_than_L_survives():
    """A tolerance bar, a fraction line or an underline is shorter than L and
    is part of what the reader must see."""
    img, _ = _digits()
    ImageDraw.Draw(img).line([(110, 80), (150, 80)], fill="black", width=2)  # 41 px
    out = remove_lines(img, box_h_px=24)                                    # L = 60
    assert _dark(out, (105, 76, 155, 84)) == _dark(img, (105, 76, 155, 84)) > 0


def test_the_cut_is_at_L_on_both_sides_of_it():
    """59 px stays and 61 px goes at L = 60, one-pixel lines, in both
    directions -- the boundary the registration names, and the place an
    off-by-one opening would leave a stub of every line behind."""
    for n, gone in ((59, False), (61, True)):
        img = Image.new("RGB", (100, 100), "white")
        a = np.asarray(img).copy()
        a[50, 10:10 + n] = 0
        a[10:10 + n, 80] = 0
        img = Image.fromarray(a)
        out = remove_lines(img, box_h_px=10)
        assert (_dark(out) == 0) is gone, (n, _dark(out))
        if not gone:
            assert _dark(out) == 2 * n


def test_a_white_crop_is_unchanged():
    img = Image.new("RGB", (120, 80), "white")
    out = remove_lines(img, box_h_px=30)
    assert out.tobytes() == img.tobytes() and out.size == img.size


def test_a_crop_without_lines_comes_back_byte_identical():
    """Nothing to remove must mean nothing changed -- no re-encoding drift
    that would move reads on crops the treatment never touched."""
    img, _ = _digits()
    assert remove_lines(img, box_h_px=30).tobytes() == img.tobytes()


def test_the_input_is_never_mutated():
    img, _ = _digits()
    ImageDraw.Draw(img).line([(0, 50), (299, 50)], fill="black", width=2)
    ImageDraw.Draw(img).line([(5, 5), (20, 5)], fill=(0, 0, 255), width=2)
    before = img.tobytes()
    out = remove_lines(img, box_h_px=30)
    assert img.tobytes() == before
    assert out is not img and out.tobytes() != before
    assert out.mode == img.mode and out.size == img.size


@pytest.mark.parametrize("size", [(1, 1), (3, 200), (200, 3)])
def test_degenerate_crops_do_not_raise(size):
    img = Image.new("RGB", size, "black")
    assert remove_lines(img, box_h_px=10).size == size


# =============================================================================
# The knob: SINDRI_CROP_CLEAN, recorded against the frozen baseline
# =============================================================================

from app.pipeline import extract as ex  # noqa: E402


def _page_with_lines():
    """A 'page' with a callout-sized box at (60, 60, 160, 80) crossed by a
    long black line and a red one -- what the read crop should lose."""
    img = Image.new("RGB", (300, 200), "white")
    d = ImageDraw.Draw(img)
    d.text((70, 62), "12.5", fill="black", font=ImageFont.load_default(size=14))
    d.line([(0, 70), (299, 70)], fill="black", width=1)
    d.line([(100, 0), (100, 199)], fill=(220, 30, 30), width=2)
    return img


def _red(img):
    a = np.asarray(img.convert("RGB")).astype(int)
    return int(((a.max(axis=2) - a.min(axis=2)) > 40).sum())


@pytest.fixture
def no_clean_env(monkeypatch):
    monkeypatch.delenv("SINDRI_CROP_CLEAN", raising=False)
    return monkeypatch


def test_the_knob_is_off_when_absent_or_empty():
    """Off is the default: every dump ever taken read an uncleaned crop."""
    assert ex.resolve_crop_clean({}) is None
    assert ex.resolve_crop_clean({"SINDRI_CROP_CLEAN": ""}) is None
    assert ex.resolve_crop_clean({"SINDRI_CROP_CLEAN": "lines"}) == "lines"


@pytest.mark.parametrize("bad", ["Lines", "1", "on", "colour", "lines,colour"])
def test_any_other_value_is_refused(bad):
    """Like SINDRI_DETECT_MAX_TOKENS: falling back to off would serve the
    control under the arm's run name and read as "cleaning did nothing"."""
    with pytest.raises(ValueError):
        ex.resolve_crop_clean({"SINDRI_CROP_CLEAN": bad})
    with pytest.raises(ValueError):
        ex.active_crop_knobs({"SINDRI_CROP_CLEAN": bad})


def test_it_is_recorded_only_when_on():
    """Absent at the default, so r6's RunConfig and every older one is
    unchanged; present when on, so `_reusable_dump` can never reuse an
    uncleaned dump for a cleaned run or the other way round."""
    off = ex.active_crop_knobs({})
    assert "crop_clean" not in off
    on = ex.active_crop_knobs({"SINDRI_CROP_CLEAN": "lines"})
    assert on == {**off, "crop_clean": "lines"}
    # Against the FROZEN baseline, not today's defaults: even a run pinned
    # back to 6/40/3.0 that cleans must say so.
    assert ex.active_crop_knobs({"SINDRI_CROP_PAD": "6",
                                 "SINDRI_CROP_CLEAN": "lines"}) == {"crop_clean": "lines"}


def test_the_knob_reaches_the_dump_config(monkeypatch):
    from app.eval.runner import _predict_extra
    monkeypatch.setenv("SINDRI_CROP_CLEAN", "lines")
    assert _predict_extra(detect_only=False)["crop_clean"] == "lines"
    monkeypatch.delenv("SINDRI_CROP_CLEAN")
    assert "crop_clean" not in _predict_extra(detect_only=False)


def test_off_by_default_the_read_crop_is_byte_identical(no_clean_env):
    page = _page_with_lines()
    crop = ex._prep_crop(page, (60, 60, 160, 100), 300, 200, pad=24)
    assert crop.tobytes() == page.crop((36, 36, 184, 124)).tobytes()


def test_on_the_read_crop_loses_the_lines(no_clean_env):
    no_clean_env.setenv("SINDRI_CROP_CLEAN", "lines")
    page = _page_with_lines()
    before = page.tobytes()
    crop = ex._prep_crop(page, (60, 60, 160, 100), 300, 200, pad=24)
    raw = page.crop((36, 36, 184, 124))
    assert crop.tobytes() == remove_lines(raw, box_h_px=40).tobytes()
    assert _red(crop) == 0 and _red(raw) > 0
    assert page.tobytes() == before          # the page itself is untouched


def test_cleaning_runs_before_the_upscale(no_clean_env):
    """L is in RENDER px of the box. A 50 px bar beside a 20 px box survives
    (L = 60); cleaning after a 2x upscale would see it as 100 px and remove
    a bar the registration keeps."""
    no_clean_env.setenv("SINDRI_CROP_CLEAN", "lines")
    page = Image.new("RGB", (200, 100), "white")
    a = np.asarray(page).copy()
    a[50, 40:90] = 0
    page = Image.fromarray(a)
    crop = ex._prep_crop(page, (30, 40, 130, 60), 200, 100, pad=0)   # 20 px
    assert crop.height == 40                                         # upscaled
    assert _dark(crop) > 0


def test_an_explicit_clean_argument_overrides_the_environment(no_clean_env):
    """second_read re-cuts crops as a STORED dump was read; it must use that
    dump's setting, not the shell's."""
    no_clean_env.setenv("SINDRI_CROP_CLEAN", "lines")
    page = _page_with_lines()
    raw = page.crop((36, 36, 184, 124))
    assert ex._prep_crop(page, (60, 60, 160, 100), 300, 200, pad=24,
                         clean=None).tobytes() == raw.tobytes()
    no_clean_env.delenv("SINDRI_CROP_CLEAN")
    assert _red(ex._prep_crop(page, (60, 60, 160, 100), 300, 200, pad=24,
                              clean="lines")) == 0


def test_second_read_carries_the_dumps_setting():
    from app.eval.second_read import crop_env
    assert crop_env({"crop_clean": "lines"})["SINDRI_CROP_CLEAN"] == "lines"
    assert "SINDRI_CROP_CLEAN" not in crop_env({})


def test_extract_cleans_the_read_crops_and_never_the_detection_input(tmp_path, monkeypatch):
    """The scoping gate the registration names (n_pred identical) holds only
    if detection sees exactly the page it saw before. The detector gets the
    red line; the reader does not."""
    import fitz
    from app.pipeline.detect import Detection
    from tests.conftest import StubVLMBackend

    class Recording(StubVLMBackend):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.detect_images, self.read_images = [], []

        def detect_regions(self, image):
            self.detect_images.append(image.copy())
            return super().detect_regions(image)

        def read_region(self, image):
            self.read_images.append(image.copy())
            return super().read_region(image)

    path = tmp_path / ("sheet" + ".p" + "df")
    doc = fitz.open()
    page = doc.new_page(width=842, height=595)
    page.insert_text((110, 130), "12,5", fontsize=14)
    page.draw_line((0, 125), (842, 125), color=(1, 0, 0), width=1.5)
    doc.save(path)
    doc.close()

    def run(env_value):
        if env_value is None:
            monkeypatch.delenv("SINDRI_CROP_CLEAN", raising=False)
        else:
            monkeypatch.setenv("SINDRI_CROP_CLEAN", env_value)
        backend = Recording(detections=[
            Detection(box=(100, 110, 200, 140), kind="dimension", conf=0.9)])
        ex.extract(path, tmp_path / f"work-{env_value}", dpi=72, backend=backend)
        return backend

    off, on = run(None), run("lines")
    assert off.read_images and on.read_images
    assert all(_red(im) > 0 for im in off.read_images)
    assert all(_red(im) == 0 for im in on.read_images)
    assert [im.tobytes() for im in on.detect_images] == \
        [im.tobytes() for im in off.detect_images]
    assert sum(_red(im) for im in on.detect_images) > 0


def test_extract_refuses_a_bad_value_before_any_read(tmp_path, monkeypatch):
    import fitz
    from app.pipeline.detect import Detection
    from tests.conftest import StubVLMBackend

    class NoRead(StubVLMBackend):
        def read_region(self, image):
            raise AssertionError("a read ran under a refused knob")

    path = tmp_path / ("sheet" + ".p" + "df")
    doc = fitz.open()
    doc.new_page(width=842, height=595)
    doc.save(path)
    doc.close()
    monkeypatch.setenv("SINDRI_CROP_CLEAN", "yes")
    with pytest.raises(ValueError):
        ex.extract(path, tmp_path / "work", dpi=72, backend=NoRead(detections=[
            Detection(box=(100, 110, 200, 140), kind="dimension", conf=0.9)]))


def test_training_crops_follow_the_same_knob(tmp_path, monkeypatch):
    """app/train/dataset.py cuts its crops with the pipeline's _prep_crop so a
    training crop is the crop inference reads. A cleaned arm whose training
    crops kept the lines would teach an adapter an input it never receives."""
    from app.eval.models import GoldCharacteristic, GoldDoc
    from app.train.dataset import build_pairs

    class _Box:
        target_region, kind, subtype = (90, 90, 200, 120), "dimension", ""

    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=(0.0, 0.0, 842.0, 595.0),
                   characteristics=[GoldCharacteristic(
                       balloon=1, position_pt=(100, 100), char_type="Distance",
                       nominal="20", upper_tol="0,1", lower_tol="-0,1")])
    page = Image.new("RGB", (842, 595), "white")
    d = ImageDraw.Draw(page)
    d.text((100, 95), "20", fill="black", font=ImageFont.load_default(size=16))
    d.line([(0, 105), (841, 105)], fill=(220, 30, 30), width=2)

    def written(env_value, out):
        if env_value is None:
            monkeypatch.delenv("SINDRI_CROP_CLEAN", raising=False)
        else:
            monkeypatch.setenv("SINDRI_CROP_CLEAN", env_value)
        build_pairs(gold, page, [(1, _Box())], out)
        return Image.open(next(out.glob("*.png"))).convert("RGB")

    assert _red(written(None, tmp_path / "off")) > 0
    assert _red(written("lines", tmp_path / "on")) == 0
