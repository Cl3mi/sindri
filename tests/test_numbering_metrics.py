"""Long jumps and path length (F1 registration): the measure of 'consecutive
numbers jumping across the sheet'."""
from app.eval.numbering_metrics import jump_stats


def test_counts_jumps_longer_than_the_fraction_of_the_diagonal():
    pts = [(0, 0), (10, 0), (100, 0), (100, 10)]        # one 90-long step
    s = jump_stats(pts, diagonal=100.0, frac=0.15)
    assert s == {"n": 4, "long_jumps": 1, "path": 110.0}


def test_fewer_than_two_points_have_no_jumps():
    assert jump_stats([(1, 1)], 100.0) == {"n": 1, "long_jumps": 0, "path": 0.0}


# --- F1.2: the next-balloon rank (search effort a long-jump count misses) ----

from app.eval.numbering_metrics import rank_stats  # noqa: E402


def test_rank_counts_the_other_balloons_closer_than_the_next_one():
    # 0 -> 1 is 10 away and (1, 0) is closer: rank 1. 1 -> 2 is 9 away and the
    # only other balloon, (0, 0), is 10 away: rank 0.
    s = rank_stats([(0, 0), (10, 0), (1, 0)])
    assert s == {"steps": 2, "rank_sum": 1, "rank_mean": 0.5, "rank_p90": 1,
                 "hard_steps": 0}


def test_hard_steps_have_rank_at_least_five_and_p90_is_nearest_rank():
    # Five balloons sit next to the origin; the walk starts there and jumps to
    # a far one: step 0 has rank 5 (hard).
    pts = [(0, 0)] + [(1 + k, 0) for k in range(5)] + [(100, 0)]
    # Order: origin, then the far point first, then the near ones.
    walk = [pts[0], pts[-1]] + pts[1:-1]
    # Ranks by hand: O->far 5 (n1..n5 are all closer), far->n1 4 (n2..n5),
    # then four unit steps with nobody strictly closer: [5, 4, 0, 0, 0, 0].
    # Nearest-rank p90 of 6 steps is the 6th smallest, 5.
    assert rank_stats(walk) == {"steps": 6, "rank_sum": 9, "rank_mean": 1.5, "rank_p90": 5,
                                "hard_steps": 1}


def test_no_steps_means_no_mean_and_no_p90():
    assert rank_stats([(1, 1)]) == {"steps": 0, "rank_sum": 0, "rank_mean": None,
                                    "rank_p90": None, "hard_steps": 0}
    assert rank_stats([]) == {"steps": 0, "rank_sum": 0, "rank_mean": None,
                              "rank_p90": None, "hard_steps": 0}


# --- F1.3b: does a view's order end back beside where it started? ------------

def test_closes_on_start_counts_multi_band_views_whose_end_meets_the_start():
    """The operator's complaint about v2 was the order 'jumping back to the
    start' at the end of a view; v4 spirals inward so it should end deep
    inside. Only views with >= 2 depth bands can tell the two apart (a ring
    has nowhere inward to go), so only they are eligible."""
    from app.eval.numbering_metrics import closes_on_start
    sq = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]
    views = [[0, 0, 1000, 1000]]
    # Outer band: depth 10 from the square's edge; inner band: depth 300.
    # w = 0.08 * 1000 = 80, so these are exactly two bands. Radius 0.10 * 1000 = 100.
    outer = [(100, 10), (990, 300), (990, 700), (500, 990), (10, 700), (40, 10)]
    inner = [(300, 500), (700, 500)]
    # Ends on (40, 10), 60 px from the first balloon (100, 10): closes.
    assert closes_on_start(outer[:5] + inner + [outer[5]], views, [sq], None) == \
        {"views": 1, "closes": 1}
    # Ends inside on (700, 500): its nearest first-three balloon, (990, 700),
    # is sqrt(290^2 + 200^2) = 352 px away: does not close.
    assert closes_on_start(outer + inner, views, [sq], None) == {"views": 1, "closes": 0}
    # One band only (a ring): not eligible, whatever the order.
    assert closes_on_start(outer, views, [sq], None) == {"views": 0, "closes": 0}
    assert closes_on_start(outer + inner, views, None, None) == {"views": 0, "closes": 0}


def test_closes_on_start_skips_small_views_title_rows_and_unusable_outlines():
    from app.eval.numbering_metrics import closes_on_start
    sq = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]
    views = [[0, 0, 1000, 1000]]
    outer = [(100, 10), (990, 300), (990, 700), (500, 990), (10, 700), (40, 10)]
    inner = [(300, 500), (700, 500)]
    seq = outer[:5] + inner + [outer[5]]
    # Fewer than min_n balloons in the view.
    assert closes_on_start(seq[:5], views, [sq], None) == {"views": 0, "closes": 0}
    # A stored glitch is not an outline (numbering falls back to v2 there too).
    assert closes_on_start(seq, views, [[[0, 0], [1, 1]]], None) == {"views": 0, "closes": 0}
    # Rows in the title box are never numbered by a view: dropping the inner
    # band into it leaves a one-band view.
    assert closes_on_start(seq, views, [sq], (250, 450, 750, 550)) == {"views": 0, "closes": 0}
