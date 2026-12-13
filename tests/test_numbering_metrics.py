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


# --- F3: metrics on PLACED bubbles (design §4) -------------------------------

def _row(bx, by, tx, ty, pos=1):
    from app.models import Characteristic
    return Characteristic(pos=pos, balloon_xy=(bx, by),
                          target_region=(tx - 1, ty - 1, tx + 1, ty + 1))


def test_leader_crossings_counts_crossing_pairs_only():
    from app.eval.numbering_metrics import leader_crossings
    crossed = [_row(0, 0, 10, 10), _row(10, 0, 0, 10)]     # an X
    apart = [_row(0, 0, 0, 10), _row(10, 0, 10, 10)]       # two parallels
    assert leader_crossings(crossed) == 1 and leader_crossings(apart) == 0


def test_touching_and_collinear_leaders_are_not_crossings():
    """Only a PROPER crossing makes the reviewer's eye follow the wrong leader;
    a shared endpoint, a T-touch or two leaders on one line are not that, and a
    tolerant test would count them on every densely ballooned sheet."""
    from app.eval.numbering_metrics import leader_crossings
    from app.models import Characteristic
    shared_end = [_row(0, 0, 10, 10), _row(10, 10, 20, 0)]
    t_touch = [_row(0, 0, 10, 0), _row(5, 0, 5, 10)]
    collinear = [_row(0, 0, 10, 0), _row(5, 0, 15, 0)]
    for rows in (shared_end, t_touch, collinear):
        assert leader_crossings(rows) == 0
    # A row without a bubble or a callout has no leader to cross.
    bare = [_row(0, 0, 10, 10), Characteristic(pos=2, target_region=(9, -1, 11, 1)),
            Characteristic(pos=3, balloon_xy=(0, 10))]
    assert leader_crossings(bare) == 0
    # Three mutually crossing leaders are three pairs.
    star = [_row(0, 5, 10, 5), _row(5, 0, 5, 10), _row(0, 0, 10, 10)]
    assert leader_crossings(star) == 3


def test_bubbles_on_ink_and_leader_length():
    import numpy as np
    from app.eval.numbering_metrics import bubbles_on_ink, leader_stats
    from app.models import Characteristic
    from app.pipeline.place import InkMap
    dark = np.zeros((100, 100), dtype=bool)
    dark[40:60, 40:60] = True
    rows = [Characteristic(pos=1, balloon_xy=(50, 50), target_region=(49, 79, 51, 81)),
            Characteristic(pos=2, balloon_xy=(10, 10), target_region=(9, 29, 11, 31))]
    assert bubbles_on_ink(rows, InkMap(dark, factor=1), r=5) == 1
    total, n = leader_stats(rows)
    assert n == 2 and total == 30 + 20
    # Unplaced rows count in neither.
    rows.append(Characteristic(pos=3, target_region=(0, 0, 2, 2)))
    assert bubbles_on_ink(rows, InkMap(dark, factor=1), r=5) == 1
    assert leader_stats(rows) == (total, 2)


def test_leader_ink_counts_leaders_that_meet_ink_not_cells():
    """The client complained about leaders over line work. A leader counts
    once however many ink cells it crosses; ink inside its own callout's box
    (grown by 2 cells, as _find_whitespace skips it) is not a crossing."""
    import numpy as np
    from app.eval.numbering_metrics import leader_ink
    from app.models import Characteristic
    from app.pipeline.place import InkMap
    dark = np.zeros((200, 200), dtype=bool)
    dark[:, 90:110] = True                                  # a thick vertical band
    rows = [Characteristic(pos=1, balloon_xy=(50, 50), target_region=(145, 45, 155, 55)),
            Characteristic(pos=2, balloon_xy=(150, 150), target_region=(170, 145, 180, 155)),
            Characteristic(pos=3, balloon_xy=(20, 100), target_region=(95, 95, 105, 105)),
            Characteristic(pos=4, target_region=(145, 175, 155, 185))]
    assert leader_ink(rows, InkMap(dark, factor=3)) == 1


# --- F3.1: leaders over values, far leaders, forced rows in overlap ---------

def _idrow(id, bx, by, box, pos=1):
    from app.models import Characteristic
    return Characteristic(id=id, pos=pos, balloon_xy=(bx, by), target_region=box)


def test_leaders_over_values_counts_a_leader_that_meets_another_callout():
    """ring-v2's promise is that no leader runs over another value; the old
    centre-to-centre crossings cannot see a leader that skims a neighbour's
    box without meeting its leader."""
    from app.eval.numbering_metrics import leaders_over_values
    a_far = _idrow("a", 0, 0, (9, -1, 11, 1))
    b = _idrow("b", 5, 10, (4, -1, 6, 1), pos=2)
    # a's leader runs along y=0 straight through b's callout; b's own does not
    # touch a's box or bubble.
    assert leaders_over_values([a_far, b], 1.0, 0.0) == 1
    a_clear = _idrow("a", 0, 10, (9, -1, 11, 1))
    assert leaders_over_values([a_clear, b], 1.0, 0.0) == 0


def test_leaders_over_values_also_counts_another_rows_bubble_and_counts_a_leader_once():
    from app.eval.numbering_metrics import leaders_over_values
    a = _idrow("a", 0, 0, (19, -1, 21, 1))
    # b's bubble sits on a's path and its box does too: a is counted once.
    b = _idrow("b", 10, 0, (9, -1, 11, 1), pos=2)
    assert leaders_over_values([a, b], 1.0, 0.0) == 1
    # Only a bubble in the way (b's callout is elsewhere).
    b2 = _idrow("b", 10, 0, (9, 30, 11, 32), pos=2)
    assert leaders_over_values([a, b2], 1.0, 0.0) == 1


def test_leaders_over_values_margin_grows_the_callouts():
    from app.eval.numbering_metrics import leaders_over_values
    a = _idrow("a", 0, 0, (19, -1, 21, 1))
    b = _idrow("b", 5, 10, (4, 2.5, 6, 4), pos=2)     # 1.5 above a's line
    assert leaders_over_values([a, b], 1.0, 0.0) == 0
    assert leaders_over_values([a, b], 1.0, 3.0) == 1


def test_skip_ids_drop_leader_owners_but_keep_their_boxes_as_obstacles():
    from app.eval.numbering_metrics import leaders_over_values
    a = _idrow("a", 0, 0, (9, -1, 11, 1))
    b = _idrow("b", 5, 10, (4, -1, 6, 1), pos=2)
    # e's leader runs left along y=0 over a's AND b's callouts.
    e = _idrow("e", 20, 0, (-6, -1, -4, 1), pos=3)
    assert leaders_over_values([a, b, e], 1.0, 0.0) == 2          # a's and e's
    # a is forced: its own leader is not counted, but its box still obstructs e.
    assert leaders_over_values([a, b, e], 1.0, 0.0, skip_ids={"a"}) == 1


def test_rows_without_a_bubble_or_callout_have_no_leader_over_values():
    from app.eval.numbering_metrics import leaders_over_values
    from app.models import Characteristic
    a = _idrow("a", 0, 0, (9, -1, 11, 1))
    no_bubble = Characteristic(id="x", pos=2, target_region=(4, -1, 6, 1))
    no_box = Characteristic(id="y", pos=3, balloon_xy=(5, 5))
    # No bubble: no leader and no bubble obstacle, but the box is still a value.
    assert leaders_over_values([a, no_bubble], 1.0, 0.0) == 1
    # No callout: no leader owner; its bubble is off a's path.
    assert leaders_over_values([a, no_box], 1.0, 0.0) == 0


def test_over_callouts_counts_boxes_only_where_over_values_also_counts_bubbles():
    """Design §4 term 1 is about callout boxes; the plan widened over_values to
    bubbles. Reporting both lets the term be read exactly as registered."""
    from app.eval.numbering_metrics import leaders_over_callouts, leaders_over_values
    a = _idrow("a", 0, 0, (19, -1, 21, 1))
    b = _idrow("b", 10, 0, (9, 30, 11, 32), pos=2)    # b's bubble on a's path, box not
    assert leaders_over_values([a, b], 1.0, 0.0) == 1
    assert leaders_over_callouts([a, b], 1.0, 0.0) == 0
    # A box in the way counts in both, and skip_ids keep their semantics.
    c = _idrow("c", 10, 20, (9, -1, 11, 1), pos=3)
    assert leaders_over_callouts([a, c], 1.0, 0.0) == 1
    assert leaders_over_callouts([a, c], 1.0, 0.0, skip_ids={"a"}) == 0


def test_rows_with_the_very_same_box_do_not_obstruct_each_other():
    """Mirrors LeaderGuard.ok, which exempts other boxes EQUAL to the own box:
    two rows on one callout are one value, so neither leader runs over it."""
    from app.eval.numbering_metrics import leaders_over_callouts, leaders_over_values
    a = _idrow("a", 0, 0, (9, -1, 11, 1))
    b = _idrow("b", 0, 30, (9, -1, 11, 1), pos=2)
    assert leaders_over_values([a, b], 1.0, 0.0) == 0
    assert leaders_over_callouts([a, b], 1.0, 0.0) == 0


def test_a_blank_id_is_never_a_skip_or_forced_id():
    """Characteristic.id defaults to "": a blank in the skip set would silence
    every blank-id row, so it is dropped before use."""
    from app.eval.numbering_metrics import (forced_overlapped, leaders_over_callouts,
                                            leaders_over_values)
    a = _idrow("", 0, 0, (9, -1, 11, 1))
    b = _idrow("", 5, 10, (4, -1, 6, 1), pos=2)
    assert leaders_over_values([a, b], 1.0, 0.0, skip_ids=[""]) == 1
    assert leaders_over_callouts([a, b], 1.0, 0.0, skip_ids=[""]) == 1
    o1 = _idrow("", 0, 0, (0, 0, 10, 10))
    o2 = _idrow("", 0, 0, (8, 8, 20, 20), pos=2)
    assert forced_overlapped([o1, o2], 0.0, [""]) == 0


def test_far_leaders_counts_segments_longer_than_reach():
    from app.eval.numbering_metrics import far_leaders
    long_ = _idrow("a", 0, 0, (99, -1, 101, 1))
    short = _idrow("b", 0, 50, (9, 49, 11, 51), pos=2)
    assert far_leaders([long_, short], 1.0, 0.0, 50.0) == 1
    assert far_leaders([long_, short], 1.0, 0.0, 500.0) == 0


def test_forced_overlapped_counts_forced_rows_whose_callout_meets_a_neighbours():
    from app.eval.numbering_metrics import forced_overlapped
    a = _idrow("a", 0, 0, (0, 0, 10, 10))
    b = _idrow("b", 0, 0, (8, 8, 20, 20), pos=2)
    c = _idrow("c", 0, 0, (100, 100, 110, 110), pos=3)
    rows = [a, b, c]
    assert forced_overlapped(rows, 0.0, {"a", "b", "c"}) == 2
    assert forced_overlapped(rows, 0.0, {"c"}) == 0
    assert forced_overlapped(rows, 0.0, {"a"}) == 1
    # The margin alone can make two near callouts overlap.
    d = _idrow("d", 0, 0, (11, 0, 20, 10), pos=4)
    assert forced_overlapped([a, d], 0.0, {"a"}) == 0
    assert forced_overlapped([a, d], 1.0, {"a"}) == 1


# --- F3.2: ring-v3's cluster exemption and far leaders past 240 pt -----------

def test_cluster_option_mirrors_the_guard_on_an_overlapping_neighbour():
    """A ring-v3 leader the guard accepted (it meets an overlapping
    neighbour only inside the cluster) must not be counted over a callout,
    or the keep rule's term 2 would count the very leaders ring-v3 allows.
    Same geometry as tests/test_leaders.py's cluster cases."""
    from app.eval.numbering_metrics import leaders_over_callouts, leaders_over_values
    from app.pipeline.leaders import LeaderGuard
    a = _idrow("a", 140, 90, (100, 100, 120, 110))
    n = _idrow("n", 125, 200, (115, 100, 135, 110), pos=2)   # its bubble far below
    assert LeaderGuard([a.target_region, n.target_region], 5, 1, 100, cluster=True).ok(
        a.balloon_xy, a.target_region)
    assert leaders_over_callouts([a], 5, 1) == 0                   # alone: nothing to meet
    assert leaders_over_callouts([a, n], 5, 1, skip_ids={"n"}) == 1
    assert leaders_over_callouts([a, n], 5, 1, skip_ids={"n"}, cluster=True) == 0
    assert leaders_over_values([a, n], 5, 1, skip_ids={"n"}, cluster=True) == 0


def test_cluster_option_still_counts_a_neighbour_met_before_the_cluster():
    from app.eval.numbering_metrics import leaders_over_callouts
    a = _idrow("a", 150, 50, (100, 100, 120, 110))
    n = _idrow("n", 300, 300, (118, 40, 124, 101), pos=2)
    assert leaders_over_callouts([a, n], 5, 1, skip_ids={"n"}, cluster=True) == 1


def test_cluster_option_still_counts_a_non_overlapping_callout_and_bubbles():
    from app.eval.numbering_metrics import leaders_over_callouts, leaders_over_values
    a = _idrow("a", 0, 0, (19, -1, 21, 1))
    c = _idrow("c", 10, 20, (9, -1, 11, 1), pos=2)
    assert leaders_over_callouts([a, c], 1.0, 0.0, skip_ids={"c"}, cluster=True) == 1
    b = _idrow("b", 10, 0, (9, 30, 11, 32), pos=2)               # a bubble on a's path
    assert leaders_over_values([a, b], 1.0, 0.0, skip_ids={"b"}, cluster=True) == 1


def test_far_leaders_skips_forced_rows():
    """far_leaders_240 counts NON-forced leaders (keep rule term 4): a forced
    row's leader is the documented last resort."""
    from app.eval.numbering_metrics import far_leaders
    long_ = _idrow("a", 0, 0, (99, -1, 101, 1))
    short = _idrow("b", 0, 50, (9, 49, 11, 51), pos=2)
    assert far_leaders([long_, short], 1.0, 0.0, 50.0, skip_ids={"a"}) == 0
    assert far_leaders([long_, short], 1.0, 0.0, 50.0, skip_ids=[""]) == 1
