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
