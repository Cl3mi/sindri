"""Balloon numbering order (F1, docs/plans/2026-11-29-f1-numbering-design.md §3).

Per view in reading order of the view boxes; inside a view clockwise from the
top-left corner, outside-in (a "snail"); title-block rows last; no views ->
the banded raster order every record before F1 carries.

Mirrored line for line in app/static/js/numbering.js and pinned by
tests/test_numbering_parity.py, so the pipeline, the export and the live
review UI agree. That is why only + - * /, floor, min, max, abs and
comparisons appear here: they are IEEE-exact in CPython and V8, where atan2
or sqrt may differ in the last digit and flip a tie."""
import math
from typing import List, Optional, Sequence

NUMBERING = "views-spiral-v1"
BAND_PX = 60          # the banded fallback's row height, as before F1
RINGS = 3             # outer / middle / core
VIEW_BAND_FRAC = 0.1  # views whose tops lie within 10% of the views' extent share a row


def _band(y: float, h: float) -> int:
    # floor(q + 0.5), not round(): Python rounds half to even, JS half up.
    return math.floor(y / h + 0.5)


def _contains(b, p) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def _area(b) -> float:
    return (b[2] - b[0]) * (b[3] - b[1])


def _dist2(b, p) -> float:
    dx = max(b[0] - p[0], 0.0, p[0] - b[2])
    dy = max(b[1] - p[1], 0.0, p[1] - b[3])
    return dx * dx + dy * dy


def _assign(p, views) -> int:
    inside = [i for i, b in enumerate(views) if _contains(b, p)]
    if inside:
        return min(inside, key=lambda i: (_area(views[i]), i))
    return min(range(len(views)), key=lambda i: (_dist2(views[i], p), _area(views[i]), i))


def _perimeter(px: float, py: float) -> float:
    # Clockwise from the top-left corner along the unit square. A corner takes
    # the earlier edge (§3); the two edges only disagree at the top-left
    # (0 via the top edge, 8 via the left edge), which checking the top edge
    # first resolves to 0. Every other corner gives the same value either way.
    if py == -1.0 and px < 1.0:
        return px + 1.0
    if px == 1.0 and py < 1.0:
        return 2.0 + (py + 1.0)
    if py == 1.0 and px > -1.0:
        return 4.0 + (1.0 - px)
    return 6.0 + (1.0 - py)


def _spiral_key(p, b):
    hw, hh = (b[2] - b[0]) / 2.0, (b[3] - b[1]) / 2.0
    ux = 0.0 if hw <= 0 else min(1.0, max(-1.0, (p[0] - (b[0] + hw)) / hw))
    uy = 0.0 if hh <= 0 else min(1.0, max(-1.0, (p[1] - (b[1] + hh)) / hh))
    s = max(abs(ux), abs(uy))
    ring = min(RINGS - 1, math.floor((1.0 - s) * RINGS))
    t = 0.0 if s == 0 else _perimeter(ux / s, uy / s)
    return (ring, t)


def order_indices(points: Sequence, ids: Sequence[str], views: Optional[List],
                  title_box: Optional[Sequence]) -> List[int]:
    """Indices of `points` in numbering order. `points[i]` is row i's anchor
    centre (see point_of); `ids[i]` breaks exact ties. Boxes are 4 finite
    numbers [x0, y0, x1, y1] (or None) and points are finite: callers
    validate, this stays branch-free on purpose so the JS mirror can match."""
    n = len(points)
    if not views:
        return sorted(range(n), key=lambda i: (_band(points[i][1], BAND_PX), points[i][0],
                                               points[i][1], ids[i]))
    # Bucketed from the highest top on purpose: the topmost view starts row 0.
    top = min(b[1] for b in views)
    band_h = (max(b[3] for b in views) - top) * VIEW_BAND_FRAC
    rank = sorted(range(len(views)), key=lambda v: (
        0 if band_h <= 0 else math.floor((views[v][1] - top) / band_h),
        views[v][0], v))
    pos_of = {v: k for k, v in enumerate(rank)}
    title_group = len(views)

    def key(i):
        p = points[i]
        if title_box and _contains(title_box, p):
            return (title_group, _band(p[1], BAND_PX), p[0], p[1], ids[i])
        v = _assign(p, views)
        ring, t = _spiral_key(p, views[v])
        return (pos_of[v], ring, t, p[1], p[0], ids[i])
    return sorted(range(n), key=key)


def point_of(row) -> tuple:
    """A row's sort point: anchor centre, else bubble, else the origin -- the
    same fallback state.js has always used."""
    get = (lambda k: row.get(k)) if isinstance(row, dict) else (lambda k: getattr(row, k, None))
    b, xy = get("target_region"), get("balloon_xy")
    if b is not None:
        return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
    if xy is not None:
        return (float(xy[0]), float(xy[1]))
    return (0.0, 0.0)


def order(rows, views=None, title_box=None) -> list:
    """`rows` (Characteristics or dicts) in numbering order."""
    get_id = (lambda r: r.get("id") or "") if rows and isinstance(rows[0], dict) \
        else (lambda r: getattr(r, "id", "") or "")
    idx = order_indices([point_of(r) for r in rows], [get_id(r) for r in rows],
                        views, title_box)
    return [rows[i] for i in idx]
