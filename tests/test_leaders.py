import random

import pytest

from app.pipeline.leaders import (LeaderGuard, leader_segment, segment_hits_box,
                                  segment_hits_circle, segments_cross)


def test_leader_segment_is_the_renderers():
    """Placement must check the leader the export DRAWS; a drifted copy would
    let a 'clean' spot render over a value. Pinned to ballooned_pdf's."""
    import fitz
    from app.pipeline.ballooned_pdf import _leader_segment
    rnd = random.Random(7)
    for _ in range(500):
        b = (rnd.uniform(0, 400), rnd.uniform(0, 400))
        x0, y0 = rnd.uniform(0, 400), rnd.uniform(0, 400)
        box = (x0, y0, x0 + rnd.uniform(1, 60), y0 + rnd.uniform(1, 30))
        r, m = rnd.uniform(3, 12), rnd.uniform(0, 4)
        ours = leader_segment(b, box, r, m)
        theirs = _leader_segment(fitz.Point(*b), box, r, m)
        if theirs is None:
            assert ours is None
        else:
            # approx cannot take nested tuples, so compare the flattened points.
            assert [*ours[0], *ours[1]] == pytest.approx(
                [theirs[0].x, theirs[0].y, theirs[1].x, theirs[1].y])


def test_crossing_is_proper_only():
    assert segments_cross((0, 0), (10, 10), (0, 10), (10, 0))          # an X
    assert not segments_cross((0, 0), (10, 0), (0, 5), (10, 5))        # parallel
    assert not segments_cross((0, 0), (10, 10), (10, 10), (20, 0))     # shared end


def test_segment_against_box_and_circle():
    assert segment_hits_box((0, 5), (20, 5), (8, 0, 12, 10))
    assert not segment_hits_box((0, 20), (20, 20), (8, 0, 12, 10))
    assert segment_hits_circle((0, 0), (20, 0), (10, 1), 2)
    assert not segment_hits_circle((0, 0), (20, 0), (10, 5), 2)


def _guard():
    # Two callouts side by side; radius 5, margin 1, reach 100.
    return LeaderGuard([(100, 100, 120, 110), (140, 100, 160, 110)], 5, 1, 100)


def test_guard_rejects_a_leader_over_another_value():
    g = _guard()
    # Bubble right of the second callout, leader to the FIRST runs across the second.
    assert not g.ok((200, 105), (100, 100, 120, 110))
    assert g.ok((110, 60), (100, 100, 120, 110))                      # straight above: clean


def test_guard_rejects_crossings_far_leaders_and_leaders_through_bubbles():
    g = _guard()
    g.add((150, 60), (140, 100, 160, 110))                            # leader down to box 2
    assert not g.ok((170, 60), (100, 100, 120, 110))                  # would cross it
    assert not g.ok((110, -200), (100, 100, 120, 110))                # longer than reach
    assert not g.ok((150, 80), (100, 100, 120, 110))                  # sits on box 2's leader


# F3.2 (ring-v3, design §2.1): overlapping callouts are one cluster for their
# own leader. A = (100,100,120,110); radius 5, margin 1, reach 100.
_A = (100, 100, 120, 110)


def test_cluster_rule_lets_a_leader_meet_an_overlapping_neighbour_inside_the_cluster():
    """N overlaps A, so every leader from the right ends inside N's grown box:
    ring-v2's guard refuses it at any distance; with the cluster rule the part
    of the leader inside the cluster may meet N (it is the value printed on
    top of A's own)."""
    n = (115, 100, 135, 110)
    plain = LeaderGuard([_A, n], 5, 1, 100)
    clustered = LeaderGuard([_A, n], 5, 1, 100, cluster=True)
    assert not plain.ok((140, 90), _A)
    assert clustered.ok((140, 90), _A)


def test_cluster_rule_still_rejects_a_non_overlapping_neighbour():
    g = LeaderGuard([(100, 100, 120, 110), (140, 100, 160, 110)], 5, 1, 100, cluster=True)
    assert not g.ok((200, 105), (100, 100, 120, 110))


def test_cluster_rule_rejects_a_neighbour_met_before_the_leader_enters_the_cluster():
    """N (tall, thin) touches A's grown box only at its foot. A leader from
    the upper right runs through N's upper part, leaves it, and only then
    reaches A: it crosses N's value away from the overlap, which nothing
    forces, so it is an obstacle like any other box."""
    n = (118, 40, 124, 101)
    g = LeaderGuard([_A, n], 5, 1, 100, cluster=True)
    assert not g.ok((150, 50), _A)
    # The same leader without N on the page is clean: N alone rejects it.
    assert LeaderGuard([_A], 5, 1, 100, cluster=True).ok((150, 50), _A)


def test_cluster_rule_keeps_every_other_check():
    """The exemption covers cluster BOXES only: crossings, reach and bubbles
    are judged exactly as in ring-v2."""
    n = (115, 100, 135, 110)
    g = LeaderGuard([_A, n], 5, 1, 100, cluster=True)
    g.leaders.append(((125, 60), (125, 120)))                      # a placed leader
    assert not g.ok((140, 90), _A)                                 # would cross it
    assert not LeaderGuard([_A, n], 5, 1, 5, cluster=True).ok((140, 90), _A)   # reach
    h = LeaderGuard([_A, n], 5, 1, 100, cluster=True)
    h.bubbles.append((128, 96))                                    # a bubble on the path
    assert not h.ok((140, 90), _A)


def test_cluster_copy_keeps_the_rule():
    g = LeaderGuard([_A, (115, 100, 135, 110)], 5, 1, 100, cluster=True)
    assert g.copy().ok((140, 90), _A)


def test_placement_margin_is_the_renderers():
    """The guard must keep leaders off a value by the clearance the export
    actually leaves; a different margin would let a 'clean' spot render over one."""
    from app.pipeline.ballooned_pdf import _MARGIN
    from app.pipeline.place import _LEADER_MARGIN_PT
    assert _LEADER_MARGIN_PT == _MARGIN


def test_guard_copy_is_independent():
    g = _guard()
    h = g.copy()
    h.add((150, 60), (140, 100, 160, 110))
    assert g.leaders == [] and len(h.leaders) == 1
