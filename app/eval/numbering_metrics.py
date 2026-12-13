"""Numbering-order metrics for F1 (docs/plans/2026-11-29-f1-numbering-design.md §6),
and placed-bubble metrics for F3 (docs/plans/2026-12-07-f3-ring-placement-design.md §4)
and F3.1 (docs/plans/2026-12-12-f3.1-clean-leaders-design.md: leaders over values,
far leaders, forced rows boxed in by overlapping callouts) and F3.2
(docs/plans/2026-12-13-f3.2-off-ink-design.md §3: the cluster exemption).
Counts only: the inputs are positions, the outputs numbers."""
import math
from typing import Sequence, Tuple


def jump_stats(points: Sequence[Tuple[float, float]], diagonal: float,
               frac: float = 0.15) -> dict:
    """`points` in numbering order. A long jump is a consecutive pair more
    than `frac` of the sheet diagonal apart; `path` sums every step."""
    steps = [math.dist(a, b) for a, b in zip(points, points[1:])]
    return {"n": len(points), "long_jumps": sum(d > frac * diagonal for d in steps),
            "path": round(sum(steps), 3)}


def rank_stats(points: Sequence[Tuple[float, float]], hard: int = 5) -> dict:
    """`points` in numbering order. For each step n -> n+1 the rank is how many
    OTHER balloons are strictly closer to n than n+1 is: how many a reviewer's
    eye passes over to find the next number. A long-jump count cannot see this
    (a short step across a dense cluster is cheap in jumps, dear in search).
    `hard_steps` counts ranks >= `hard`; p90 is nearest-rank. `rank_sum` is the
    raw total, so a caller can pool many drawings without averaging rounded
    means."""
    ranks = []
    for k in range(len(points) - 1):
        d = math.dist(points[k], points[k + 1])
        ranks.append(sum(1 for j, q in enumerate(points)
                         if j != k and j != k + 1 and math.dist(points[k], q) < d))
    if not ranks:
        return {"steps": 0, "rank_sum": 0, "rank_mean": None, "rank_p90": None, "hard_steps": 0}
    ordered = sorted(ranks)
    return {"steps": len(ranks), "rank_sum": sum(ranks),
            "rank_mean": round(sum(ranks) / len(ranks), 3),
            "rank_p90": ordered[math.ceil(0.9 * len(ordered)) - 1],
            "hard_steps": sum(r >= hard for r in ranks)}


def closes_on_start(points, views, outlines, title_box, min_n: int = 6, k: int = 3,
                    frac: float = 0.10) -> dict:
    """{"views", "closes"} for F1.3b (design §4): among views with an outline,
    >= min_n balloons and >= 2 depth bands (geometry, so the same views for
    every order), how many END within frac x the outline's larger side of one
    of their first k balloons -- the operator's "jumps back to the start".
    `points` is one order's sequence of anchor points. Views are assigned and
    bands peeled by numbering's own helpers, so "a view" and "a band" mean
    exactly what they mean to the rule being measured."""
    from app.pipeline import numbering
    eligible = closes = 0
    if not views or not isinstance(outlines, (list, tuple)):
        return {"views": 0, "closes": 0}
    seqs = {}
    for p in points:
        # Title-block rows are never numbered by a view.
        if title_box and numbering._contains(title_box, p):
            continue
        seqs.setdefault(numbering._assign(p, views), []).append(p)
    for v, seq in seqs.items():
        ol = outlines[v] if v < len(outlines) else None
        if not numbering._outline_ok(ol) or len(seq) < min_n:
            continue
        bands, _, _ = numbering._outline_bands(list(range(len(seq))), seq, ol)
        # A single ring has nowhere inward to go: the operator accepted those.
        if len(bands) < 2:
            continue
        eligible += 1
        xs, ys = [q[0] for q in ol], [q[1] for q in ol]
        r = frac * max(max(xs) - min(xs), max(ys) - min(ys))
        last = seq[-1]
        if any((last[0] - q[0]) ** 2 + (last[1] - q[1]) ** 2 <= r * r for q in seq[:k]):
            closes += 1
    return {"views": eligible, "closes": closes}


def _leaders(rows):
    """(bubble centre, callout centre) per row that has both: the leader the
    export draws. A row without either has no leader to cross or measure."""
    out = []
    for r in rows:
        if r.balloon_xy is None or not r.target_region:
            continue
        x0, y0, x1, y1 = r.target_region
        out.append(((float(r.balloon_xy[0]), float(r.balloon_xy[1])),
                    ((x0 + x1) / 2.0, (y0 + y1) / 2.0)))
    return out


def _orient(a, b, c) -> int:
    """Sign of the turn a -> b -> c: +1, -1, or 0 when collinear."""
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (v > 0) - (v < 0)


def leader_crossings(rows) -> int:
    """Pairs of leaders (bubble -> callout centre) that PROPERLY cross: each
    segment's endpoints lie strictly on opposite sides of the other's line.
    A shared endpoint, a T-touch or two leaders on one line give a zero
    orientation and do not count: they do not send the eye down the wrong
    leader, and counting them would credit any placement that merely spreads
    bubbles apart. Quadratic in rows, which a drawing's few dozen can afford."""
    segs = _leaders(rows)
    n = 0
    for i, (p, q) in enumerate(segs):
        for r, s in segs[i + 1:]:
            if (_orient(p, q, r) * _orient(p, q, s) < 0
                    and _orient(r, s, p) * _orient(r, s, q) < 0):
                n += 1
    return n


def bubbles_on_ink(rows, ink, r: float) -> int:
    """Placed bubbles whose circle's bounding box holds any ink on `ink` (an
    InkMap of the page the rows were placed on). The box is the conservative
    reading: a bubble the client sees touching the drawing counts."""
    return sum(1 for c in rows if c.balloon_xy is not None
               and ink.ink_in((c.balloon_xy[0] - r, c.balloon_xy[1] - r,
                               c.balloon_xy[0] + r, c.balloon_xy[1] + r)) > 0)


def leader_ink(rows, ink) -> int:
    """Leaders (bubble centre -> callout centre) whose path meets ink on `ink`,
    counted once each however many cells they cross. The callout's own box,
    grown by two cells, is skipped exactly as `place._find_whitespace` skips
    it: a leader must reach its own value's glyphs. A DIAGNOSTIC for the
    client's "leaders over line work", not a keep term: ring leaders ignore
    ink by design (§2.5), and this says how often that shows."""
    n = 0
    for r in rows:
        if r.balloon_xy is None or not r.target_region:
            continue
        x0, y0, x1, y1 = r.target_region
        g = 2 * ink.f
        if ink.segment_ink((float(r.balloon_xy[0]), float(r.balloon_xy[1])),
                           ((x0 + x1) / 2.0, (y0 + y1) / 2.0),
                           skip_box=(x0 - g, y0 - g, x1 + g, y1 + g)) > 0:
            n += 1
    return n


def leader_stats(rows):
    """(total_px, n): summed leader length and the number of leaders, so the
    caller can pool the mean over many drawings (and convert px to mm with each
    drawing's own scale) instead of averaging per-drawing means."""
    lengths = [math.dist(b, t) for b, t in _leaders(rows)]
    return sum(lengths), len(lengths)


def _grown(box, m):
    return (box[0] - m, box[1] - m, box[2] + m, box[3] + m)


def _segments(rows, r, margin):
    """(row, segment) for every row whose export leader is visible: the
    renderer's own arithmetic, so a measurement says what the client sees."""
    from app.pipeline.leaders import leader_segment
    out = []
    for row in rows:
        if row.balloon_xy is None or not row.target_region:
            continue
        seg = leader_segment((float(row.balloon_xy[0]), float(row.balloon_xy[1])),
                             row.target_region, r, margin)
        if seg is not None:
            out.append((row, seg))
    return out


def leaders_over_values(rows, r: float, margin: float, skip_ids=(), cluster=False) -> int:
    """Leaders (as the renderer draws them) that meet ANOTHER row's callout box
    grown by `margin`, or another row's bubble circle of radius `r`: the
    client's "leaders running over values" that ring-v2 is built to prevent.
    A leader counts once however many obstacles it meets. Rows in `skip_ids`
    (forced bubbles, which ring-v2 places by its documented last resort)
    own no counted leader, but their boxes and bubbles still obstruct the
    others. `leader_crossings` stays centre-to-centre for comparability with
    F3's run; this one is the stricter, renderer-true count.

    `cluster=True` measures ring-v3 by ring-v3's own definition (F3.2
    design §2.1, §4 term 2): a callout overlapping the leader owner's, met only
    on the leader's final stretch inside that cluster, is not counted, exactly
    as leaders.LeaderGuard(cluster=True) accepts it (the same helper decides).
    Without it a guard-legal leader through an overlap would count. False
    keeps the definition F3.1's run measured nearest and ring-v2 by."""
    return _over(rows, r, margin, skip_ids, bubbles=True, cluster=cluster)


def leaders_over_callouts(rows, r: float, margin: float, skip_ids=(), cluster=False) -> int:
    """`leaders_over_values` counting callout BOXES only: design §4 term 1 as
    registered (the plan widened over_values to bubbles). Same skip and
    `cluster` semantics."""
    return _over(rows, r, margin, skip_ids, bubbles=False, cluster=cluster)


def _ids(ids) -> set:
    """A set of row ids without "": Characteristic.id defaults to "", so a
    blank would otherwise skip (or count as forced) every blank-id row."""
    return {i for i in ids if i}


def _over(rows, r, margin, skip_ids, bubbles, cluster=False) -> int:
    from app.pipeline.leaders import leader_meets_obstacle, segment_hits_box, segment_hits_circle
    skip = _ids(skip_ids)
    n = 0
    for row, (p, q) in _segments(rows, r, margin):
        if row.id in skip:
            continue
        own = tuple(row.target_region)
        if cluster:
            # The guard's own check, so measurement and placement cannot drift.
            others = [o for o in rows if o is not row]
            if leader_meets_obstacle(p, q, own, [o.target_region for o in others
                                                 if o.target_region], margin, cluster=True)                     or (bubbles and any(
                        segment_hits_circle(p, q, (float(o.balloon_xy[0]),
                                                   float(o.balloon_xy[1])), r)
                        for o in others if o.balloon_xy is not None)):
                n += 1
            continue
        for other in rows:
            if other is row:
                continue
            # Mirrors LeaderGuard.ok: another row on the very same box is the
            # same value, not an obstacle.
            if other.target_region and tuple(other.target_region) != own and \
                    segment_hits_box(p, q, _grown(other.target_region, margin)):
                n += 1
                break
            if bubbles and other.balloon_xy is not None and segment_hits_circle(
                    p, q, (float(other.balloon_xy[0]), float(other.balloon_xy[1])), r):
                n += 1
                break
    return n


def far_leaders(rows, r: float, margin: float, reach: float, skip_ids=()) -> int:
    """Leaders longer than `reach`: the price of a clean leader is a longer
    one, and this says how often that price is paid. Rows in `skip_ids` (forced
    bubbles, F3.2's far_leaders_240 of non-forced leaders) are not counted."""
    skip = _ids(skip_ids)
    return sum(1 for row, (p, q) in _segments(rows, r, margin)
               if row.id not in skip and math.dist(p, q) > reach)


def forced_overlapped(rows, margin: float, forced_ids) -> int:
    """Forced rows whose own callout, grown by `margin`, meets another row's
    grown callout. A callout boxed in by overlapping neighbours has no leader
    that avoids a neighbour's value, so ring-v2 must force it; the keep rule
    counts only NON-forced leaders, so this split shows whether a high forced
    rate comes from overlapping detector boxes or from crowding."""
    forced = _ids(forced_ids)
    n = 0
    for row in rows:
        if row.id not in forced or not row.target_region:
            continue
        a = _grown(row.target_region, margin)
        for other in rows:
            if other is row or not other.target_region:
                continue
            b = _grown(other.target_region, margin)
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                n += 1
                break
    return n
