"""Where the views of a drawing are, for F1 numbering (design §4).

Ink islands first: the page's ink at ~1 mm cells, the sheet frame and the
title block cleared, dilated by a whitespace gap so extension and leader lines
join their view while blank paper keeps views apart, then 4-connected
components. If that yields nothing usable, single-linkage clusters of the
callout anchors. Never raises: on any failure, (None, None) -- the banded
order, as every pre-F1 record has. No scipy in the environment, so the flood
fill and dilation are numpy + a deque."""
from collections import deque
from typing import List, Optional, Sequence, Tuple

GAP_MM = 6.0            # whitespace that separates two views
MIN_AREA_MM2 = 100.0    # smaller islands are specks, not views
FRAME_SPAN = 0.8        # a cell row/column inked over 80% of the page is a frame line
FRAME_ZONE = 0.08       # ...and only counts within 8% of the page edge
# DIN frames keep a 20 mm filing margin on the left, which is more than 8% of
# an A4 portrait's 210 mm: without an absolute floor that frame line lies
# outside the zone, survives as a 1 mm x 277 mm "view" and swallows any view
# drawn near it. 30 mm covers the margin plus the line's own width.
FRAME_ZONE_MIN_MM = 30.0
# Line art is mostly white paper. When more than half the grid is inked after
# the frame and title block are cleared, the page is a grey or dirty scan whose
# "island" would be the whole sheet -- unusable, so clusters take over. A box
# size test cannot see this: the frame strip leaves ~70% of an A3, not 90%.
MAX_INK_FRAC = 0.5
TITLE_PAD_MM = 2.0
CLUSTER_MM = 25.0
CLUSTER_PAD_MM = 5.0
MIN_PART_ANCHORS = 3    # fewer balloons than this is a satellite, not a part
BARRIER_FRAC = 0.5      # a straight run this long (x page side) separates parts
PART_INK_FRAC = 0.10    # F1.3a: less ink than this x the largest island = satellite
MEMBER_REACH_X = 4      # F1.3a: nearest-island search radius, x the dilation reach


def cluster_views(anchors: Sequence[Tuple[float, float]], px_per_mm: float) -> List[list]:
    """Single-linkage clusters of anchor points (CLUSTER_MM), each as its
    bounding box padded by CLUSTER_PAD_MM, in the anchors' own units."""
    n = len(anchors)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    lim2 = (CLUSTER_MM * px_per_mm) ** 2
    for i in range(n):
        for j in range(i + 1, n):
            dx, dy = anchors[i][0] - anchors[j][0], anchors[i][1] - anchors[j][1]
            if dx * dx + dy * dy <= lim2:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(anchors[i])
    pad = CLUSTER_PAD_MM * px_per_mm
    return [[min(p[0] for p in g) - pad, min(p[1] for p in g) - pad,
             max(p[0] for p in g) + pad, max(p[1] for p in g) + pad]
            for g in groups.values()]


def _cells(image, cell: int):
    import numpy as np
    ink = np.asarray(image.convert("L")) < 170
    h, w = ink.shape
    H, W = -(-h // cell), -(-w // cell)
    pad = np.zeros((H * cell, W * cell), dtype=bool)
    pad[:h, :w] = ink
    return pad.reshape(H, cell, W, cell).any(axis=(1, 3))


def _longest_run(a):
    """Longest contiguous True run along the last axis of a 2-D bool array."""
    import numpy as np
    n, m = a.shape
    padded = np.zeros((n, m + 2), dtype=np.int8)
    padded[:, 1:-1] = a
    d = np.diff(padded, axis=1)
    best = np.zeros(n, dtype=np.int64)
    for r in range(n):
        starts, ends = np.nonzero(d[r] == 1)[0], np.nonzero(d[r] == -1)[0]
        if len(starts):
            best[r] = int((ends - starts).max())
    return best


def _run_mask(a, min_run: float, anchor=None):
    """Cells of `a` (2-D bool) on a contiguous True run of at least `min_run`
    along the last axis. With `anchor` (same shape), a run counts only when
    BOTH its end cells are anchored."""
    import numpy as np
    n, m = a.shape
    padded = np.zeros((n, m + 2), dtype=np.int8)
    padded[:, 1:-1] = a
    d = np.diff(padded, axis=1)
    out = np.zeros((n, m), dtype=bool)
    for r in range(n):
        for st, en in zip(np.nonzero(d[r] == 1)[0], np.nonzero(d[r] == -1)[0]):
            if en - st >= min_run and (anchor is None or (anchor[r, st] and anchor[r, en - 1])):
                out[r, st:en] = True
    return out


def _barriers(g, cleared, reach: int):
    """Cells on a straight ink run of BARRIER_FRAC of the page width (rows) or
    height (columns) that runs from wall to wall: both ends within `reach`
    cells of a cleared cell (the stripped frame, the title block) or of a
    perpendicular run. That is a table grid's internal line. A centreline is as
    long but stops a few mm past its part, so it is no barrier -- and a long
    part's own outline edge is not either, unless it ends at such a wall;
    fold_satellites copes with the pieces."""
    H, W = g.shape
    rows = _run_mask(g, BARRIER_FRAC * W)
    cols = _run_mask(g.T, BARRIER_FRAC * H).T
    return (_run_mask(g, BARRIER_FRAC * W, _dilate(cleared | cols, reach))
            | _run_mask(g.T, BARRIER_FRAC * H, _dilate(cleared | rows, reach).T).T)


def _strip_frame(g, cells_per_mm: float):
    """Clear the sheet frame from `g`; returns the mask of cleared cells."""
    import numpy as np
    H, W = g.shape
    cleared = np.zeros((H, W), dtype=bool)
    # A frame line is ONE ink run across the sheet; ink merely totalling 80%
    # of a row (dimension text, hatching) is not a frame.
    rows = [r for r, run in enumerate(_longest_run(g)) if run >= FRAME_SPAN * W]
    cols = [c for c, run in enumerate(_longest_run(g.T)) if run >= FRAME_SPAN * H]
    floor = round(FRAME_ZONE_MIN_MM * cells_per_mm)
    zr, zc = max(int(H * FRAME_ZONE), floor), max(int(W * FRAME_ZONE), floor)
    top = [r for r in rows if r <= zr]
    bot = [r for r in rows if r >= H - 1 - zr]
    left = [c for c in cols if c <= zc]
    right = [c for c in cols if c >= W - 1 - zc]
    if top:
        cleared[:max(top) + 1, :] = True
    if bot:
        cleared[min(bot):, :] = True
    if left:
        cleared[:, :max(left) + 1] = True
    if right:
        cleared[:, min(right):] = True
    g[cleared] = False
    return cleared


def _dilate(g, r: int):
    import numpy as np
    H, W = g.shape
    s = np.pad(g.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    y0 = np.clip(np.arange(H) - r, 0, H)[:, None]
    y1 = np.clip(np.arange(H) + r + 1, 0, H)[:, None]
    x0 = np.clip(np.arange(W) - r, 0, W)[None, :]
    x1 = np.clip(np.arange(W) + r + 1, 0, W)[None, :]
    return (s[y1, x1] - s[y0, x1] - s[y1, x0] + s[y0, x0]) > 0


def _islands(image, title_box, scale: float, barriers: bool = True):
    """(islands, label, cell, reach). islands: [{"box", "ink", "label"}] in
    flood order; label: the int grid of GROWN cells (0 = none) that F1.3a's
    membership reads; cell: px per grid cell; reach: the dilation in cells.
    Exactly ink_views' detection, with what F1.3a needs kept instead of
    thrown away. ([], None, cell, reach) when the page is unusable."""
    import numpy as np
    px_per_mm = scale * 72.0 / 25.4
    cell = max(1, int(round(px_per_mm)))
    g = _cells(image, cell)
    cleared = _strip_frame(g, px_per_mm / cell)
    if title_box is not None:
        p = TITLE_PAD_MM * px_per_mm
        x0, y0 = int(max(0, title_box[0] - p) // cell), int(max(0, title_box[1] - p) // cell)
        x1, y1 = int((title_box[2] + p) // cell) + 1, int((title_box[3] + p) // cell) + 1
        g[y0:y1, x0:x1] = False
        cleared[y0:y1, x0:x1] = True
    reach = max(1, int(round(GAP_MM * px_per_mm / cell)))
    if g.mean() > MAX_INK_FRAC:
        return [], None, cell, reach
    barrier = _barriers(g, cleared, reach) if barriers else np.zeros_like(g)
    g[barrier] = False
    grown = _dilate(g, reach)
    grown[barrier] = False      # labelling must not cross a grid line either
    H, W = g.shape
    label = np.zeros((H, W), dtype=np.int32)
    islands, k = [], 0
    min_cells = MIN_AREA_MM2 * (px_per_mm / cell) ** 2
    for sy, sx in zip(*np.nonzero(grown)):
        if label[sy, sx]:
            continue
        k += 1
        label[sy, sx] = k
        q, ys, xs = deque([(sy, sx)]), [], []
        while q:
            y, x = q.popleft()
            if g[y, x]:
                ys.append(y)
                xs.append(x)
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < H and 0 <= nx < W and grown[ny, nx] and not label[ny, nx]:
                    label[ny, nx] = k
                    q.append((ny, nx))
        if not ys:
            continue
        bx0, by0, bx1, by1 = min(xs), min(ys), max(xs) + 1, max(ys) + 1
        if (bx1 - bx0) * (by1 - by0) < min_cells:
            continue
        islands.append({"box": [float(bx0 * cell), float(by0 * cell),
                                float(min(bx1 * cell, image.width)),
                                float(min(by1 * cell, image.height))],
                        "ink": len(ys), "label": k})
    return islands, label, cell, reach


def ink_views(image, title_box, scale: float, barriers: bool = True) -> List[list]:
    """View boxes (page pixels) from ink islands; [] when none survive.
    `barriers=False` is the F1 detection, kept for the F1.2 measurement."""
    return [i["box"] for i in _islands(image, title_box, scale, barriers)[0]]


def _inside(b, p) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def fold_satellites(views: List[list], anchors: Sequence) -> List[list]:
    """Drop islands that are not parts: a view holding fewer than
    MIN_PART_ANCHORS balloons, while at least one view holds that many (its
    anchors then go to the nearest remaining view in numbering.py). With no such
    view, keep every view that holds any anchor; with no anchors anywhere,
    leave the views alone."""
    counts = [0] * len(views)
    for a in anchors:
        inside = [i for i, v in enumerate(views) if _inside(v, a)]
        if inside:
            counts[min(inside, key=lambda i: ((views[i][2] - views[i][0]) *
                                              (views[i][3] - views[i][1]), i))] += 1
    parts = [v for v, c in zip(views, counts) if c >= MIN_PART_ANCHORS]
    if parts:
        return parts
    held = [v for v, c in zip(views, counts) if c >= 1]
    return held or list(views)


def detect_views(image, title_box, anchors, scale: float, barriers: bool = True,
                 fold: bool = True) -> Tuple[Optional[list], Optional[str]]:
    """(views, method): method "ink" or "clusters"; (None, None) when neither
    works. Ink is unusable when it yields no view or fewer than half the
    anchors fall inside a view box. `barriers=False, fold=False` reproduce the F1
    detection exactly, for the F1.2 measurement (numbering_check)."""
    try:
        try:
            views = ink_views(image, title_box, scale, barriers)
        except Exception:  # noqa: BLE001 -- any ink failure falls back
            views = []
        if views and (not anchors or 2 * sum(any(_inside(v, a) for v in views)
                                             for a in anchors) >= len(anchors)):
            return (fold_satellites(views, anchors) if fold else views), "ink"
        if anchors:
            views = cluster_views(anchors, scale * 72.0 / 25.4)
            return (fold_satellites(views, anchors) if fold else views), "clusters"
        return None, None
    except Exception:  # noqa: BLE001 -- numbering must never fail a drawing
        return None, None


def parts_by_ink(islands) -> Tuple[List[int], dict]:
    """(parts, host): `parts` are the indices of the islands whose ink is at
    least PART_INK_FRAC of the largest island's; host[k] is the index INTO
    `parts` of island k's part (a satellite: the part nearest its box centre,
    ties by area then index, as numbering._assign). Balloon counts decide
    nothing: detection is incomplete, so a real part can hold one balloon."""
    from app.pipeline.numbering import _area, _dist2
    if not islands:
        return [], {}
    big = max(i["ink"] for i in islands)
    parts = [k for k, i in enumerate(islands) if i["ink"] >= PART_INK_FRAC * big]
    host = {}
    for k, isl in enumerate(islands):
        if k in parts:
            host[k] = parts.index(k)
            continue
        b = isl["box"]
        c = ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
        host[k] = min(range(len(parts)), key=lambda j: (
            _dist2(islands[parts[j]]["box"], c), _area(islands[parts[j]]["box"]), j))
    return parts, host


def _label_near(label, cy: int, cx: int, radius: int, valid) -> Optional[int]:
    """The island label at (cy, cx), else the nearest valid one within
    `radius` cells (Chebyshev rings, ties by the smaller label), else None.
    Labels of islands discarded as specks are not valid."""
    H, W = label.shape

    def ok(y, x):
        return 0 <= y < H and 0 <= x < W and int(label[y, x]) in valid
    if ok(cy, cx):
        return int(label[cy, cx])
    for r in range(1, radius + 1):
        found = [int(label[y, x])
                 for y in range(cy - r, cy + r + 1)
                 for x in ((cx - r, cx + r) if cy - r < y < cy + r else range(cx - r, cx + r + 1))
                 if ok(y, x)]
        if found:
            return min(found)
    return None


def detect_views_v3(image, title_box, anchors, scale: float, stats=None):
    """(views, method, members) for rule views-spiral-v3 (F1.3a design §2).
    Ink path: parts by ink (parts_by_ink), members[i] = the part index of the
    island under anchor i (_label_near), None where no island is near. The
    cluster fallback is v2's exactly, members all None. Never raises: a
    membership failure gives all-None members on the v3 views (v2's box rule),
    a stats failure leaves `stats` unset, and any other failure (None, None, [None] *
    len(anchors)) -- the banded order.

    `stats` (ink path only): islands, islands_satellite_to_part,
    islands_part_to_satellite, and, when membership succeeded,
    members_via_satellite (anchors whose island is a satellite) and
    parts_without_balloons (parts no anchor's membership points at). Both
    count over EVERY anchor passed in -- characteristics plus suggestions --
    so a part holding only suggestions is not balloonless here."""
    none = [None] * len(anchors or ())
    try:
        try:
            islands, label, cell, reach = _islands(image, title_box, scale)
        except Exception:  # noqa: BLE001 -- any ink failure falls back
            islands, label = [], None
        boxes = [i["box"] for i in islands]
        if boxes and (not anchors or 2 * sum(any(_inside(b, a) for b in boxes)
                                             for a in anchors) >= len(anchors)):
            parts, host = parts_by_ink(islands)
            part_of_label = {isl["label"]: host[k] for k, isl in enumerate(islands)}
            part_labels = {islands[k]["label"] for k in parts}
            radius = MEMBER_REACH_X * reach
            # Design §2.6: a membership failure costs the rows their part
            # (v2's box rule on v3's views), not the drawing its views.
            try:
                members, via_sat = [], 0
                for a in anchors:
                    lab = _label_near(label, int(a[1] // cell), int(a[0] // cell),
                                      radius, part_of_label)
                    members.append(None if lab is None else part_of_label[lab])
                    via_sat += lab is not None and lab not in part_labels
            except Exception:  # noqa: BLE001 -- membership is optional
                members, via_sat = list(none), None
            if stats is not None:
                # Instrumentation only: a failure here leaves stats unset and
                # must not lose the views it would have described.
                try:
                    v2 = fold_satellites(boxes, anchors)
                    was = [any(b is x for x in v2) for b in boxes]
                    now = [k in parts for k in range(len(boxes))]
                    got = dict(islands=len(boxes),
                               islands_satellite_to_part=sum(n and not w for w, n in zip(was, now)),
                               islands_part_to_satellite=sum(w and not n for w, n in zip(was, now)))
                    if via_sat is not None:
                        got["members_via_satellite"] = via_sat
                        # v2's fold_satellites dropped a balloonless island;
                        # v3 keeps it as a view that enters view ranking.
                        got["parts_without_balloons"] = sum(
                            j not in members for j in range(len(parts)))
                    stats.update(got)
                except Exception:  # noqa: BLE001 -- stats never cost the views
                    pass
            return [boxes[k] for k in parts], "ink", members
        if anchors:
            views = cluster_views(anchors, scale * 72.0 / 25.4)
            return fold_satellites(views, anchors), "clusters", none
        return None, None, none
    except Exception:  # noqa: BLE001 -- numbering must never fail a drawing
        return None, None, none


MAX_OUTLINE_VERTICES = 64   # F1.3b: the stored outline's size cap (fixed by the registration)

# A step from corner c in direction d runs along one cell edge; these are the
# (right, left) cells of that edge as offsets from c, with y pointing down.
_SIDES = {(1, 0): ((0, 0), (0, -1)), (0, 1): ((-1, 0), (0, 0)),
          (-1, 0): ((-1, -1), (-1, 0)), (0, -1): ((0, -1), (-1, -1))}
_LEFT = {(1, 0): (0, -1), (0, -1): (-1, 0), (-1, 0): (0, 1), (0, 1): (1, 0)}
_RIGHT = {v: k for k, v in _LEFT.items()}


def _trace_outer(mask) -> List[tuple]:
    """The outer boundary of the region holding `mask`'s raster-first True
    cell, as cell-CORNER points (x, y): clockwise on screen, from that cell's
    top-left corner, one point per change of direction. The walk starts on
    the outer edge and keeps the region on its right, so holes (the inside of
    an outlined part) are never visited."""
    import numpy as np
    H, W = mask.shape
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return []

    def filled(x, y):
        return 0 <= y < H and 0 <= x < W and bool(mask[y, x])

    def boundary(c, d):
        (rx, ry), (lx, ly) = _SIDES[d]
        return filled(c[0] + rx, c[1] + ry) and not filled(c[0] + lx, c[1] + ly)
    start = (int(xs[0]), int(ys[0]))
    c, d, pts = start, (1, 0), [start]
    for _ in range(4 * (H + 1) * (W + 1)):     # a bound, never reached on a closed walk
        c = (c[0] + d[0], c[1] + d[1])
        nd = next((n for n in (_LEFT[d], d, _RIGHT[d]) if boundary(c, n)), None)
        if nd is None or (c == start and nd == (1, 0)):
            break
        if nd != d:
            pts.append(c)
        d = nd
    return pts


def _dp(chain, eps2: float) -> list:
    """Douglas-Peucker on an open chain, iterative (a staircase boundary has
    thousands of corners: recursion would hit Python's limit)."""
    from app.pipeline.numbering import _seg_d2
    keep = [False] * len(chain)
    keep[0] = keep[-1] = True
    stack = [(0, len(chain) - 1)]
    while stack:
        lo, hi = stack.pop()
        k, best = None, eps2
        for i in range(lo + 1, hi):
            dd = _seg_d2(chain[i], chain[lo], chain[hi])
            if dd > best:
                k, best = i, dd
        if k is not None:
            keep[k] = True
            stack += [(lo, k), (k, hi)]
    return [p for p, f in zip(chain, keep) if f]


def _simplify_closed(pts, eps: float) -> list:
    """A closed ring simplified: split at vertex 0 and the vertex farthest
    from it, Douglas-Peucker on both halves."""
    if len(pts) <= 3:
        return list(pts)
    far = max(range(len(pts)), key=lambda i: ((pts[i][0] - pts[0][0]) ** 2
                                              + (pts[i][1] - pts[0][1]) ** 2, -i))
    ring = list(pts) + [pts[0]]
    a, b = _dp(ring[:far + 1], eps * eps), _dp(ring[far:], eps * eps)
    return a[:-1] + b[:-1]


def _outline_of(mask, cell: int, image) -> Optional[list]:
    pts = _trace_outer(mask)
    px = [[min(x * cell, image.width), min(y * cell, image.height)] for x, y in pts]
    eps = float(cell)
    poly = _simplify_closed(px, eps)
    while len(poly) > MAX_OUTLINE_VERTICES:
        eps *= 2
        poly = _simplify_closed(px, eps)
    if len(poly) < 3:
        return None
    s = min(range(len(poly)), key=lambda i: (poly[i][0] + poly[i][1], poly[i][1], i))
    return [[int(x), int(y)] for x, y in poly[s:] + poly[:s]]


def view_outlines(image, title_box, views, scale: float):
    """Per view, aligned with `views`: the outer boundary of its ink island
    (the part plus its dimension lines and text, which the GAP_MM dilation
    joins) in page pixels -- whole pixels, clockwise, from its top-left-most
    vertex, at most MAX_OUTLINE_VERTICES -- or None for a view no island has
    (a cluster view) or on any failure. None when there are no views. F1.3b
    orders a view's balloons along it. Never raises."""
    if not views:
        return None
    try:
        islands, label, cell, _ = _islands(image, title_box, scale)
    except Exception:  # noqa: BLE001 -- no outline is v2's hull layers, not a failure
        return [None] * len(views)
    by_box = {tuple(i["box"]): i["label"] for i in islands}
    out = []
    for v in views:
        try:
            k = by_box.get(tuple(float(c) for c in v))
            out.append(None if k is None or label is None
                       else _outline_of(label == k, cell, image))
        except Exception:  # noqa: BLE001 -- one bad view never costs the others
            out.append(None)
    return out
