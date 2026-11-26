"""Link remarks, marks and balloons on one page. Pure geometry, no I/O.

Rules (spec 2026-11-26, applied in this order, a mark consumed once):
2 crosses -> discard / ignore_region (small crosses: by stroke distance), then a nearby free remark after rule 5; 3 arrows: tail -> remark, head ->
balloon, else frame (chain), else bare region; 4 leaders: remark end + balloon
or frame end; 5 frames: contain balloons by centre OR leader end, remark from
3-4 or the unique nearest; 6 leftover remarks -> nearest_balloon / unanchored;
7 a frame or head with no balloon is a region (balloon_pos == []).
Ambiguity is never guessed: it is recorded and listed in `unresolved`.
"""
from dataclasses import dataclass
from math import hypot
from typing import List

from .crosses import find_crosses
from .geom import contains, in_ellipse, inflate, point_rect_dist, point_segment_dist, rect_rect_dist
from .model import Link, PageMarks

REMARK_REACH = 12.0        # an arrow tail / leader end this close to a remark's bbox starts at it (the client's text-box frame sits 7-11 pt off the text)
HEAD_TO_BALLOON = 20.0     # a head/end this close to a balloon's rim points at it (measured 16-16.4 pt)
HEAD_TO_CALLOUT = 30.0     # ... or this close to its leader end, the dimension it calls out (measured 18.8-25 pt)
LEADER_TOUCH = 6.0         # a plain line's end this close to a remark/frame touches it
SHAPE_TOUCH = 3.0          # an arrow head this close to a frame lands in it
AREA_CROSS_MIN = 150.0     # a cross whose larger side is under this is a balloon mark, not an area mark
CROSS_STROKE_TOL = 3.0     # a small cross discards a balloon whose centre is within radius + this of a stroke
INK_CLOSED_FRAC = 0.2      # a freehand frame has a stroke whose start-end gap is under this x the bbox diagonal
MIN_FRAME = 10.0           # a rect/circle with both sides under this is a stray click
NEAREST_MAX = 40.0         # farthest a remark may sit from what it describes
NEAREST_BALLOON_MAX = 20.0  # tighter: a remark with no mark at all must sit right by its balloon
UNIQUE_RATIO = 1.5         # runner-up must be this much farther to call the nearest unique

THRESHOLDS = {
    "REMARK_REACH": REMARK_REACH, "HEAD_TO_BALLOON": HEAD_TO_BALLOON, "HEAD_TO_CALLOUT": HEAD_TO_CALLOUT,
    "LEADER_TOUCH": LEADER_TOUCH, "SHAPE_TOUCH": SHAPE_TOUCH,
    "AREA_CROSS_MIN": AREA_CROSS_MIN, "CROSS_STROKE_TOL": CROSS_STROKE_TOL,
    "INK_CLOSED_FRAC": INK_CLOSED_FRAC, "MIN_FRAME": MIN_FRAME,
    "NEAREST_MAX": NEAREST_MAX, "NEAREST_BALLOON_MAX": NEAREST_BALLOON_MAX,
    "UNIQUE_RATIO": UNIQUE_RATIO,
}

SHAPE_KINDS = ("rect", "circle", "ink")  # ink left after crosses = a freehand frame


@dataclass
class LinkResult:
    links: List[Link]
    unresolved: List[str]
    unused_marks: List[str]
    n_crosses: int


def _gap(b, p):
    return hypot(b.centre[0] - p[0], b.centre[1] - p[1]) - b.radius


def _callout_dist(b, p):
    return hypot(b.leader_end[0] - p[0], b.leader_end[1] - p[1]) if b.leader_end else None


def _balloon_at(balloons, p):
    """-> (pos, []) for a clear balloon, (None, [a, b]) when the two best are
    about equally close (never guess), (None, []) for none. A head points at the
    balloon's rim OR at the dimension it calls out (its leader end), so a
    balloon's score is the nearer of the two. A point inside a rim wins
    outright; otherwise the best candidate must beat the runner-up, taken over
    ALL balloons with no cutoff, by UNIQUE_RATIO."""
    scored = []
    for b in balloons:
        gap, callout = _gap(b, p), _callout_dist(b, p)
        scored.append((min(gap, callout) if callout is not None else gap, gap, callout, b.pos))
    scored.sort()
    cands = [s for s in scored if s[1] <= HEAD_TO_BALLOON
             or (s[2] is not None and s[2] <= HEAD_TO_CALLOUT)]
    if not cands:
        return None, []
    inside = sorted((s[1], s[3]) for s in scored if s[1] <= 0)
    if inside:
        return inside[0][1], []
    best = cands[0]
    if len(scored) > 1:
        s1, s2 = best[0], scored[1][0]
        if s2 == s1 or s2 < UNIQUE_RATIO * s1:
            return None, [best[3], scored[1][3]]
    return best[3], []


def _is_frame(m):
    """rect/circle/ink that can frame something: not a stray click (both sides
    under MIN_FRAME), and a freehand ink only if one stroke closes on itself
    (measured: open strokes end 50-98% of the bbox diagonal from their start,
    the real loop 2%)."""
    w, h = m.rect[2] - m.rect[0], m.rect[3] - m.rect[1]
    if m.kind in ("rect", "circle"):
        return not (w < MIN_FRAME and h < MIN_FRAME)
    diag = hypot(w, h)
    return any(len(st) >= 2 and hypot(st[0][0] - st[-1][0], st[0][1] - st[-1][1]) <= INK_CLOSED_FRAC * diag
               for st in m.strokes)


def _crossed_out(cr, b):
    """A big cross is an area mark: any balloon its bbox reaches. A small one is
    a balloon mark: measured, true hits sit 0.2-4.4 pt from a stroke while the
    neighbours its bbox also caught were 17-22 pt away."""
    w, h = cr.rect[2] - cr.rect[0], cr.rect[3] - cr.rect[1]
    if max(w, h) >= AREA_CROSS_MIN or not cr.segments:
        return point_rect_dist(b.centre, cr.rect) <= b.radius
    return any(point_segment_dist(b.centre, p, q) <= b.radius + CROSS_STROKE_TOL
               for p, q in cr.segments)


def _remark_at(comments, p):
    """The remark an arrow tail / leader end starts at: -> (id, []) for the
    nearest within REMARK_REACH when it is clearly nearer than the runner-up,
    (None, [a, b]) for a tie (never guess), (None, []) for none in reach."""
    near = sorted((point_rect_dist(p, c.bbox), c.id) for c in comments
                  if point_rect_dist(p, c.bbox) <= REMARK_REACH)
    if not near:
        return None, []
    if len(near) > 1:
        d1, d2 = near[0][0], near[1][0]
        if d2 == d1 or d2 < UNIQUE_RATIO * d1:
            return None, [near[0][1], near[1][1]]
    return near[0][1], []


def _shape_at(shapes, p, pad):
    """The smallest frame that holds p: a box drawn inside a bigger one is the
    more specific mark."""
    def holds(s):
        r = inflate(s.rect, pad)
        return in_ellipse(r, p) if s.kind == "circle" else contains(r, p)

    def area(s):
        return (s.rect[2] - s.rect[0]) * (s.rect[3] - s.rect[1])

    return min((s for s in shapes if holds(s)), key=area, default=None)


def _inside(shape, p):
    return in_ellipse(shape.rect, p) if shape.kind == "circle" else contains(shape.rect, p)


def nearest_unique(dists):
    """dists: [(distance, id)]. -> (id, []) for a clear nearest within
    NEAREST_MAX, (None, [id1, id2]) for a tie, (None, []) for nothing."""
    within = sorted(d for d in dists if d[0] <= NEAREST_MAX)
    if not within:
        return None, []
    if len(within) > 1:
        d1, d2 = within[0][0], within[1][0]
        if d2 == d1 or d2 < UNIQUE_RATIO * d1:
            return None, [within[0][1], within[1][1]]
    return within[0][1], []


def link_page(pm: PageMarks) -> LinkResult:
    crosses, marks = find_crosses(pm.marks, pm.comments)
    comments, balloons = pm.comments, pm.balloons
    links, unused = [], []
    explicit = set()   # remarks tied by an arrow or leader: not up for 'nearest'
    via = {}           # frame id -> [(comment_id, method, [mark ids], tied remark candidates)]

    def add(**kw):
        links.append(Link(id=f"l{len(links) + 1}", **kw))
        return links[-1]

    # rule 2
    for cr in crosses:
        hit = sorted(b.pos for b in balloons if _crossed_out(cr, b))
        add(comment_id=None, mark_ids=list(cr.mark_ids), balloon_pos=hit, method="cross",
            verdict="discard" if hit else "ignore_region", region=cr.rect)

    candidates = [m for m in marks if m.kind in SHAPE_KINDS]
    shapes = [m for m in candidates if _is_frame(m)]
    unused.extend(m.id for m in candidates if not _is_frame(m))

    # rule 3
    for a in (m for m in marks if m.kind == "arrow"):
        tail, head = a.points
        cid, ccands = _remark_at(comments, tail)
        if cid:
            explicit.add(cid)
        pos, amb = _balloon_at(balloons, head)
        if pos is not None or amb:
            add(comment_id=cid, mark_ids=[a.id], balloon_pos=[pos] if amb == [] else [],
                method="arrow", ambiguous=bool(amb or ccands), balloon_candidates=amb,
                candidates=ccands, region=(head[0], head[1], head[0], head[1]))
            continue
        s = _shape_at(shapes, head, SHAPE_TOUCH)
        if s is not None:
            via.setdefault(s.id, []).append((cid, "arrow", [a.id], ccands))
            continue
        add(comment_id=cid, mark_ids=[a.id], balloon_pos=[], method="arrow",
            ambiguous=bool(ccands), candidates=ccands,
            region=(head[0], head[1], head[0], head[1]))

    # rule 4
    for ln in (m for m in marks if m.kind == "line"):
        p, q = ln.points
        for end_c, end_t in ((p, q), (q, p)):
            cid, ccands = _remark_at(comments, end_c)
            if not cid and not ccands:
                continue
            pos, amb = _balloon_at(balloons, end_t)
            if pos is not None or amb:
                add(comment_id=cid, mark_ids=[ln.id], balloon_pos=[pos] if amb == [] else [],
                    method="leader", ambiguous=bool(amb or ccands), balloon_candidates=amb,
                    candidates=ccands, region=(end_t[0], end_t[1], end_t[0], end_t[1]))
                if cid:
                    explicit.add(cid)
                break
            s = _shape_at(shapes, end_t, LEADER_TOUCH)
            if s is not None:
                via.setdefault(s.id, []).append((cid, "leader", [ln.id], ccands))
                if cid:
                    explicit.add(cid)
                break
        else:
            # no balloon or frame at either end. If exactly one end touches a
            # remark and the other leaves it for open space, it points at a spot.
            touched = [_remark_at(comments, e) for e in (p, q)]
            if sum(1 for t in touched if t[0] or t[1]) == 1:
                cid, ccands = next(t for t in touched if t[0] or t[1])
                far = q if (touched[0][0] or touched[0][1]) else p
                near_ids = [cid] if cid else ccands
                # the far end must leave every remark it could start at
                if all(point_rect_dist(far, c.bbox) > REMARK_REACH for c in comments if c.id in near_ids):
                    add(comment_id=cid, mark_ids=[ln.id], balloon_pos=[], method="leader",
                        ambiguous=bool(ccands), candidates=ccands,
                        region=(far[0], far[1], far[0], far[1]))
                    if cid:
                        explicit.add(cid)
                    continue
            unused.append(ln.id)

    # rule 5. Every frame's nearest remark is computed first: a remark that
    # two frames both claim proves nothing about either, so both become ties.
    free = [c for c in comments if c.id not in explicit]
    choice = {}
    for s in shapes:
        if not via.get(s.id):
            choice[s.id] = nearest_unique([(rect_rect_dist(c.bbox, s.rect), c.id) for c in free])
    claims = {}
    for sid, (cid, _) in choice.items():
        if cid:
            claims.setdefault(cid, []).append(sid)
    for cid, sids in claims.items():
        if len(sids) > 1:
            for sid in sids:
                choice[sid] = (None, [cid])
    for s in shapes:
        inside = sorted(b.pos for b in balloons
                        if _inside(s, b.centre) or (b.leader_end and _inside(s, b.leader_end)))
        entries = via.get(s.id)
        if entries:
            for cid, method, extra, ccands in entries:
                add(comment_id=cid, mark_ids=[*extra, s.id], balloon_pos=inside,
                    method=method, ambiguous=bool(ccands), candidates=ccands, region=s.rect)
            continue
        cid, cands = choice[s.id]
        method = "nearest_unique" if cid else ("ambiguous" if cands else "no_remark")
        add(comment_id=cid, mark_ids=[s.id], balloon_pos=inside, method=method,
            ambiguous=bool(cands), candidates=cands, region=s.rect)

    # rule 5b: a cross with no remark takes the nearest FREE one (not tied by an
    # arrow/leader, not claimed by a frame, not a tied frame's candidate).
    taken = {l.comment_id for l in links if l.comment_id} | {
        cid for l in links if l.ambiguous for cid in l.candidates}
    xfree = [c for c in comments if c.id not in explicit and c.id not in taken]
    xlinks = [l for l in links if l.method == "cross"]
    xchoice = {l.id: nearest_unique([(rect_rect_dist(c.bbox, l.region), c.id) for c in xfree])
               for l in xlinks}
    xclaims = {}
    for lid, (cid, _) in xchoice.items():
        if cid:
            xclaims.setdefault(cid, []).append(lid)
    for cid, lids in xclaims.items():
        if len(lids) > 1:   # one remark cannot be proven to belong to two crosses
            for lid in lids:
                xchoice[lid] = (None, [cid])
    for l in xlinks:
        cid, cands = xchoice[l.id]
        l.comment_id, l.candidates, l.ambiguous = cid, cands, bool(cands)

    # rule 6
    used = {l.comment_id for l in links if l.comment_id}
    in_play = {cid for l in links if l.ambiguous for cid in l.candidates}
    for c in comments:
        if c.id in used:
            continue
        if c.id in in_play:   # still a candidate elsewhere: stay visibly unanchored
            add(comment_id=c.id, mark_ids=[], balloon_pos=[], method="unanchored")
            continue
        near = sorted((point_rect_dist(b.centre, c.bbox) - b.radius, b.pos) for b in balloons)
        # a clear nearest: close enough AND the runner-up (any distance) clearly farther
        clear = bool(near) and near[0][0] <= NEAREST_BALLOON_MAX and (
            len(near) == 1 or near[1][0] > near[0][0] and near[1][0] >= UNIQUE_RATIO * max(near[0][0], 0.0))
        if clear:
            add(comment_id=c.id, mark_ids=[], balloon_pos=[near[0][1]], method="nearest_balloon")
        else:
            add(comment_id=c.id, mark_ids=[], balloon_pos=[], method="unanchored")

    unresolved = [l.id for l in links if l.ambiguous or (l.comment_id is None and not l.verdict)]
    return LinkResult(links, unresolved, unused, len(crosses))
