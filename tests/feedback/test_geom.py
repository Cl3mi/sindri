from app.feedback.geom import (centre, contains, in_ellipse, inflate, point_rect_dist,
                               point_segment_dist, rect_rect_dist, segment_params, union)


def test_inflate_and_contains():
    """Tolerance windows around balloons are inflated rects; edges count as inside."""
    r = inflate((10, 10, 20, 20), 2)
    assert r == (8, 8, 22, 22)
    assert contains(r, (8, 22)) and not contains(r, (7.9, 15))


def test_point_rect_dist_is_zero_inside_and_euclidean_outside():
    """Arrow-head-to-comment ranking needs 0 for hits and true distance for near misses."""
    assert point_rect_dist((15, 15), (10, 10, 20, 20)) == 0
    assert point_rect_dist((23, 24), (10, 10, 20, 20)) == 5.0


def test_rect_rect_dist():
    """Overlapping rects must read 0, else a comment on top of a balloon looks far away."""
    assert rect_rect_dist((0, 0, 10, 10), (5, 5, 20, 20)) == 0
    assert rect_rect_dist((0, 0, 10, 10), (13, 14, 20, 20)) == 5.0


def test_ellipse_excludes_the_bbox_corner():
    """A balloon sitting in the corner of a circle annotation's bbox is not circled."""
    r = (0, 0, 20, 10)
    assert in_ellipse(r, (10, 5)) and not in_ellipse(r, (1, 1))


def test_segment_params_finds_the_crossing_and_none_when_parallel():
    """None for parallel lines lets crosses never call a collinear overlap an X."""
    t, u = segment_params((0, 0), (10, 10), (0, 10), (10, 0))
    assert abs(t - 0.5) < 1e-9 and abs(u - 0.5) < 1e-9
    assert segment_params((0, 0), (10, 0), (0, 5), (10, 5)) is None


def test_segment_params_is_asymmetric_in_its_arguments():
    """t belongs to the first segment and u to the second; with t == u a swapped
    formula would still pass, so use a crossing where they differ."""
    t, u = segment_params((0, 0), (10, 0), (2, -1), (2, 3))
    assert abs(t - 0.2) < 1e-9 and abs(u - 0.25) < 1e-9


def test_segment_params_none_for_a_zero_length_segment():
    """A degenerate (dot-like) stroke has no direction and must not divide by zero."""
    assert segment_params((5, 5), (5, 5), (0, 0), (10, 10)) is None


def test_centre_and_union():
    """Merged remark blocks and crosses are the union of their parts' rects."""
    assert centre((0, 0, 10, 20)) == (5, 10)
    assert union([(0, 0, 1, 1), (5, -2, 6, 3)]) == (0, -2, 6, 3)


def test_point_segment_dist_clamps_to_the_ends():
    """A balloon beyond a stroke's end is measured to the end point, not to the infinite line, or a stroke would 'reach' balloons it never touched."""
    assert point_segment_dist((5, 3), (0, 0), (10, 0)) == 3.0
    assert point_segment_dist((13, 4), (0, 0), (10, 0)) == 5.0
    assert point_segment_dist((3, 4), (0, 0), (0, 0)) == 5.0
