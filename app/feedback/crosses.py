"""Find the client's crosses: 'discard this balloon / ignore this area'.

Kept apart from link.py because it is the rule most likely to need tuning on
real pages. A cross is two plain lines (or the two strokes of one ink mark)
that cross inside the middle of BOTH strokes -- an X, not a T or an L, which
is what a leader touching a frame looks like.
"""
from math import acos, degrees, hypot

from .geom import contains, inflate, segment_params, union
from .model import Cross

MID_LO, MID_HI = 0.2, 0.8
REMARK_TOUCH = 6.0     # a stroke end this close to a remark makes it a leader, never an X
MAX_LENGTH_RATIO = 2.5  # an X's two strokes are of similar size
MIN_ANGLE = 30.0       # degrees; shallower than this is a retraced stroke, not an X

# Recorded in every marks file (report.thresholds) so a tuning run can be read
# back against the numbers it used; a test fails if a new knob is left out.
THRESHOLDS = {"MID_LO": MID_LO, "MID_HI": MID_HI, "REMARK_TOUCH": REMARK_TOUCH,
              "MAX_LENGTH_RATIO": MAX_LENGTH_RATIO, "MIN_ANGLE": MIN_ANGLE}


def _is_x(p1, p2, q1, q2):
    tu = segment_params(p1, p2, q1, q2)
    if tu is None or not (MID_LO <= tu[0] <= MID_HI and MID_LO <= tu[1] <= MID_HI):
        return False
    r = (p2[0] - p1[0], p2[1] - p1[1])
    s = (q2[0] - q1[0], q2[1] - q1[1])
    lr, ls = hypot(*r), hypot(*s)
    if max(lr, ls) > MAX_LENGTH_RATIO * min(lr, ls):
        return False
    cos = abs(r[0] * s[0] + r[1] * s[1]) / (lr * ls)
    return degrees(acos(min(1.0, cos))) >= MIN_ANGLE


def _touches_remark(comments, *pts):
    return any(contains(inflate(c.bbox, REMARK_TOUCH), p) for c in comments for p in pts)


def find_crosses(marks, comments=()):
    """-> (crosses, the marks not consumed by one)."""
    crosses, used = [], set()
    lines = [m for m in marks if m.kind == "line"]
    for i, a in enumerate(lines):
        if a.id in used:
            continue
        for b in lines[i + 1:]:
            if b.id in used:
                continue
            if (not _touches_remark(comments, *a.points, *b.points)
                    and _is_x(a.points[0], a.points[1], b.points[0], b.points[1])):
                crosses.append(Cross(f"x{len(crosses) + 1}", [a.id, b.id], union([a.rect, b.rect]),
                                     [(a.points[0], a.points[1]), (b.points[0], b.points[1])]))
                used |= {a.id, b.id}
                break
    for m in marks:
        if m.kind == "ink" and len(m.strokes) == 2:
            s1, s2 = m.strokes
            if (len(s1) >= 2 and len(s2) >= 2
                    and not _touches_remark(comments, s1[0], s1[-1], s2[0], s2[-1])
                    and _is_x(s1[0], s1[-1], s2[0], s2[-1])):
                crosses.append(Cross(f"x{len(crosses) + 1}", [m.id], m.rect,
                                     [(p, q) for st in m.strokes for p, q in zip(st, st[1:])]))
                used.add(m.id)
    return crosses, [m for m in marks if m.id not in used]
