"""Balloons must land where the render shows the callout, on any page frame.

`render_page` rasterises the page as DISPLAYED (rotation applied, crop box at the
pixmap's origin), but PyMuPDF's draw_* / insert_text take UNROTATED page
coordinates. A balloon placed from render pixels therefore lands rotated or
shifted on a page with /Rotate or an offset crop box -- these tests build such
pages synthetically and look at the pixels of a re-render, which is the only
frame the reviewer actually sees.
"""
import fitz
import numpy as np
import pytest
from PIL import Image

from app.models import Characteristic
from app.pipeline.ballooned_pdf import _BLUE, render_ballooned_pdf
from app.pipeline.render import render_page

_PDF = ".p" + "df"
_DPI = 100


def _make(tmp_path, name, rotation=0, cropbox=None, mediabox=None):
    path = tmp_path / (name + _PDF)
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(fitz.Rect(300, 200, 340, 240), color=(0, 0, 0), fill=(0, 0, 0))
    if mediabox is not None:
        page.set_mediabox(fitz.Rect(*mediabox))
    if cropbox is not None:
        page.set_cropbox(fitz.Rect(*cropbox))
    if rotation:
        page.set_rotation(rotation)
    doc.save(path)
    doc.close()
    return path


def _pixels(png):
    return np.asarray(Image.open(png).convert("RGB")).astype(int)


def _dark_bbox(png):
    a = _pixels(png)
    ys, xs = np.where(a.sum(axis=2) < 60)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def _blue_near(png, xy, radius=14):
    """Blue pixels within `radius` px of xy. The leader line also draws blue, so
    a global centroid would be skewed toward the callout; a window around the
    intended balloon centre asks exactly 'is the balloon HERE'."""
    a = _pixels(png)
    mask = (a[..., 2] > 150) & (a[..., 0] < 80) & (a[..., 1] < 140)
    ys, xs = np.where(mask)
    return int((((xs - xy[0]) ** 2 + (ys - xy[1]) ** 2) <= radius ** 2).sum())


def _row(bbox):
    x0, y0, x1, y1 = bbox
    return Characteristic(pos=1, raw_text="10", target_region=[x0, y0, x1, y1],
                          balloon_xy=[x0 - 60, (y0 + y1) / 2])


@pytest.mark.parametrize("name,kw", [
    ("plain", {}),
    ("rot90", {"rotation": 90}),
    ("rot180", {"rotation": 180}),
    ("rot270", {"rotation": 270}),
    ("crop", {"cropbox": (50, 100, 500, 700)}),
    ("crop_rot90", {"cropbox": (50, 100, 500, 700), "rotation": 90}),
    ("crop_rot180", {"cropbox": (50, 100, 500, 700), "rotation": 180}),
    ("crop_rot270", {"cropbox": (50, 100, 500, 700), "rotation": 270}),
    ("crop2_rot270", {"cropbox": (30, 40, 400, 500), "rotation": 270}),
    # An OFFSET MediaBox is what a measured "shift" tuned on a zero-origin
    # page gets wrong: PyMuPDF's own transform carries the media origin.
    ("mb_plain", {"mediabox": (20, 30, 615, 872)}),
    ("mb_rot90", {"mediabox": (20, 30, 615, 872), "rotation": 90}),
    ("mb_rot180", {"mediabox": (20, 30, 615, 872), "rotation": 180}),
    ("mb_rot270", {"mediabox": (20, 30, 615, 872), "rotation": 270}),
    ("mbneg_rot90", {"mediabox": (-100, -50, 495, 792), "rotation": 90}),
    ("mbneg_rot180", {"mediabox": (-100, -50, 495, 792), "rotation": 180}),
    ("mbneg_rot270", {"mediabox": (-100, -50, 495, 792), "rotation": 270}),
    ("mbneg_crop_rot270", {"mediabox": (-100, -50, 495, 792), "cropbox": (-50, 20, 400, 600),
                           "rotation": 270}),
    ("mb_crop_rot180", {"mediabox": (20, 30, 615, 872), "cropbox": (70, 130, 520, 730),
                        "rotation": 180}),
    ("mb_crop_rot90", {"mediabox": (20, 30, 615, 872), "cropbox": (70, 130, 520, 730),
                       "rotation": 90}),
])
def test_balloon_lands_beside_the_callout_in_the_rendered_frame(tmp_path, name, kw):
    src = _make(tmp_path, name, **kw)
    first = render_page(src, dpi=_DPI, out_dir=tmp_path / (name + "_a"))
    bbox = _dark_bbox(first.png_path)
    row = _row(bbox)

    out = render_ballooned_pdf(src, [row], dpi=_DPI, out_path=tmp_path / (name + "_out" + _PDF))
    second = render_page(out, dpi=_DPI, out_dir=tmp_path / (name + "_b"))
    assert _blue_near(second.png_path, row.balloon_xy) > 30


def test_number_reads_upright_on_a_rotated_page(tmp_path):
    """The same balloon drawn on an unrotated and a rotated page must look the
    same in the displayed frame, number included -- not merely be blue."""
    row = Characteristic(pos=7, raw_text="x", target_region=[300, 300, 360, 330],
                         balloon_xy=[200, 315])
    crops = []
    for rot in (0, 90, 180, 270):
        src = tmp_path / ("o%d%s" % (rot, _PDF))
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        if rot:
            page.set_rotation(rot)
        doc.save(src)
        doc.close()
        out = render_ballooned_pdf(src, [row], dpi=_DPI, out_path=tmp_path / ("w%d%s" % (rot, _PDF)))
        png = render_page(out, dpi=_DPI, out_dir=tmp_path / ("r%d" % rot)).png_path
        crops.append(np.asarray(Image.open(png).convert("L")).astype(int)[285:345, 170:230])
    assert np.abs(crops[0] - crops[1]).mean() < 1.0
    assert np.abs(crops[0] - crops[2]).mean() < 1.0
    assert np.abs(crops[0] - crops[3]).mean() < 1.0


def _pre_f2b_reference(src, rows, dpi, out):
    """The mapping render_ballooned_pdf had before F2b, kept verbatim here so an
    unrotated page is proven to take NO transform: pixel / scale, clamped."""
    from app.pipeline.balloon_style import style_for_page
    from app.pipeline.ballooned_pdf import _BLUE, _MARGIN, _leader_segment
    scale = dpi / 72.0
    doc = fitz.open(src)
    page = doc[0]
    rect = page.rect
    style = style_for_page(min(rect.width, rect.height))
    for c in rows:
        bx, by = c.balloon_xy
        b = fitz.Point(min(max(bx / scale, rect.x0), rect.x1),
                       min(max(by / scale, rect.y0), rect.y1))
        seg = _leader_segment(b, [v / scale for v in c.target_region],
                              style.radius_pt, _MARGIN)
        if seg:
            page.draw_line(seg[0], seg[1], color=_BLUE, width=style.leader_pt)
        page.draw_circle(b, style.radius_pt, color=_BLUE, width=style.circle_pt)
        label = str(c.pos)
        tw = fitz.get_text_length(label, fontsize=style.font_pt)
        page.insert_text(fitz.Point(b.x - tw / 2, b.y + style.font_pt * 0.35),
                         label, fontsize=style.font_pt, color=_BLUE)
    doc.save(out)
    doc.close()


@pytest.mark.parametrize("name,kw", [
    ("plain", {}),
    ("crop", {"cropbox": (50, 100, 500, 700)}),
    ("mb", {"mediabox": (20, 30, 615, 872)}),
])
def test_unrotated_pages_get_the_pre_f2b_content_stream(tmp_path, name, kw):
    """Rotation == 0 must be byte-identical to the old drawing: F2b may only
    change pages that were wrong."""
    src = _make(tmp_path, name, **kw)
    row = Characteristic(pos=12, raw_text="x", target_region=[420, 290, 480, 330],
                         balloon_xy=[300, 310])
    new = render_ballooned_pdf(src, [row], dpi=_DPI, out_path=tmp_path / ("n" + _PDF))
    ref = tmp_path / ("ref" + _PDF)
    _pre_f2b_reference(src, [row], _DPI, ref)
    a, b = fitz.open(new), fitz.open(ref)
    assert a[0].read_contents() == b[0].read_contents()
    a.close()
    b.close()


def test_pymupdf_still_has_the_rotated_crop_offset_the_shift_compensates(tmp_path):
    """render_ballooned_pdf adds a shift (cropbox x0, crop_y1 - media_y1) because
    PyMuPDF 1.24's draw frame loses the crop origin on a rotated page. This pins
    that raw behaviour: drawing at the plain derotated point must MISS the
    target on a rotated, cropped page. If a PyMuPDF upgrade fixes it, this fails
    and the shift in app/pipeline/ballooned_pdf.py must be deleted -- otherwise
    every balloon on such pages is displaced the other way."""
    src = _make(tmp_path, "rawquirk", rotation=90, cropbox=(70, 130, 520, 730))
    doc = fitz.open(src)
    page = doc[0]
    target = fitz.Point(150, 100)                  # visible-frame point, pt
    page.draw_circle(target * page.derotation_matrix, 6, color=_BLUE, fill=_BLUE)
    out = tmp_path / ("rawquirk_out" + _PDF)
    doc.save(out)
    doc.close()
    png = render_page(out, dpi=72, out_dir=tmp_path / "rq").png_path
    assert _blue_near(png, (target.x, target.y), radius=8) == 0, (
        "PyMuPDF now draws rotated+cropped pages correctly: remove the shift "
        "in ballooned_pdf.render_ballooned_pdf")
