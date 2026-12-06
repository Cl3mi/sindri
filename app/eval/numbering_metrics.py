"""Numbering-order metrics for F1 (docs/plans/2026-11-29-f1-numbering-design.md §6).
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
