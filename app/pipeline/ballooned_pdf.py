"""Draw numbered balloons + leader lines onto a copy of the source PDF.

Coordinates on Characteristic rows are image-space pixels at render dpi; convert
back to PDF points by dividing by scale = dpi/72. The source PDF is never
mutated — a new file is written to out_path.
"""
from pathlib import Path
import fitz

from app.pipeline.balloon_style import style_for_page

_BLUE = (0.0, 0.3, 0.8)


_MARGIN = 2.5      # clear space between a leader line and the callout it points at (pt)


def _leader_segment(b, box, radius, margin):
    """Leader from the balloon's rim to just outside the callout box.

    `b` is the balloon centre, `box` the callout (x0, y0, x1, y1), all in PDF
    points. The line starts on the circle's edge (so it never crosses the number
    inside) and stops `margin` short of the box edge (so it never touches the
    callout's glyphs). Returns None when the balloon is too close to the box
    for a visible line."""
    x0, y0, x1, y1 = box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin
    cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
    dx, dy = cx - b.x, cy - b.y
    dist = (dx * dx + dy * dy) ** 0.5
    if dist == 0:
        return None
    # Slab clip of the ray b -> centre against the inflated box: t at which the
    # ray first enters it (b is outside, so the entry parameter is the larger of
    # the per-axis entry times).
    t_enter = 0.0
    for o, d, lo, hi in ((b.x, dx, x0, x1), (b.y, dy, y0, y1)):
        if d == 0:
            if not lo <= o <= hi:
                return None
            continue
        ta, tb = (lo - o) / d, (hi - o) / d
        t_enter = max(t_enter, min(ta, tb))
    if t_enter >= 1.0:
        return None
    start = radius / dist                      # rim of the balloon, as a ray fraction
    if t_enter <= start:
        return None                            # circle already touches the margin
    return (fitz.Point(b.x + dx * start, b.y + dy * start),
            fitz.Point(b.x + dx * t_enter, b.y + dy * t_enter))


def render_ballooned_pdf(src_pdf, rows, dpi: int = 300, out_path=None, page_index: int = 0):
    out_path = Path(out_path)
    scale = dpi / 72.0
    doc = fitz.open(src_pdf)
    page = doc[page_index]
    rect = page.rect
    # `render_page` rasterises the page as DISPLAYED (rotation applied, crop box
    # at the pixmap origin) but draw_*/insert_text take UNROTATED page
    # coordinates. Work in the visible frame (where the pixels and the leader
    # geometry live), and derotate only at the drawing call.
    derot = page.derotation_matrix
    rot = page.rotation

    def to_visible(x, y):
        px = min(max(x / scale, rect.x0), rect.x1)
        py = min(max(y / scale, rect.y0), rect.y1)
        return fitz.Point(px, py)

    # Why a shift is needed (PyMuPDF 1.24, measured against its renderer): the
    # draw frame is page.transformation_matrix inverted. Unrotated, that matrix
    # carries the crop box origin; for a rotated page it takes a branch that
    # keeps only the flip -- (1, 0, 0, -1, 0, crop_height) -- so draw_* land at
    # R(p + (-x0, crop_y1 - media_y1)) instead of R(p), with x0/y1 the crop box
    # edges as `page.cropbox` reports them (x absolute, y measured down from
    # the MediaBox top) and R the page rotation. Pre-shift by the opposite.
    # remove_rotation() was tried instead and rejected: on any page with a crop
    # box it changes what renders. Never applied at rotation 0, so unrotated
    # pages keep the exact pre-F2b drawing; tests pin every box shape.
    cb, mb = page.cropbox, page.mediabox
    shift = fitz.Point(cb.x0, cb.y1 - mb.y1) if rot else fitz.Point(0, 0)

    def to_page(p):
        # No arithmetic at all for rotation 0: the pre-F2b drawing, exactly.
        return p * derot + shift if rot else p

    # One style for the whole page: placement reserved space for exactly this
    # balloon (place.py asks balloon_style for the same page). page.rect is the
    # true size in points, not a clamped render size.
    style = style_for_page(min(rect.width, rect.height))
    for c in rows:
        if not c.balloon_xy or not c.target_region:
            continue
        bx, by = c.balloon_xy
        b_pt = to_visible(bx, by)
        tx0, ty0, tx1, ty1 = c.target_region
        box_pt = [tx0 / scale, ty0 / scale, tx1 / scale, ty1 / scale]
        seg = _leader_segment(b_pt, box_pt, style.radius_pt, _MARGIN)
        if seg:
            page.draw_line(to_page(seg[0]), to_page(seg[1]), color=_BLUE, width=style.leader_pt)
        page.draw_circle(to_page(b_pt), style.radius_pt, color=_BLUE, width=style.circle_pt)
        # Centred by measured width: the old fixed -5/+4 offset sat off-centre
        # for two-digit numbers and would drift further as the font scales.
        label = str(c.pos)
        tw = fitz.get_text_length(label, fontsize=style.font_pt)
        # rotate= keeps the number upright in the displayed frame.
        page.insert_text(to_page(fitz.Point(b_pt.x - tw / 2, b_pt.y + style.font_pt * 0.35)),
                         label, fontsize=style.font_pt, color=_BLUE, rotate=rot)

    doc.save(out_path)
    doc.close()
    return out_path
