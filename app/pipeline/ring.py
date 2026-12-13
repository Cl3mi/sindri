"""Bubbles on a ring around a part (F3,
docs/plans/2026-12-07-f3-ring-placement-design.md §2): the geometry, pure.

The client read bubbles out of number order because each bubble went to the
nearest blank spot on its own. Here the outer-band bubbles take their
callouts' positions along the part's outline, pushed outward, and are spread
along it without ever changing their order -- so the ring reads in number
order and leaders run roughly straight out, without crossing. Python only:
the review UI never re-places a bubble."""
import math

# The shipped placement rule, recorded in every dump, review header and
# campaign bundle. ring-v1 was F3 (docs/plans/2026-12-07-f3-ring-placement-result.md):
# its leaders crossed and ran over values. ring-v2 is F3.1
# (docs/plans/2026-12-12-f3.1-clean-leaders-design.md): the same ring, with
# every spot checked by leaders.LeaderGuard. ring-v3 is F3.2
# (docs/plans/2026-12-13-f3.2-off-ink-design.md): overlapping callouts are one
# cluster for their own leader, and a bubble never sits on line work unless the
# page has no blank spot within 240 pt. place_balloons keeps ring-v1 and
# ring-v2 by name; placement="ring" means this.
PLACEMENT = "ring-v3"
RING_GAP_PT = 7.0       # bubble rim to outline: today's lead (half of gap_pt 14)


def _isotonic(y):
    """The least-squares non-decreasing fit of y (pool adjacent violators)."""
    blocks = []                                   # [sum, count]
    for v in y:
        blocks.append([v, 1])
        while len(blocks) > 1 and blocks[-2][0] * blocks[-1][1] > blocks[-1][0] * blocks[-2][1]:
            s, c = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += c
    out = []
    for s, c in blocks:
        out += [s / c] * c
    return out


def space_in_order(s, d):
    """x minimising sum (x_i - s_i)^2 subject to x_{i+1} - x_i >= d: isotonic
    regression on s_i - i*d. Never reorders, moves each point as little as
    the spacing allows."""
    fit = _isotonic([v - i * d for i, v in enumerate(s)])
    return [v + i * d for i, v in enumerate(fit)]


def _segments(poly):
    n = len(poly)
    segs, cum = [], [0.0]
    for j in range(n):
        a, b = poly[j], poly[(j + 1) % n]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        segs.append((a, b, length))
        cum.append(cum[-1] + length)
    return segs, cum


def point_at(poly, s):
    """(point, outward unit normal) at arc length s along the outline, wrapped.
    The outline is clockwise on screen with y down, so the interior lies to the
    right of travel and outward is (dy, -dx). Zero-length segments (a traced
    outline can repeat a vertex) are skipped."""
    segs, cum = _segments(poly)
    total = cum[-1]
    s = s % total if total > 0 else 0.0
    last = None
    for j, (a, b, length) in enumerate(segs):
        if length <= 0:
            continue
        last = (a, b, length)
        if s <= cum[j + 1]:
            t = (s - cum[j]) / length
            dx, dy = b[0] - a[0], b[1] - a[1]
            return (a[0] + t * dx, a[1] + t * dy), (dy / length, -dx / length)
    a, b, length = last                           # s == total after float wrap
    return (float(b[0]), float(b[1])), ((b[1] - a[1]) / length, -(b[0] - a[0]) / length)


def ring_targets(points, poly, offset, d):
    """[(spot, normal, base)] for `points` (the outer band's anchors, in
    NUMBER order): base = the point on the outline at the spaced arc position,
    spot = base pushed `offset` outward along its normal. Arc positions are
    each anchor's nearest outline point, unwrapped from the first anchor so
    the chain never doubles back, then spread to at least `d` apart."""
    from app.pipeline.numbering import _contour_pos
    if not points:
        return []
    segs, cum = _segments(poly)
    total = cum[-1]
    s = []
    for p in points:
        j, t, _ = _contour_pos(p, poly)
        s.append(cum[j] + t * segs[j][2])
    s = [v if v >= s[0] else v + total for v in s]
    out = []
    for x in space_in_order(s, d):
        base, n = point_at(poly, x)
        out.append(((base[0] + n[0] * offset, base[1] + n[1] * offset), n, base))
    return out
