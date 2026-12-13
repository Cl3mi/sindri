"""Leader geometry shared by placement and its measurement (F3.1,
docs/plans/2026-12-12-f3.1-clean-leaders-design.md §2).

The client saw leaders cross each other and run over values; the operator: this
"must be prevented". So placement checks every candidate bubble against the
leader the export will actually DRAW (rim of the bubble to just outside the
callout), using the same arithmetic as ballooned_pdf._leader_segment, in plain
tuples so place.py stays free of PyMuPDF. Units are the caller's (page pixels
in placement)."""
import math


def leader_segment(b, box, radius, margin):
    """((x, y), (x, y)) from the balloon rim to just outside the callout box,
    or None when the balloon is too close for a visible line. Same arithmetic
    as ballooned_pdf._leader_segment (tests/test_leaders.py pins it)."""
    x0, y0, x1, y1 = box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin
    cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
    dx, dy = cx - b[0], cy - b[1]
    dist = (dx * dx + dy * dy) ** 0.5
    if dist == 0:
        return None
    t_enter = 0.0
    for o, d, lo, hi in ((b[0], dx, x0, x1), (b[1], dy, y0, y1)):
        if d == 0:
            if not lo <= o <= hi:
                return None
            continue
        ta, tb = (lo - o) / d, (hi - o) / d
        t_enter = max(t_enter, min(ta, tb))
    if t_enter >= 1.0:
        return None
    start = radius / dist
    if t_enter <= start:
        return None
    return ((b[0] + dx * start, b[1] + dy * start),
            (b[0] + dx * t_enter, b[1] + dy * t_enter))


def _orient(a, b, c) -> int:
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (v > 0) - (v < 0)


def segments_cross(p, q, r, s) -> bool:
    """A PROPER crossing (strict orientation), as numbering_metrics counts one:
    touching ends or collinear runs do not send the eye down the wrong leader."""
    return (_orient(p, q, r) * _orient(p, q, s) < 0
            and _orient(r, s, p) * _orient(r, s, q) < 0)


def segment_interval(p, q, box):
    """(t0, t1), the part of segment p-q (t in [0, 1]) inside the closed box,
    or None when they do not meet. (Liang-Barsky clip.)"""
    t0, t1 = 0.0, 1.0
    for d, lo, hi, o in ((q[0] - p[0], box[0], box[2], p[0]),
                         (q[1] - p[1], box[1], box[3], p[1])):
        if d == 0:
            if o < lo or o > hi:
                return None
            continue
        ta, tb = (lo - o) / d, (hi - o) / d
        if ta > tb:
            ta, tb = tb, ta
        t0, t1 = max(t0, ta), min(t1, tb)
        if t0 > t1:
            return None
    return t0, t1


def segment_hits_box(p, q, box) -> bool:
    """Does segment p-q meet the closed box? (Liang-Barsky clip.)"""
    return segment_interval(p, q, box) is not None


def grow(box, m):
    return (box[0] - m, box[1] - m, box[2] + m, box[3] + m)


def _overlap(a, b) -> bool:
    # Strict, as numbering_metrics.forced_overlapped counts an overlap: boxes
    # that merely touch leave a leader room to pass between them.
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# Slack on the segment parameter when chaining intervals: the leader's end is
# computed on A's grown box by leader_segment, so a neighbour reaching that
# end can miss it by a few ulps.
_T_EPS = 1e-9


def leader_meets_obstacle(p, q, own_box, boxes, margin, cluster=False) -> bool:
    """Does the leader p-q to `own_box` meet ANOTHER callout of `boxes`, each
    grown by `margin`? A box equal to `own_box` is the same value, never an
    obstacle (LeaderGuard.ok's long-standing rule).

    `cluster` (ring-v3, docs/plans/2026-12-13-f3.2-off-ink-design.md §2.1):
    boxes whose grown box overlaps own's grown box are its cluster. Inside the
    overlap a leader cannot avoid the neighbour -- ring-v2 forced 29 of test's
    42 hugs for exactly that -- and the value it "crosses" there is the one
    printed on top of its own. So a cluster box may be met, but only on the
    final stretch of the leader that runs inside the union of the cluster's
    grown boxes (own's included) up to the leader's end; met earlier, it is an
    obstacle like any other box.

    That stretch starts at the Liang-Barsky entry minimised over the cluster
    boxes WHEN the leader's intersection with the union is one piece, which is
    how the design states it. When it is not (the leader runs through a
    neighbour, leaves the cluster, and only then reaches its own callout),
    the minimum would exempt a crossing away from the overlap, which nothing
    forces; so the stretch is the run of chained intervals ending at t = 1.
    Used by both the guard and numbering_metrics, so a guard-legal leader is
    never counted as one over a callout."""
    own = tuple(own_box)
    go = grow(own, margin)
    plain, near = [], []
    for box in boxes:
        box = tuple(box)
        if box == own:
            continue
        g = grow(box, margin)
        (near if cluster and _overlap(g, go) else plain).append(g)
    if any(segment_hits_box(p, q, g) for g in plain):
        return True
    if not near:
        return False
    hits = [iv for iv in (segment_interval(p, q, g) for g in near) if iv is not None]
    if not hits:
        return False
    # Grow the final run backward from the leader's end (own's grown box is
    # met at t = 1) by every interval that reaches into it.
    start, grew = 1.0, True
    while grew:
        grew = False
        for a, b in hits:
            if a < start and b >= start - _T_EPS:
                start, grew = a, True
    return any(a < start - _T_EPS for a, _ in hits)


def segment_hits_circle(p, q, c, r) -> bool:
    """Does segment p-q pass strictly within r of c (over a bubble's number)?"""
    dx, dy = q[0] - p[0], q[1] - p[1]
    seg = dx * dx + dy * dy
    t = 0.0 if seg == 0 else max(0.0, min(1.0, ((c[0] - p[0]) * dx + (c[1] - p[1]) * dy) / seg))
    x, y = p[0] + t * dx - c[0], p[1] + t * dy - c[1]
    return x * x + y * y < r * r


class LeaderGuard:
    """The leaders and bubbles accepted so far, and the check every ring-v2 or
    ring-v3 spot must pass (F3.1 design §2.2). A new bubble at `b` for callout `own_box` is
    acceptable only if its leader:
      * passes over no OTHER callout (grown by `margin`) and no placed bubble;
      * properly crosses no placed leader;
      * is at most `reach` long (measured from the callout, never the ring);
    and no placed leader runs through its circle. `boxes` = every callout.

    `cluster=True` is ring-v3's guard (F3.2 §2.1): overlapping callouts are
    one cluster for their own leader (`leader_meets_obstacle`). False keeps
    ring-v2's check exactly as F3.1 measured it."""

    def __init__(self, boxes, radius, margin, reach, cluster=False):
        self.boxes = [tuple(b) for b in boxes if b]
        self.r, self.m, self.reach = radius, margin, reach
        self.cluster = cluster
        self.leaders, self.bubbles = [], []

    def copy(self) -> "LeaderGuard":
        g = LeaderGuard([], self.r, self.m, self.reach, cluster=self.cluster)
        g.boxes, g.leaders, g.bubbles = self.boxes, list(self.leaders), list(self.bubbles)
        return g

    def ok(self, b, own_box, reach=None) -> bool:
        """`reach` overrides the guard's own for this check (ring-v3's
        stretched search, F3.2 §2.2), leaving every other check as it is."""
        own = tuple(own_box)
        seg = leader_segment(b, own, self.r, self.m)
        if seg is not None:
            if math.dist(seg[0], seg[1]) > (self.reach if reach is None else reach):
                return False
            if self.cluster:
                if leader_meets_obstacle(seg[0], seg[1], own, self.boxes, self.m, cluster=True):
                    return False
                boxes = ()
            else:
                boxes = self.boxes
            for box in boxes:
                # By EQUALITY, unlike place._is_clear's identity: two rows with
                # the very same box exempt each other here. Rare once
                # contained_duplicate has run, and the boxes are tuples copied
                # at construction, so identity would not survive anyway.
                if box == own:
                    continue
                g = (box[0] - self.m, box[1] - self.m, box[2] + self.m, box[3] + self.m)
                if segment_hits_box(seg[0], seg[1], g):
                    return False
            if any(segment_hits_circle(seg[0], seg[1], c, self.r) for c in self.bubbles):
                return False
            if any(segments_cross(seg[0], seg[1], p, q) for p, q in self.leaders):
                return False
        return not any(segment_hits_circle(p, q, b, self.r) for p, q in self.leaders)

    def add(self, b, own_box) -> None:
        seg = leader_segment(b, tuple(own_box), self.r, self.m)
        if seg is not None:
            self.leaders.append(seg)
        self.bubbles.append((float(b[0]), float(b[1])))
