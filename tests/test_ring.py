import pytest

from app.pipeline.ring import point_at, ring_targets, space_in_order

SQUARE = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]


def test_spacing_keeps_order_and_moves_as_little_as_possible():
    """F3: bubbles crowd where callouts bunch; spreading them must never swap
    two (that is what crossed the client's leaders) and should move each as
    little as possible (least squares, so leaders stay short)."""
    x = space_in_order([0, 5, 6, 30], 10)
    assert x == pytest.approx([-19 / 3, 11 / 3, 41 / 3, 30])
    assert all(b - a >= 10 - 1e-9 for a, b in zip(x, x[1:]))


def test_spacing_leaves_already_spaced_positions_alone():
    assert space_in_order([0, 20, 40], 10) == pytest.approx([0, 20, 40])
    assert space_in_order([], 10) == []


def test_point_at_walks_the_outline_with_an_outward_normal():
    """Clockwise on screen (y down): the outward normal of the top edge points
    up, of the right edge right; arc length wraps around."""
    (p, n) = point_at(SQUARE, 500)
    assert p == pytest.approx((500, 0)) and n == pytest.approx((0, -1))
    (p, n) = point_at(SQUARE, 1500)
    assert p == pytest.approx((1000, 500)) and n == pytest.approx((1, 0))
    (p, n) = point_at(SQUARE, 4500)                       # wraps to 500
    assert p == pytest.approx((500, 0))


def test_point_at_skips_zero_length_segments():
    poly = [[0, 0], [1000, 0], [1000, 0], [1000, 1000], [0, 1000]]
    (p, n) = point_at(poly, 1500)
    assert p == pytest.approx((1000, 500)) and n == pytest.approx((1, 0))


def test_ring_targets_spread_bunched_callouts_outside_in_order():
    pts = [(100, 10), (110, 10), (120, 10)]               # bunched under the top edge
    out = ring_targets(pts, SQUARE, offset=50, d=40)
    xs = [spot[0] for spot, _, _ in out]
    assert xs == pytest.approx([70, 110, 150])
    assert all(spot[1] == pytest.approx(-50) for spot, _, _ in out)   # outside
    assert all(n == pytest.approx((0, -1)) for _, n, _ in out)


def test_ring_targets_unwrap_past_the_start():
    """Number order is contour order clockwise from band 0's first balloon,
    which may sit late on the outline: the chain is unwrapped from it so a
    later balloon near vertex 0 is not dragged back across the ring."""
    pts = [(500, 10), (990, 500), (500, 990), (10, 500), (100, 10)]
    out = ring_targets(pts, SQUARE, offset=50, d=40)
    assert [b for _, _, b in out] == pytest.approx(
        [(500, 0), (1000, 500), (500, 1000), (0, 500), (100, 0)])
