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


def _strip_frame(g, cells_per_mm: float) -> None:
    H, W = g.shape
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
        g[:max(top) + 1, :] = False
    if bot:
        g[min(bot):, :] = False
    if left:
        g[:, :max(left) + 1] = False
    if right:
        g[:, min(right):] = False


def _dilate(g, r: int):
    import numpy as np
    H, W = g.shape
    s = np.pad(g.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    y0 = np.clip(np.arange(H) - r, 0, H)[:, None]
    y1 = np.clip(np.arange(H) + r + 1, 0, H)[:, None]
    x0 = np.clip(np.arange(W) - r, 0, W)[None, :]
    x1 = np.clip(np.arange(W) + r + 1, 0, W)[None, :]
    return (s[y1, x1] - s[y0, x1] - s[y1, x0] + s[y0, x0]) > 0


def ink_views(image, title_box, scale: float) -> List[list]:
    """View boxes (page pixels) from ink islands; [] when none survive."""
    import numpy as np
    px_per_mm = scale * 72.0 / 25.4
    cell = max(1, int(round(px_per_mm)))
    g = _cells(image, cell)
    _strip_frame(g, px_per_mm / cell)
    if title_box is not None:
        p = TITLE_PAD_MM * px_per_mm
        x0, y0 = int(max(0, title_box[0] - p) // cell), int(max(0, title_box[1] - p) // cell)
        x1, y1 = int((title_box[2] + p) // cell) + 1, int((title_box[3] + p) // cell) + 1
        g[y0:y1, x0:x1] = False
    if g.mean() > MAX_INK_FRAC:
        return []
    grown = _dilate(g, max(1, int(round(GAP_MM * px_per_mm / cell))))
    H, W = g.shape
    label = np.zeros((H, W), dtype=np.int32)
    views, k = [], 0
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
        views.append([float(bx0 * cell), float(by0 * cell),
                      float(min(bx1 * cell, image.width)), float(min(by1 * cell, image.height))])
    return views


def _inside(b, p) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def detect_views(image, title_box, anchors, scale: float) -> Tuple[Optional[list], Optional[str]]:
    """(views, method): method "ink" or "clusters"; (None, None) when neither
    works. Ink is unusable when it yields no view or fewer than half the
    anchors fall inside a view box."""
    try:
        try:
            views = ink_views(image, title_box, scale)
        except Exception:  # noqa: BLE001 -- any ink failure falls back
            views = []
        if views and (not anchors or 2 * sum(any(_inside(v, a) for v in views)
                                             for a in anchors) >= len(anchors)):
            return views, "ink"
        if anchors:
            return cluster_views(anchors, scale * 72.0 / 25.4), "clusters"
        return None, None
    except Exception:  # noqa: BLE001 -- numbering must never fail a drawing
        return None, None
