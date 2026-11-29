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
