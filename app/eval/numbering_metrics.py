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
