"""Number detected characteristics in reading order and position their balloons.

Pure functions over Characteristic lists: numbering sorts top-to-bottom in
horizontal bands then left-to-right; placement offsets a balloon marker from the
callout into nearby space (the human fixes overlaps by dragging in review).
"""
import math
from typing import Optional

from app.pipeline.balloon_style import style_for_page
from app.pipeline.leaders import (LeaderGuard, leader_segment, segment_hits_circle,
                                  segments_cross)
from app.pipeline.ring import PLACEMENT, RING_GAP_PT

# Clear space the export leaves between a leader's end and its callout (pt).
# MUST equal ballooned_pdf._MARGIN (tests/test_leaders.py pins it): the guard
# checks the leader the export draws, and a different margin would check a
# different line. Not imported, so placement stays free of PyMuPDF.
_LEADER_MARGIN_PT = 2.5

# The modes whose spots pass a leaders.LeaderGuard: ring-v2 (F3.1) and ring-v3
# (F3.2, docs/plans/2026-12-13-f3.2-off-ink-design.md), whose guard treats
# overlapping callouts as one cluster for their own leader.
_GUARDED = ("ring-v2", "ring-v3")

# ring-v3's stretched reach (F3.2 design §2.2): where no clean leader within
# reach_pt (120) finds whitespace, the leader may grow to this before the
# bubble gives up its leader checks, and only past it to ink.
_STRETCH_REACH_PT = 240.0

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


def _find_whitespace(box, ink, r, boxes, placed, own_box, margin, lead_px, max_reach,
                     accept=None):
    """The best balloon centre in blank space near `box`, or None.

    The circle (radius r, already padded by the caller) must contain no ink, sit
    on the page, and clear other callouts and balloons. Among those, the cost is
    leader length plus a heavy charge per ink cell the leader crosses, so a
    nearer spot wins unless its leader would cut through the drawing - then a
    longer leader to a cleaner spot does.

    `accept`, a predicate on (x, y), is ring-v2's leader guard (F3.1): a blank
    spot it refuses is skipped and the ray walks on, since a little farther out
    the leader may clear what blocked it. None = every blank spot, exactly the
    pre-F3.1 search."""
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
                if accept is not None and not accept((x, y)):
                    dist += step            # blank but its leader is not clean
                    continue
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
                   outlines=None, placement: str = "ring", stats: Optional[dict] = None,
                   prior=None):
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
    `placement="nearest"`, or ring-v1 with no views or outlines, placement is
    exactly what it was before F3 (ring-v2 still guards every spot: unoutlined
    views, title rows, cluster-fallback drawings and the tray included);
    `placement="ring-v1"` is exactly F3 as measured.

    ring-v2 (F3.1, docs/plans/2026-12-12-f3.1-clean-leaders-design.md §2; what
    `placement="ring"` means since then): ring-v1 let leaders cross and run over
    values, because no spot was checked against the leaders already placed. Now
    every spot, the ring walk's and the nearest search's, must also pass a
    `leaders.LeaderGuard`: its leader (as the export draws it) meets no other
    callout grown by the export's margin and no placed bubble, properly crosses
    no placed leader, and is at most `reach_pt` long measured from the callout;
    and no placed leader runs through its circle. Ring balloons go first, then
    the rest in number order. Where nothing passes, the last resort is `_hug`,
    right beside its own callout (line work allowed), counted in `stats` as
    `forced` with the row ids in `forced_ids`. `prior` rows (the confirmed
    balloons, when the tray is placed after them) seed the guard and the placed
    bubbles AND callouts, so a tray leader never crosses or covers a delivered
    one and a tray bubble never sits on a delivered value. Every mode reports
    `forced` / `forced_ids`; they stay 0 / [] outside ring-v2 and ring-v3. A hug also avoids
    sitting on a placed leader where any spot allows it. They OVERLAP
    `ring_fallback`: a ring row that falls back and is then hugged counts in
    both, so never add the two together.

    Never fatal (F3.1 design §2.6): if anything in the ring-v2 checks raises,
    every row is placed again from scratch by ring-v1, and `stats["v2_failed"]`
    is 1 (0 otherwise).

    ring-v3 (F3.2, docs/plans/2026-12-13-f3.2-off-ink-design.md §2; what
    `placement="ring"` means since then): ring-v2 with two changes. Its guard
    treats callouts overlapping the row's own as one cluster for its leader
    (`leaders.leader_meets_obstacle`), and where no clean spot exists within
    `reach_pt` the bubble still goes on whitespace (`_off_ink_resort`):
    a guarded search to 240 pt (`stretched`), else the nearest blank spot with
    the leader checks dropped (`forced`), else, with no blank spot within
    240 pt, ring-v2's hug (`forced`, and `forced_on_ink` with ids in
    `forced_on_ink_ids` when the hugged bubble's padded circle holds ink). `stretched` and `forced` exclude each other. If
    ring-v3 raises, the drawing is placed again by ring-v2 (and, should that
    raise too, by ring-v1 as above) and `stats["v3_failed"]` is 1. Every mode
    reports these keys, 0 / [] where they do not apply."""
    mode = PLACEMENT if placement == "ring" else placement
    if mode not in ("nearest", "ring-v1", "ring-v2", "ring-v3"):
        raise ValueError(f"unknown placement {placement!r}")
    kw = dict(dpi=dpi, gap_pt=gap_pt, margin=margin, offset=offset, ink=ink,
              reach_pt=reach_pt, clearance_pt=clearance_pt, short_side_pt=short_side_pt,
              views=views, title_box=title_box, outlines=outlines, stats=stats)
    if mode not in _GUARDED:
        return _place(chars, mode, prior=None, **kw)
    if mode == "ring-v3":
        try:
            return _place(chars, mode, prior=prior, **kw)
        except Exception:  # noqa: BLE001 -- placement must never fail a drawing
            # One step back, to the rule F3.1 measured: ring-v1 would bring
            # back the crossings and leaders over values ring-v2 removed.
            for c in chars:
                c.balloon_xy = None
            _place_v2(chars, prior, kw)
            if stats is not None:
                stats["v3_failed"] = 1
            return chars
    return _place_v2(chars, prior, kw)


def _place_v2(chars, prior, kw):
    """ring-v2, never fatal: F3.1 design §2.6, unchanged."""
    stats = kw["stats"]
    try:
        return _place(chars, "ring-v2", prior=prior, **kw)
    except Exception:  # noqa: BLE001 -- placement must never fail a drawing
        # Half a ring-v2 pass is neither rule; start over by the measured one.
        for c in chars:
            c.balloon_xy = None
        _place(chars, "ring-v1", prior=None, **kw)
        if stats is not None:
            stats["v2_failed"] = 1
        return chars


def _place(chars, mode, dpi, gap_pt, margin, offset, ink, reach_pt, clearance_pt,
           short_side_pt, views, title_box, outlines, stats, prior):
    """place_balloons' body for one validated `mode`; may raise in ring-v2/ring-v3."""
    gap = offset if offset is not None else int(round(gap_pt * dpi / 72.0))
    # The marker is drawn with balloon_style's radius for this page, so its
    # footprint in image space scales with the render dpi exactly as the gap
    # does, and with the sheet exactly as the drawn circle does.
    r = style_for_page(short_side_pt).radius_pt * dpi / 72.0
    boxes = [c.target_region for c in chars if c.target_region]
    placed = []
    pad = r + clearance_pt * dpi / 72.0
    ring_spots = {}
    guard = None
    if mode in _GUARDED and ink is not None:
        # Every spot from here on must pass the guard (F3.1 §2.2). Earlier
        # rows (the confirmed ones, for the tray pass) seed it, so tray
        # leaders never cross or cover a delivered one. Without an ink map
        # (the manual-read endpoint places one row) there is no search for the
        # guard to restrict and no page to keep a hug on, so placement stays
        # the fixed offset it always was.
        # Their callouts join `boxes` too, so no tray BUBBLE sits on a
        # delivered value either (`_is_clear` compares by identity, so a
        # prior box is never mistaken for the row's own).
        prior = [p for p in (prior or []) if p.balloon_xy is not None and p.target_region]
        boxes = boxes + [p.target_region for p in prior]
        guard = LeaderGuard(boxes, r, _LEADER_MARGIN_PT * dpi / 72.0, reach_pt * dpi / 72.0,
                            cluster=(mode == "ring-v3"))
        for p in prior:
            guard.add(p.balloon_xy, p.target_region)
            placed.append(tuple(p.balloon_xy))
    if stats is not None:
        stats.update(ring_bubbles=0, ring_fallback=0, radius_px=r, forced=0, forced_ids=[],
                     v2_failed=0, v3_failed=0, stretched=0, forced_on_ink=0,
                     forced_on_ink_ids=[])
    if mode in ("ring-v1",) + _GUARDED and ink is not None and views and outlines:
        try:
            ring_spots, ring_guard = _ring_pass(
                chars, views, title_box, outlines, ink, pad,
                gap_px=RING_GAP_PT * dpi / 72.0,
                clearance_px=clearance_pt * dpi / 72.0,
                reach=reach_pt * dpi / 72.0,
                boxes=boxes, margin=margin, stats=stats, guard=guard,
                placed=list(placed))
            guard = ring_guard
        except Exception:  # noqa: BLE001 -- placement must never fail a drawing
            # _ring_pass catches each view's failure itself; this is for the
            # view assignment before it, which leaves no view a ring (and the
            # guard as it was before the pass).
            ring_spots = {}
            if stats is not None:
                stats.update(ring_bubbles=0, ring_fallback=0)
    placed.extend(ring_spots.values())
    for c in chars:
        if id(c) in ring_spots:
            c.balloon_xy = ring_spots[id(c)]
            continue
        if ink is not None:
            # own= binds this row's box per lambda; guard is read when called,
            # which is immediately, inside this iteration.
            spot = _find_whitespace(
                c.target_region, ink, r + clearance_pt * dpi / 72.0, boxes, placed,
                c.target_region, margin, lead_px=gap_pt * 0.5 * dpi / 72.0,
                max_reach=reach_pt * dpi / 72.0,
                accept=(None if guard is None
                        else (lambda xy, own=c.target_region: guard.ok(xy, own))))
            if spot is not None:
                c.balloon_xy = spot
                placed.append(spot)
                if guard is not None:
                    guard.add(spot, c.target_region)
                continue
        if guard is not None and mode == "ring-v3":
            spot, kind = _off_ink_resort(c.target_region, ink, r, pad, boxes, placed, margin,
                                         lead_px=gap_pt * 0.5 * dpi / 72.0,
                                         far=_STRETCH_REACH_PT * dpi / 72.0, guard=guard)
            c.balloon_xy = spot
            placed.append(spot)
            guard.add(spot, c.target_region)
            if stats is not None:
                if kind == "stretched":
                    stats["stretched"] += 1
                else:
                    stats["forced"] += 1
                    stats["forced_ids"].append(c.id)
                    # A hug can land on whitespace the ray search's coarse
                    # sampling missed; the count says what is on the page.
                    if kind == "hug" and ink.ink_in((spot[0] - pad, spot[1] - pad,
                                                     spot[0] + pad, spot[1] + pad)) > 0:
                        stats["forced_on_ink"] += 1
                        stats["forced_on_ink_ids"].append(c.id)
            continue
        if guard is not None:
            # Last resort (operator, 2026-12-12): right beside its own callout,
            # line work allowed; counted, and its tiny leader exempt from the
            # checks, but added to the guard so later leaders avoid it.
            spot = _hug(c.target_region, r, pad, gap_pt * 0.5 * dpi / 72.0, boxes, placed,
                        ink, margin, guard)
            c.balloon_xy = spot
            placed.append(spot)
            guard.add(spot, c.target_region)
            if stats is not None:
                stats["forced"] += 1
                stats["forced_ids"].append(c.id)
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


def _off_ink_resort(box, ink, r, pad, boxes, placed, margin, lead_px, far, guard):
    """(spot, kind): ring-v3's last resort once the normal guarded search has
    found nothing (F3.2 design §2.2). The operator reversed ring-v2's hug on
    line work ("the balloons must be placed over whitespace so that the
    numbers are readable"), so the bubble's readability now outranks its
    leader's cleanliness, in this order:

      "stretched": the same guarded search out to `far` (240 pt): a longer
                   leader is the first thing to give; crossings and leaders
                   over values stay forbidden.
      "blank":     the nearest blank spot within `far` with the leader
                   checks dropped (counted forced: the number is readable,
                   its leader may cross or cover). Preferred, in order: a
                   spot no placed leader runs through AND whose own leader
                   crosses none; one no placed leader runs through (as
                   `_hug` prefers, so an earlier clean leader does not end
                   up over this bubble); any blank spot.
      "hug":       only when the search finds no blank spot within `far`:
                   ring-v2's `_hug` (counted forced, and forced_on_ink when
                   its padded circle actually holds ink)."""
    spot = _find_whitespace(box, ink, pad, boxes, placed, box, margin, lead_px=lead_px,
                            max_reach=far, accept=lambda xy: guard.ok(xy, box, reach=far))
    if spot is not None:
        return spot, "stretched"
    def no_leader_through(xy):
        return not any(segment_hits_circle(p, q, xy, r) for p, q in guard.leaders)

    def crosses_none(xy):
        # Review M3: an unchecked leader that crosses a placed one sends the
        # eye down the wrong line; a blank spot without that wins first.
        seg = leader_segment(xy, box, guard.r, guard.m)
        return seg is None or not any(segments_cross(seg[0], seg[1], p, q)
                                      for p, q in guard.leaders)

    for accept in (lambda xy: no_leader_through(xy) and crosses_none(xy),
                   no_leader_through, None):
        spot = _find_whitespace(box, ink, pad, boxes, placed, box, margin, lead_px=lead_px,
                                max_reach=far, accept=accept)
        if spot is not None:
            return spot, "blank"
    return _hug(box, r, pad, lead_px, boxes, placed, ink, margin, guard), "hug"


def _hug(box, r, pad, lead_px, boxes, placed, ink, margin, guard=None):
    """The ring-v2 last resort: eight spots just outside the callout at the
    shortest leader, up-left first (the historical corner). Ranked: the first
    whose bubble clears every other callout and bubble AND has no placed
    leader running through it (`guard`, may be None); else the first clear of
    boxes and bubbles; else the first. A hug is exempt from the leader checks
    itself, but sitting on an earlier clean leader would turn that leader into
    a counted one over a bubble. It never fails, so a balloon is never lost
    however crowded the page is.

    Only spots whose marker stays on the page (`margin` in, as the fixed-offset
    fallback clamps) are candidates: a balloon off the sheet is not drawn at
    all, which is worse than one that overlaps. A callout in a corner tight
    enough to leave none gets the first spot clamped onto the page."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    d, k = r + lead_px, (r + lead_px) * 0.7071
    spots = [(x0 - k, y0 - k), (cx, y0 - d), (x1 + k, y0 - k), (x1 + d, cy),
             (x1 + k, y1 + k), (cx, y1 + d), (x0 - k, y1 + k), (x0 - d, cy)]
    on_page = [s for s in spots
               if ink.inside_page((s[0] - r, s[1] - r, s[0] + r, s[1] + r), margin)]
    clear = [s for s in on_page if _is_clear(s, pad, boxes, placed, box)]
    if guard is not None:
        for s in clear:
            if not any(segment_hits_circle(p, q, s, r) for p, q in guard.leaders):
                return s
    if clear:
        return clear[0]
    if on_page:
        return on_page[0]
    x, y = spots[0]
    return (min(max(x, margin + r), ink.width - margin - r),
            min(max(y, margin + r), ink.height - margin - r))


def _ring_pass(chars, views, title_box, outlines, ink, pad, gap_px, clearance_px,
               reach, boxes, margin, stats, guard=None, placed=None):
    """({id(c): spot}, guard) for the outer-band balloons of every outlined
    view (F3 design §2): their callouts' outline positions, spread in number
    order, pushed outward; a blocked spot is nudged outward by pad/2 steps
    within `reach` of the outline, else that balloon is left to today's search
    and counted. Views are assigned exactly as numbering assigns them.

    `guard` (ring-v2) is checked on every spot as well; each view works on a
    copy and only a view that succeeds commits it, so the returned guard holds
    exactly the ring bubbles placed. `placed`, bubbles already on the page (the
    `prior` rows), must be avoided too; ring-v1 passes none."""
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
    spots, placed = {}, list(placed or [])
    for v, members in groups.items():
        poly = outlines[v] if isinstance(outlines, (list, tuple)) and v < len(outlines) else None
        if not numbering._outline_ok(poly):
            continue
        # Never fatal PER VIEW (design §2.6): a view whose ring fails leaves
        # its balloons to today's placement, and nothing of it is committed
        # (spots, placed or stats), so the other views keep their ring and the
        # counts still say what was placed.
        trial = guard.copy() if guard is not None else None
        try:
            found = _ring_view(members, poly, usable, ink, pad, gap_px,
                               clearance_px, reach, boxes, margin, placed, trial)
        except Exception:  # noqa: BLE001 -- placement must never fail a drawing
            continue
        guard = trial
        for c, hit in found:
            if hit is not None:
                spots[id(c)] = hit
                placed.append(hit)
            if stats is not None:
                stats["ring_bubbles" if hit is not None else "ring_fallback"] += 1
    return spots, guard


def _ring_view(members, poly, usable, ink, pad, gap_px, clearance_px, reach,
               boxes, margin, placed, guard=None):
    """[(c, spot or None)] for one view's outer band, in number order. Reads
    `placed` (earlier views' ring bubbles) and never mutates it, so a raise
    half-way leaves the caller's state untouched. `guard`, if given, is the
    caller's trial copy: every hit must pass it and is added to it.

    The walk's stopping rule stays the distance from the ring's base point
    (`reach`); under ring-v2 the leader's own reach, from the callout, is the
    guard's to judge."""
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
                    and _is_clear((x, y), pad, boxes, placed, c.target_region) \
                    and (guard is None or guard.ok((x, y), c.target_region)):
                hit = (x, y)
                break
            k += 1
        if hit is not None:
            placed.append(hit)
            if guard is not None:
                guard.add(hit, c.target_region)
        found.append((c, hit))
    return found
