"""Balloon numbering order (F1, docs/plans/2026-11-29-f1-numbering-design.md §3).

Per view in reading order of the view boxes; inside a view, onion layers of
the anchors' convex hull, outside-in, each layer clockwise from its
top-left-most point (F1.2: the layers come from the balloons, not the view
box, so an unballooned region cannot shift the spiral); title-block rows last;
no views -> the banded raster order every record before F1 carries.
v3 (F1.3a, docs/plans/2026-12-07-f1.3a-parts-design.md) was measured and NOT
kept (docs/plans/2026-12-07-f1.3a-parts-result.md): the rule shipped is v2. The
optional `membership` (a row's own view by ink) stays as dormant plumbing for
that measurement tooling; a row without one keeps v2's smallest-containing-box
assignment, so with no membership anywhere the order IS v2.
v4 (F1.3b, docs/plans/2026-12-07-f1.3b-outline-spiral-design.md): a view with a
stored ink outline is peeled into depth bands from that outline and read along
it, each band starting where the previous ended; a view without one is v2.

Mirrored line for line in app/static/js/numbering.js and pinned by
tests/test_numbering_parity.py, so the pipeline, the export and the live
review UI agree. That is why only + - * /, floor, min, max, abs and
comparisons appear here: they are IEEE-exact in CPython and V8, where atan2
may differ in the last digit and flip a tie. `math.sqrt` is used once, for v4's
depth: IEEE 754 requires it correctly rounded, and CPython and V8 both are;
atan2 stays out."""
import math
from typing import List, Optional, Sequence

NUMBERING = "views-spiral-v4"
BAND_PX = 60          # the banded fallback's row height, as before F1
LAYER_TOL_FRAC = 0.08  # a point this close to the hull (x its bbox side) is on it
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


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _hull(pts):
    """Strict convex hull (monotone chain) of UNIQUE points sorted by (x, y)."""
    if len(pts) <= 2:
        return list(pts)
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _seg_d2(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    seg = dx * dx + dy * dy
    t = 0.0 if seg == 0 else min(1.0, max(0.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / seg))
    qx, qy = a[0] + t * dx - p[0], a[1] + t * dy - p[1]
    return qx * qx + qy * qy


def _layers(idx, points):
    """Onion layers of points[idx]: each pass takes every point within the
    tolerance of the current convex hull's boundary. idx in input order."""
    remaining, out = list(idx), []
    while remaining:
        uniq = sorted(set((points[i][0], points[i][1]) for i in remaining))
        hull = _hull(uniq)
        xs, ys = [p[0] for p in hull], [p[1] for p in hull]
        tol = LAYER_TOL_FRAC * max(max(xs) - min(xs), max(ys) - min(ys))
        edges = ([(hull[k], hull[(k + 1) % len(hull)]) for k in range(len(hull))]
                 if len(hull) > 1 else [(hull[0], hull[0])])
        layer = [i for i in remaining
                 if min(_seg_d2(points[i], a, b) for a, b in edges) <= tol * tol]
        out.append(layer)
        taken = set(layer)
        remaining = [i for i in remaining if i not in taken]
    return out


def _pseudo(dx, dy):
    """Monotone in atan2(dy, dx), in [0, 4]: with y pointing DOWN, increasing
    is clockwise on screen. Exact arithmetic only (see module docstring)."""
    if dx == 0 and dy == 0:
        return 0.0
    if dy >= 0:
        return dy / (dx + dy) if dx >= 0 else 1.0 - dx / (-dx + dy)
    return 2.0 - dy / (-dx - dy) if dx < 0 else 3.0 + dx / (dx - dy)


def _thin_keys(layer, points, ids):
    """{i: offset} along the layer's major axis from its top-left end, or None
    when the layer is not thin. Thin: every point within the layer tolerance
    (LAYER_TOL_FRAC x its bbox's larger side) of the segment between its two
    extreme points along the major axis (x when the bbox is at least as wide as
    tall, else y; extremes tie-break on the other coordinate, then id). A row
    of balloons with a few px of jitter has no meaningful angle around its
    centroid -- sorting by angle zig-zags 0, 2, 4, ..., 5, 3, 1 -- so it is
    read along its axis, from the end with the smaller x + y."""
    xs, ys = [points[i][0] for i in layer], [points[i][1] for i in layer]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    k = 0 if w >= h else 1
    tol = LAYER_TOL_FRAC * max(w, h)
    ord_key = lambda i: (points[i][k], points[i][1 - k], ids[i])  # noqa: E731
    lo, hi = min(layer, key=ord_key), max(layer, key=ord_key)
    if any(_seg_d2(points[i], points[lo], points[hi]) > tol * tol for i in layer):
        return None
    flip = points[hi][0] + points[hi][1] < points[lo][0] + points[lo][1]
    return {i: (points[hi][k] - points[i][k]) if flip else (points[i][k] - points[lo][k])
            for i in layer}


def _layer_keys(layer, points, ids):
    """{i: offset} -- clockwise from the layer's top-left-most point around
    its centroid (a thin layer: along its axis, see _thin_keys). Sums run in
    `layer` order on both sides (float determinism)."""
    thin = _thin_keys(layer, points, ids)
    if thin is not None:
        return thin
    sx = sy = 0.0
    for i in layer:
        sx += points[i][0]
        sy += points[i][1]
    cx, cy = sx / len(layer), sy / len(layer)
    start = min(layer, key=lambda i: (points[i][0] + points[i][1], points[i][1], ids[i]))
    s0 = _pseudo(points[start][0] - cx, points[start][1] - cy)
    keys = {}
    for i in layer:
        d = _pseudo(points[i][0] - cx, points[i][1] - cy) - s0
        keys[i] = d + 4.0 if d < 0 else d     # never %: Python and JS differ on negatives
    return keys


def _outline_ok(poly) -> bool:
    """A usable v4 outline: >= 3 vertices of two finite numbers each. Anything
    else (None, a stored glitch) means v2's hull layers, never an error."""
    if not isinstance(poly, (list, tuple)) or len(poly) < 3:
        return False
    for v in poly:
        if not isinstance(v, (list, tuple)) or len(v) != 2:
            return False
        for c in v:
            if isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c):
                return False
    return True


def _inside_poly(p, poly) -> bool:
    """Even-odd test, exact arithmetic (a point exactly on an edge may land
    either way -- identically in JS)."""
    inside, n = False, len(poly)
    for k in range(n):
        a, b = poly[k], poly[(k + 1) % n]
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if p[0] < x:
                inside = not inside
    return inside


def _contour_pos(p, poly):
    """(j, t, d2): the nearest outline segment j (ties: the smaller j), the
    projection parameter t in [0, 1] on it and the squared distance. (j, t)
    sorts along the outline without an arc length, so it stays exact."""
    best, n = None, len(poly)
    for j in range(n):
        a, b = poly[j], poly[(j + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        seg = dx * dx + dy * dy
        t = 0.0 if seg == 0 else min(1.0, max(0.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / seg))
        qx, qy = a[0] + t * dx - p[0], a[1] + t * dy - p[1]
        d2 = qx * qx + qy * qy
        if best is None or d2 < best[2]:
            best = (j, t, d2)
    return best


def _outline_bands(idx, points, poly):
    """(bands, pos, depth) for v4 (design §2.1-2): depth = distance to the
    outline (0 outside it); bands peeled outside-in, each every remaining
    point within w of the shallowest, in input order; pos[i] = (j, t)."""
    xs, ys = [v[0] for v in poly], [v[1] for v in poly]
    w = LAYER_TOL_FRAC * max(max(xs) - min(xs), max(ys) - min(ys))
    pos, depth = {}, {}
    for i in idx:
        j, t, d2 = _contour_pos(points[i], poly)
        pos[i] = (j, t)
        depth[i] = math.sqrt(d2) if _inside_poly(points[i], poly) else 0.0
    remaining, bands = list(idx), []
    while remaining:
        dmin = min(depth[i] for i in remaining)
        band = [i for i in remaining if depth[i] <= dmin + w]
        bands.append(band)
        taken = set(band)
        remaining = [i for i in remaining if i not in taken]
    return bands, pos, depth


def _cyc(p, ref, n):
    """Position p relative to ref going clockwise: a point on ref's own
    segment but behind it is a whole turn away. Never %: Python and JS differ
    on negatives."""
    jj = p[0] - ref[0] if p[0] >= ref[0] else p[0] - ref[0] + n
    if jj == 0 and p[1] < ref[1]:
        jj = n
    return jj, p[1]


def _outline_order(idx, points, ids, poly):
    """idx in v4 order (design §2.3-4): band 0 clockwise along the outline
    from its top-left-most point; every later band from its first point at
    or after where the previous band ended -- one continuous inward spiral,
    ending in the deepest band, never back beside the first balloon."""
    n = len(poly)
    bands, pos, depth = _outline_bands(idx, points, poly)
    out, ref = [], None
    for band in bands:
        start = None
        if ref is None:
            start = min(band, key=lambda i: (points[i][0] + points[i][1], points[i][1], ids[i]))
            ref = pos[start]
        band = sorted(band, key=lambda i: (*_cyc(pos[i], ref, n), 0 if i == start else 1,
                                           depth[i], points[i][1], points[i][0], ids[i]))
        out.extend(band)
        ref = pos[band[-1]]
    return out


def order_indices(points: Sequence, ids: Sequence[str], views: Optional[List],
                  title_box: Optional[Sequence],
                  membership: Optional[Sequence] = None,
                  outlines: Optional[Sequence] = None) -> List[int]:
    """Indices of `points` in numbering order. `points[i]` is row i's anchor
    centre (see point_of); `ids[i]` breaks exact ties. Boxes are 4 finite
    numbers [x0, y0, x1, y1] (or None) and points are finite: callers
    validate, this stays branch-free on purpose so the JS mirror can match.
    `membership[i]` (F1.3a) is row i's view index by ink, or None: a valid
    index wins over the box rule, None/invalid falls back to `_assign`.
    `outlines[v]` (F1.3b) is view v's stored ink outline, or None: a usable one
    orders that view by v4, anything else by v2's hull layers."""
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
        v = view_of[i]
        layer, off = place[i]
        return (pos_of[v], layer, off, p[1], p[0], ids[i])
    # The view box only assigns points to views; members stay in input order.
    view_of, members = {}, {}
    for i in range(n):
        if not (title_box and _contains(title_box, points[i])):
            m = membership[i] if membership is not None else None
            # Ink membership (F1.3a) when it names a real view; else v2's box.
            ok = isinstance(m, int) and not isinstance(m, bool) and 0 <= m < len(views)
            view_of[i] = m if ok else _assign(points[i], views)
            members.setdefault(view_of[i], []).append(i)
    place = {}
    for v in members:
        ol = outlines[v] if isinstance(outlines, (list, tuple)) and v < len(outlines) else None
        if _outline_ok(ol):
            # v4: one sequence per view; its index is the in-view key.
            for k, i in enumerate(_outline_order(members[v], points, ids, ol)):
                place[i] = (0, k)
            continue
        for li, layer in enumerate(_layers(members[v], points)):
            for i, off in _layer_keys(layer, points, ids).items():
                place[i] = (li, off)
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


def order(rows, views=None, title_box=None, outlines=None) -> list:
    """`rows` (Characteristics or dicts) in numbering order."""
    get_id = (lambda r: r.get("id") or "") if rows and isinstance(rows[0], dict) \
        else (lambda r: getattr(r, "id", "") or "")
    get_view = (lambda r: r.get("view")) if rows and isinstance(rows[0], dict) \
        else (lambda r: getattr(r, "view", None))
    idx = order_indices([point_of(r) for r in rows], [get_id(r) for r in rows],
                        views, title_box, [get_view(r) for r in rows],
                        outlines=outlines)
    return [rows[i] for i in idx]
