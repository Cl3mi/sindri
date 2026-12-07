"""Number detected characteristics in reading order and position their balloons.

Pure functions over Characteristic lists: numbering sorts top-to-bottom in
horizontal bands then left-to-right; placement offsets a balloon marker from the
callout into nearby space (the human fixes overlaps by dragging in review).
"""
import math
from typing import Optional

from app.pipeline.balloon_style import style_for_page
from app.pipeline.ring import RING_GAP_PT

# Where to try putting a marker, in units of `gap`, best first. Up-and-left is
# the historical position and stays first, so an uncrowded drawing is placed
# exactly as before; the rest walk the other three diagonals and then further
# out, which keeps the marker near the callout it belongs to.
_CANDIDATE_OFFSETS = ((-1, -1), (1, -1), (-1, 1), (1, 1),
                      (-2, -1), (2, -1), (-1, -2), (1, -2),
                      (-2, -2), (2, 2), (-3, -1), (3, -1))


class InkMap:
    """Where the drawing has ink, at 1/`factor` resolution, for whitespace
    queries. A coarse cell counts as ink if ANY pixel in it is, so "no ink"
    means genuinely blank. Built from a binary page array (True = ink)."""

    def __init__(self, dark, factor: int = 3):
        import numpy as np
        h, w = dark.shape
        f = self.f = max(1, int(factor))
        H, W = -(-h // f), -(-w // f)
        pad = np.zeros((H * f, W * f), dtype=bool)
        pad[:h, :w] = dark
        self.cells = pad.reshape(H, f, W, f).any(axis=(1, 3))
        self.width, self.height = w, h
        self._sum = np.pad(self.cells.astype(np.int32).cumsum(0).cumsum(1),
                           ((1, 0), (1, 0)))

    @classmethod
    def from_image(cls, image, factor: int = 3, threshold: int = 170):
        import numpy as np
        return cls(np.asarray(image.convert("L")) < threshold, factor)

    def ink_in(self, box) -> int:
        """Number of ink cells inside `box` (page pixels)."""
        f = self.f
        H, W = self.cells.shape
        x0 = max(0, int(box[0]) // f)
        y0 = max(0, int(box[1]) // f)
        x1 = min(W, -(-int(box[2]) // f))
        y1 = min(H, -(-int(box[3]) // f))
        if x1 <= x0 or y1 <= y0:
            return 0
        s = self._sum
        return int(s[y1, x1] - s[y0, x1] - s[y1, x0] + s[y0, x0])

    def inside_page(self, box, margin: int = 0) -> bool:
        return (box[0] >= margin and box[1] >= margin
                and box[2] <= self.width - margin and box[3] <= self.height - margin)

    def segment_ink(self, p, q, skip_box=None) -> int:
        """Ink cells met walking p -> q, ignoring those inside `skip_box`."""
        f = self.f
        n = max(1, int(math.hypot(q[0] - p[0], q[1] - p[1]) / f))
        H, W = self.cells.shape
        hits = 0
        for i in range(n + 1):
            x = p[0] + (q[0] - p[0]) * i / n
            y = p[1] + (q[1] - p[1]) * i / n
            if skip_box and skip_box[0] <= x <= skip_box[2] and skip_box[1] <= y <= skip_box[3]:
                continue
            cx, cy = int(x) // f, int(y) // f
            if 0 <= cx < W and 0 <= cy < H and self.cells[cy, cx]:
                hits += 1
        return hits


# Directions tried around a callout, as angles in degrees clockwise from "right"
# in image space (y down). Up-left (225) is the historical position and gets a
# small bias so an uncrowded drawing still looks the way it always did.
_ANGLES = tuple(range(0, 360, 20))
_PREFERRED_ANGLE = 225.0


def _ray_exit(box, ux, uy) -> float:
    """Distance from the callout's centre to its edge along (ux, uy)."""
    hw, hh = (box[2] - box[0]) / 2.0, (box[3] - box[1]) / 2.0
    tx = hw / abs(ux) if abs(ux) > 1e-9 else math.inf
    ty = hh / abs(uy) if abs(uy) > 1e-9 else math.inf
    return min(tx, ty)


def _find_whitespace(box, ink, r, boxes, placed, own_box, margin, lead_px, max_reach):
    """The best balloon centre in blank space near `box`, or None.

    The circle (radius r, already padded by the caller) must contain no ink, sit
    on the page, and clear other callouts and balloons. Among those, the cost is
    leader length plus a heavy charge per ink cell the leader crosses, so a
    nearer spot wins unless its leader would cut through the drawing - then a
    longer leader to a cleaner spot does."""
    cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
    step = max(2.0, r * 0.5)
    best, best_cost = None, None
    for ang in _ANGLES:
        a = math.radians(ang)
        ux, uy = math.cos(a), math.sin(a)
        dist = _ray_exit(box, ux, uy) + r + lead_px
        bias = (1 - math.cos(math.radians(ang - _PREFERRED_ANGLE))) * r * 1.0
        while dist <= max_reach:
            x, y = cx + ux * dist, cy + uy * dist
            circle = (x - r, y - r, x + r, y + r)
            if best_cost is not None and dist + bias >= best_cost:
                break                       # farther along this ray cannot win
            if ink.inside_page(circle, margin) and ink.ink_in(circle) == 0 \
                    and _is_clear((x, y), r, boxes, placed, own_box):
                # leader runs balloon rim -> callout edge; both ends are ours
                crossing = ink.segment_ink((x, y), (cx, cy), skip_box=_grow(box, ink.f * 2))
                cost = dist + bias + crossing * ink.f * 4.0
                if best_cost is None or cost < best_cost:
                    best, best_cost = (x, y), cost
                break                       # first blank spot on this ray; farther only lengthens
            dist += step
    return best


def _grow(box, d):
    return (box[0] - d, box[1] - d, box[2] + d, box[3] + d)


def _center(box):
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


def _hits_box(xy, r, box):
    """Does a marker of radius `r` centred at `xy` touch axis-aligned `box`?"""
    x, y = xy
    nx = max(box[0], min(x, box[2]))
    ny = max(box[1], min(y, box[3]))
    return (x - nx) ** 2 + (y - ny) ** 2 < r * r


def _is_clear(xy, r, boxes, placed, own_box):
    """True when a marker at `xy` covers no OTHER callout and no earlier marker.

    Its own callout is excluded: the balloon belongs to that value and sitting
    near it is the point. Two markers need 2r between centres to keep both
    numbers readable."""
    for box in boxes:
        if box is not own_box and _hits_box(xy, r, box):
            return False
    for px, py in placed:
        if (xy[0] - px) ** 2 + (xy[1] - py) ** 2 < (2 * r) ** 2:
            return False
    return True


def number_characteristics(chars, band_tol: int = 60, views=None, title_box=None,
                           outlines=None):
    """Assign pos = 1..N in F1 numbering order (app/pipeline/numbering.py):
    per view, clockwise, outside-in, title block last; with no views the
    banded order. `outlines` (views.view_outlines, aligned with `views`) makes
    a view with one read along its outline instead (v4). Returns the ordered list (pos set in place). `band_tol` is
    kept for callers but the band is numbering.BAND_PX, the value JS shares."""
    from app.pipeline.numbering import order
    ordered = order(list(chars), views, title_box, outlines=outlines)
    for i, c in enumerate(ordered, start=1):
        c.pos = i
    return ordered


def place_balloons(chars, dpi: int = 300, gap_pt: float = 14.0,
                   margin: int = 10, offset: int = None, ink: "InkMap" = None,
                   reach_pt: float = 120.0, clearance_pt: float = 3.0,
                   short_side_pt: Optional[float] = None, views=None, title_box=None,
                   outlines=None, placement: str = "ring", stats: Optional[dict] = None):
    """Set balloon_xy for each characteristic: a marker offset up-and-left from
    the callout's top-left corner, clamped so it stays on the page. The leader
    line to the callout is drawn later from balloon_xy to target_region.

    The gap is expressed in PDF points (`gap_pt`) and converted to render pixels
    via `dpi`, so the balloon sits a physically-constant distance from the
    callout at any render resolution — it does not blow up with DPI the way a
    fixed pixel offset did. Since detection boxes are now tightened to their ink
    (see boxes.tighten_to_ink), this corner is the real glyph corner, so a modest
    gap keeps the balloon next to its number instead of drifting into the page.
    `offset` (pixels) overrides the computed gap when given.

    With an `ink` map the balloon goes into BLANK space: the nearest spot (up to
    `reach_pt` away, so leaders may be long) whose circle, padded by
    `clearance_pt`, touches no part of the drawing and no other callout or
    balloon. Where no blank spot exists the fixed-offset search below is the
    fallback, as before.

    `short_side_pt` is the page's short side in PDF points, which sizes the
    marker (balloon_style scales it with the sheet); None = unknown = the
    reference style.

    Ring pass (F3, docs/plans/2026-12-07-f3-ring-placement-design.md §2): given
    `views` and `outlines` (aligned, as numbering uses them) and `placement`
    "ring", the outer-band balloons of each outlined view are placed first on a
    ring just outside the outline, in number order (`_ring_pass`); every row the
    ring did not place then goes through the loop below as always. `stats`, if
    given, receives `ring_bubbles`, `ring_fallback` and `radius_px`. With
    `placement="nearest"`, or no views or outlines, placement is exactly what it
    was before F3."""
    gap = offset if offset is not None else int(round(gap_pt * dpi / 72.0))
    # The marker is drawn with balloon_style's radius for this page, so its
    # footprint in image space scales with the render dpi exactly as the gap
    # does, and with the sheet exactly as the drawn circle does.
    r = style_for_page(short_side_pt).radius_pt * dpi / 72.0
    boxes = [c.target_region for c in chars if c.target_region]
    placed = []
    pad = r + clearance_pt * dpi / 72.0
    ring_spots = {}
    if stats is not None:
        stats.update(ring_bubbles=0, ring_fallback=0, radius_px=r)
    if placement == "ring" and ink is not None and views and outlines:
        try:
            ring_spots = _ring_pass(chars, views, title_box, outlines, ink, pad,
                                    gap_px=RING_GAP_PT * dpi / 72.0,
                                    clearance_px=clearance_pt * dpi / 72.0,
                                    reach=reach_pt * dpi / 72.0,
                                    boxes=boxes, margin=margin, stats=stats)
        except Exception:  # noqa: BLE001 -- placement must never fail a drawing
            # _ring_pass catches each view's failure itself; this is for the
            # view assignment before it, which leaves no view a ring.
            ring_spots = {}
            if stats is not None:
                stats.update(ring_bubbles=0, ring_fallback=0)
    placed.extend(ring_spots.values())
    for c in chars:
        if id(c) in ring_spots:
            c.balloon_xy = ring_spots[id(c)]
            continue
        if ink is not None:
            spot = _find_whitespace(
                c.target_region, ink, r + clearance_pt * dpi / 72.0, boxes, placed,
                c.target_region, margin, lead_px=gap_pt * 0.5 * dpi / 72.0,
                max_reach=reach_pt * dpi / 72.0)
            if spot is not None:
                c.balloon_xy = spot
                placed.append(spot)
                continue
        x0, y0 = c.target_region[0], c.target_region[1]
        for dx, dy in _CANDIDATE_OFFSETS:
            bx = max(margin, x0 + dx * gap)
            by = max(margin, y0 + dy * gap)
            if _is_clear((bx, by), r, boxes, placed, c.target_region):
                break
        # Falls through with the last candidate when a dense drawing offers
        # nowhere clear. An overlapping balloon is still better than none: it is
        # visible and draggable, whereas skipping it loses the characteristic
        # from the sheet entirely.
        c.balloon_xy = (bx, by)
        placed.append((bx, by))
    return chars


def _ring_pass(chars, views, title_box, outlines, ink, pad, gap_px, clearance_px,
               reach, boxes, margin, stats):
    """{id(c): spot} for the outer-band balloons of every outlined view (F3
    design §2): their callouts' outline positions, spread in number order,
    pushed outward; a blocked spot is nudged outward by pad/2 steps within
    `reach` of the outline, else that balloon is left to today's search and
    counted. Views are assigned exactly as numbering assigns them."""
    from app.pipeline import numbering
    groups = {}
    for c in chars:
        if not c.target_region:
            continue
        p = numbering.point_of(c)
        if title_box and numbering._contains(title_box, p):
            continue
        groups.setdefault(numbering._assign(p, views), []).append(c)
    # Every usable outline, so no ring spot lands inside a part: inside a
    # neighbouring view's outline it would sit in that view's blank dilation
    # margin, beside the wrong part.
    usable = [q for q in outlines if numbering._outline_ok(q)] \
        if isinstance(outlines, (list, tuple)) else []
    spots, placed = {}, []
    for v, members in groups.items():
        poly = outlines[v] if isinstance(outlines, (list, tuple)) and v < len(outlines) else None
        if not numbering._outline_ok(poly):
            continue
        # Never fatal PER VIEW (design §2.6): a view whose ring fails leaves
        # its balloons to today's placement, and nothing of it is committed
        # (spots, placed or stats), so the other views keep their ring and the
        # counts still say what was placed.
        try:
            found = _ring_view(members, poly, usable, ink, pad, gap_px,
                               clearance_px, reach, boxes, margin, placed)
        except Exception:  # noqa: BLE001 -- placement must never fail a drawing
            continue
        for c, hit in found:
            if hit is not None:
                spots[id(c)] = hit
                placed.append(hit)
            if stats is not None:
                stats["ring_bubbles" if hit is not None else "ring_fallback"] += 1
    return spots


def _ring_view(members, poly, usable, ink, pad, gap_px, clearance_px, reach,
               boxes, margin, placed):
    """[(c, spot or None)] for one view's outer band, in number order. Reads
    `placed` (earlier views' ring bubbles) and never mutates it, so a raise
    half-way leaves the caller's state untouched."""
    from app.pipeline import numbering
    from app.pipeline.ring import ring_targets
    placed = list(placed)
    found = []
    pts = [numbering.point_of(c) for c in members]
    bands, _, _ = numbering._outline_bands(list(range(len(members))), pts, poly)
    outer = sorted((members[i] for i in bands[0]), key=lambda c: c.pos)
    # d = 2r + clearance (design §2.2), r the padded radius. Exactly 2r
    # would put a pooled block's neighbours one `_is_clear` diameter
    # apart, where its strict `<` rejects about every second one by a few
    # ulps and the nudge turns a bunched run into a zigzag.
    targets = ring_targets([numbering.point_of(c) for c in outer], poly,
                           offset=pad + gap_px, d=2 * pad + clearance_px)
    for c, (spot, n, base) in zip(outer, targets):
        hit, k = None, 0
        while True:
            x, y = spot[0] + n[0] * k * pad / 2, spot[1] + n[1] * k * pad / 2
            if math.hypot(x - base[0], y - base[1]) > reach:
                break
            # Back inside its OWN outline means the walk crossed the part
            # (a slot narrower than pad + gap): farther out is only deeper
            # into the part or past it, so the balloon falls back.
            if numbering._inside_poly((x, y), poly):
                break
            if any(numbering._inside_poly((x, y), q) for q in usable):
                k += 1
                continue
            circle = (x - pad, y - pad, x + pad, y + pad)
            if ink.inside_page(circle, margin) and ink.ink_in(circle) == 0 \
                    and _is_clear((x, y), pad, boxes, placed, c.target_region):
                hit = (x, y)
                break
            k += 1
        if hit is not None:
            placed.append(hit)
        found.append((c, hit))
    return found
