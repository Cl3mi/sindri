"""Ruled tables on a drawing (B3b, docs/plans/2026-12-07-b3b-table-drop-registration.md).

Only the title block is masked before detection, so any other ruled table --
a parts or material list, a revision table -- is read cell by cell as if it
held callouts, and the client crossed those balloons out. A table here is a
connected grid of edge-sharing cells with enough rows and columns that no
GD&T frame (one row of cells) or pair of stacked frames qualifies.

Never raises: a failure yields no tables, i.e. no balloon is dropped."""
import sys
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

Box = Tuple[int, int, int, int]
EDGE_TOL = 4          # px: shared edges of a ruled grid line up to the stroke
MIN_CELLS = 6
MIN_ROWS = 3
MIN_COLS = 2


def _neighbours(a: Box, b: Box) -> bool:
    t = EDGE_TOL
    same_row = abs(a[1] - b[1]) <= t and abs(a[3] - b[3]) <= t
    side = abs(a[2] - b[0]) <= t or abs(b[2] - a[0]) <= t
    same_col = abs(a[0] - b[0]) <= t and abs(a[2] - b[2]) <= t
    stacked = abs(a[3] - b[1]) <= t or abs(b[3] - a[1]) <= t
    return (same_row and side) or (same_col and stacked)


def _distinct(values: Sequence[int]) -> int:
    out: List[int] = []
    for v in sorted(values):
        if not out or v - out[-1] > EDGE_TOL:
            out.append(v)
    return len(out)


def _groups(cells: List[Box]) -> List[List[Box]]:
    parent = list(range(len(cells)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(cells)):
        for j in range(i + 1, len(cells)):
            if _neighbours(cells[i], cells[j]):
                parent[find(i)] = find(j)
    groups: dict = {}
    for i, c in enumerate(cells):
        groups.setdefault(find(i), []).append(c)
    return list(groups.values())


def table_regions(image: Image.Image, min_side: int = 12,
                  max_area_frac: float = 0.05) -> List[Box]:
    """The regions, [] on any failure: what table_check priced with, where a
    failure simply drops nothing. Never STORE this result -- a failure would
    read as "measured, no table"; use table_regions_or_none for that."""
    out = table_regions_or_none(image, min_side, max_area_frac)
    return [] if out is None else out


def table_regions_or_none(image: Image.Image, min_side: int = 12,
                          max_area_frac: float = 0.05) -> Optional[List[Box]]:
    """The regions, or None when finding them failed (not measured), so a
    stored dump can tell a CV failure from a page without tables."""
    try:
        from app.pipeline.boxes import _find_rectangles
        gray = np.array(image.convert("L"))
        cells = _find_rectangles(gray, min_side, max_area_frac)
        out = []
        for g in _groups(cells):
            if (len(g) >= MIN_CELLS and _distinct([c[1] for c in g]) >= MIN_ROWS
                    and _distinct([c[0] for c in g]) >= MIN_COLS):
                out.append((min(c[0] for c in g), min(c[1] for c in g),
                            max(c[2] for c in g), max(c[3] for c in g)))
        return sorted(out)
    except Exception as e:                       # never fatal, as boxes.py
        print(f"[sindri.tables] table detection failed: {type(e).__name__}",
              file=sys.stderr, flush=True)
        return None


def in_table(box, regions: Sequence[Box]) -> bool:
    """Is the box's CENTRE inside a table region?"""
    cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
    return any(r[0] <= cx <= r[2] and r[1] <= cy <= r[3] for r in regions)


def table_drop(c, regions: Sequence[Box]) -> bool:
    """The B3b rule: a row inside a table goes to the tray, except material /
    coating / weight (the client wants them "99% of the time", wherever they
    are printed -- the same test as the shipped material_core flag) and GD&T."""
    from app.pipeline.policy_rules import FLAG_RULES
    if c.target_region is None or c.kind == "gdt":
        return False
    return in_table(c.target_region, regions) and not FLAG_RULES["material_core"](c)


# Shipped 2026-12-13 as drop stage 4 (docs/plans/2026-12-07-b3b-table-drop-result.md
# §3): it passed its registration (train selected, test passes, dev not
# exercised) and the client asked for it outright. Recorded in RunConfig.extra
# and the review header under "table_drop", so a run with the stage never
# looks like one without it. None switches the stage off (regions are still
# measured and stored).
TABLE_DROP = "b3b-v1"
ACTIVE_TABLE_DROP: Optional[str] = TABLE_DROP

# Plain language, like policy_rules.DROP_REASONS: the tray tooltip says WHY the
# row is not ballooned, where the generic "low confidence" would be false.
TABLE_REASON = "inside a table — tables are not ballooned; confirm to add"


def move_table_rows(kept, suggestions, regions: Sequence[Box]):
    """(kept, suggestions, n_moved): drop stage 4. Every CONFIRMED row that
    `table_drop` fires on goes to the tray the way a stage 2+ drop does
    (suggested, pos 0, its reason appended), so it is never deleted and never
    exported unconfirmed. Existing suggestions are left as they are: they are
    already not ballooned, and a second reason would misdescribe why."""
    stay, moved = [], []
    for c in kept:
        (moved if table_drop(c, regions) else stay).append(c)
    for c in moved:
        c.suggested = True
        c.pos = 0
        c.review_reasons = [*c.review_reasons, TABLE_REASON]
    return stay, [*suggestions, *moved], len(moved)
