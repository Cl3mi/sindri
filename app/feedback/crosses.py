"""Find the client's crosses: 'discard this balloon / ignore this area'.

Kept apart from link.py because it is the rule most likely to need tuning on
real pages. A cross is two plain lines (or the two strokes of one ink mark)
that cross inside the middle of BOTH strokes -- an X, not a T or an L, which
is what a leader touching a frame looks like.
"""
from .geom import segment_params, union
from .model import Cross

MID_LO, MID_HI = 0.2, 0.8


def _is_x(p1, p2, q1, q2):
    tu = segment_params(p1, p2, q1, q2)
    return tu is not None and MID_LO <= tu[0] <= MID_HI and MID_LO <= tu[1] <= MID_HI


def find_crosses(marks):
    """-> (crosses, the marks not consumed by one)."""
    crosses, used = [], set()
    lines = [m for m in marks if m.kind == "line"]
    for i, a in enumerate(lines):
        if a.id in used:
            continue
        for b in lines[i + 1:]:
            if b.id in used:
                continue
            if _is_x(a.points[0], a.points[1], b.points[0], b.points[1]):
                crosses.append(Cross(f"x{len(crosses) + 1}", [a.id, b.id], union([a.rect, b.rect])))
                used |= {a.id, b.id}
                break
    for m in marks:
        if m.kind == "ink" and len(m.strokes) == 2:
            s1, s2 = m.strokes
            if len(s1) >= 2 and len(s2) >= 2 and _is_x(s1[0], s1[-1], s2[0], s2[-1]):
                crosses.append(Cross(f"x{len(crosses) + 1}", [m.id], m.rect))
                used.add(m.id)
    return crosses, [m for m in marks if m.id not in used]
