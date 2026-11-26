"""Plane geometry in PDF points. Rects are (x0, y0, x1, y1), points (x, y)."""
from math import hypot


def inflate(r, d):
    return (r[0] - d, r[1] - d, r[2] + d, r[3] + d)


def contains(r, p):
    return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]


def in_ellipse(r, p):
    """Inside the ellipse inscribed in r -- a Circle annotation's real outline,
    so a balloon in the corner of its bbox is not 'circled'."""
    rx, ry = (r[2] - r[0]) / 2.0, (r[3] - r[1]) / 2.0
    if rx <= 0 or ry <= 0:
        return False
    cx, cy = r[0] + rx, r[1] + ry
    return ((p[0] - cx) / rx) ** 2 + ((p[1] - cy) / ry) ** 2 <= 1.0


def point_rect_dist(p, r):
    dx = max(r[0] - p[0], 0.0, p[0] - r[2])
    dy = max(r[1] - p[1], 0.0, p[1] - r[3])
    return hypot(dx, dy)


def rect_rect_dist(a, b):
    dx = max(b[0] - a[2], 0.0, a[0] - b[2])
    dy = max(b[1] - a[3], 0.0, a[1] - b[3])
    return hypot(dx, dy)


def centre(r):
    return ((r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0)


def union(rects):
    """Bounding rect of the inputs; requires at least one rect."""
    rects = list(rects)
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


def segment_params(p1, p2, q1, q2):
    """(t, u) with p1 + t(p2-p1) == q1 + u(q2-q1). Both in [0, 1] means the
    segments cross. None for parallel, collinear AND zero-length segments (the
    threshold is absolute, in pt^2, which is fine at PDF scale)."""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = q2[0] - q1[0], q2[1] - q1[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-9:
        return None
    qx, qy = q1[0] - p1[0], q1[1] - p1[1]
    return (qx * sy - qy * sx) / den, (qx * ry - qy * rx) / den


def point_segment_dist(p, a, b):
    """Distance from p to the SEGMENT a-b (clamped to its ends, not the infinite
    line); a zero-length segment is the point a."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    den = dx * dx + dy * dy
    t = 0.0 if den == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / den))
    return hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
