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
