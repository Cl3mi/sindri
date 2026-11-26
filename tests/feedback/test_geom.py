from app.feedback.geom import (centre, contains, in_ellipse, inflate, point_rect_dist,
                               rect_rect_dist, segment_params, union)


def test_inflate_and_contains():
    r = inflate((10, 10, 20, 20), 2)
    assert r == (8, 8, 22, 22)
    assert contains(r, (8, 22)) and not contains(r, (7.9, 15))


def test_point_rect_dist_is_zero_inside_and_euclidean_outside():
    assert point_rect_dist((15, 15), (10, 10, 20, 20)) == 0
    assert point_rect_dist((23, 24), (10, 10, 20, 20)) == 5.0


def test_rect_rect_dist():
    assert rect_rect_dist((0, 0, 10, 10), (5, 5, 20, 20)) == 0
    assert rect_rect_dist((0, 0, 10, 10), (13, 14, 20, 20)) == 5.0


def test_ellipse_excludes_the_bbox_corner():
    r = (0, 0, 20, 10)
    assert in_ellipse(r, (10, 5)) and not in_ellipse(r, (1, 1))


def test_segment_params_finds_the_crossing_and_none_when_parallel():
    t, u = segment_params((0, 0), (10, 10), (0, 10), (10, 0))
    assert abs(t - 0.5) < 1e-9 and abs(u - 0.5) < 1e-9
    assert segment_params((0, 0), (10, 0), (0, 5), (10, 5)) is None


def test_centre_and_union():
    assert centre((0, 0, 10, 20)) == (5, 10)
    assert union([(0, 0, 1, 1), (5, -2, 6, 3)]) == (0, -2, 6, 3)
