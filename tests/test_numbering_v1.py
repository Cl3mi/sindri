"""The frozen F1 rule (app/eval/numbering_v1.py) must stay the F1 rule after
F1.2 changes the pipeline: the measurement compares banded, v1 and v2 on the
same rows, so a v1 that drifts toward v2 would make the comparison vacuous.
These three cases are the F1 expectations from tests/test_numbering.py."""
from app.eval.numbering_v1 import order_indices

V = [0, 0, 100, 100]


def ids(n):
    return [f"r{i}" for i in range(n)]


def test_outer_ring_runs_clockwise_from_the_top_left():
    pts = [(100, 100), (0, 0), (0, 100), (100, 0), (50, 0), (100, 50)]
    assert order_indices(pts, ids(6), [V], None) == [1, 4, 3, 5, 0, 2]


def test_rings_are_thirds_of_the_half_size():
    # s = 0.7 (ring 0) before s = 0.62 (ring 1) only with RINGS = 3. v2 numbers
    # these two the other way round (one hull layer, top-left-most first).
    a, b = (85, 50), (50, 19)
    assert order_indices([b, a], ids(2), [V], None) == [1, 0]


def test_views_in_reading_order_then_title_block_last():
    left, right, below = [0, 0, 100, 100], [200, 5, 300, 100], [0, 300, 100, 400]
    title = [200, 300, 300, 400]
    pts = [(250, 350), (50, 350), (250, 50), (50, 50)]
    assert order_indices(pts, ids(4), [below, right, left], title) == [3, 2, 1, 0]
