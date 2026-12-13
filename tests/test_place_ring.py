import math

import numpy as np
import pytest

from app.models import Characteristic
from app.pipeline.place import InkMap, place_balloons

DPI = 300
SQ = [[500, 500], [1500, 500], [1500, 1500], [500, 1500]]
VIEWS = [[500, 500, 1500, 1500]]


def _c(pos, x, y):
    return Characteristic(pos=pos, id=f"r{pos}",
                          target_region=(x - 20, y - 10, x + 20, y + 10))


def _rows():
    # Outer band: just inside each edge, numbered clockwise from the top;
    # one inner callout at the centre.
    return [_c(1, 800, 530), _c(2, 1470, 900), _c(3, 1100, 1470), _c(4, 530, 1100),
            _c(5, 1000, 1000)]


def test_outer_band_bubbles_go_outside_the_outline_in_number_order():
    rows, stats = _rows(), {}
    place_balloons(rows, dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], stats=stats)
    b = {r.pos: r.balloon_xy for r in rows}
    assert b[1][1] < 500 and b[2][0] > 1500 and b[3][1] > 1500 and b[4][0] < 500
    assert 500 < b[5][0] < 1500 and 500 < b[5][1] < 1500     # inner: stays inside
    assert stats["ring_bubbles"] == 4 and stats["ring_fallback"] == 0
    # Going clockwise round the square (atan2 grows clockwise on screen, y
    # down), the ring reads in number order, cyclically from pos 1.
    ang = {p: math.atan2(b[p][1] - 1000, b[p][0] - 1000) for p in (1, 2, 3, 4)}
    turn = [(ang[p] - ang[1]) % (2 * math.pi) for p in (1, 2, 3, 4)]
    assert turn == sorted(turn)


def test_nearest_placement_is_today_s_placement():
    a, b = _rows(), _rows()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    place_balloons(a, dpi=DPI, ink=ink, views=VIEWS, outlines=[SQ], placement="nearest")
    place_balloons(b, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]


def test_without_outlines_placement_is_unchanged():
    a, b = _rows(), _rows()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    place_balloons(a, dpi=DPI, ink=ink, views=VIEWS, outlines=None)
    place_balloons(b, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]


def test_a_blocked_ring_falls_back_and_is_counted():
    """Ink everywhere outside the part: no ring spot is blank, so each outer
    balloon is placed by today's search instead -- never left unplaced."""
    dark = np.ones((2000, 2000), dtype=bool)
    dark[500:1500, 500:1500] = False
    rows, stats = _rows(), {}
    place_balloons(rows, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ], stats=stats)
    assert stats["ring_bubbles"] == 0 and stats["ring_fallback"] == 4
    assert all(r.balloon_xy is not None for r in rows)


def test_a_bunched_run_sits_in_one_straight_row():
    """d = 2r + clearance (design §2.2): spaced exactly one `_is_clear`
    diameter apart, neighbours in a pooled block would collide by a few ulps
    under its strict `<`, and every second one would be nudged out -- a zigzag
    row. With the clearance in d they all keep the ring's offset.

    Pinned on ring-v1: these callout boxes overlap each other (20 px apart, 40
    wide), so under ring-v2 every inner leader meets a neighbour's box and the
    guard hugs those balloons instead; the spacing rule is ring-v1's."""
    rows = [_c(i + 1, 950 + 20 * i, 530) for i in range(6)]
    stats = {}
    place_balloons(rows, dpi=DPI, short_side_pt=595,
                   ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], placement="ring-v1", stats=stats)
    ys = [r.balloon_xy[1] for r in rows]
    assert ys == [pytest.approx(ys[0])] * 6
    assert stats["ring_bubbles"] == 6


# A U whose notch (x 970..1030, from the top edge down to y 1000) is 60 px
# wide: narrower than pad + gap (44 + 29 px at 300 dpi on A4), so a ring spot
# pushed off the notch wall crosses the notch into the part's other arm.
U = [[500, 500], [970, 500], [970, 1000], [1030, 1000], [1030, 500],
     [1500, 500], [1500, 1500], [500, 1500]]


def test_a_ring_spot_never_crosses_a_narrow_slot_into_its_own_part():
    from app.pipeline.numbering import _inside_poly
    rows, stats = [_c(1, 955, 750)], {}
    place_balloons(rows, dpi=DPI, short_side_pt=595,
                   ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[U], stats=stats)
    if stats["ring_bubbles"]:
        assert not _inside_poly(rows[0].balloon_xy, U)
    else:
        assert stats["ring_fallback"] == 1


def test_a_ring_spot_never_sits_inside_a_neighbouring_view():
    from app.pipeline.numbering import _inside_poly
    a = [[500, 500], [1000, 500], [1000, 1000], [500, 1000]]
    b = [[1050, 500], [1550, 500], [1550, 1000], [1050, 1000]]
    rows, stats = [_c(1, 750, 530), _c(2, 980, 750), _c(3, 750, 970)], {}
    place_balloons(rows, dpi=DPI, short_side_pt=595,
                   ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=[[500, 500, 1000, 1000], [1050, 500, 1550, 1000]],
                   outlines=[a, b], stats=stats)
    assert stats["ring_bubbles"] >= 2              # the free edges keep their ring
    assert not any(_inside_poly(r.balloon_xy, b) for r in rows)


def test_a_view_whose_ring_fails_leaves_the_other_views_ring(monkeypatch):
    """Never fatal PER VIEW (design §2.6): one view's failure places that
    view's balloons by today's rule; the other view keeps its ring."""
    import app.pipeline.ring as ring
    a = [[200, 200], [700, 200], [700, 700], [200, 700]]
    b = [[1200, 1200], [1700, 1200], [1700, 1700], [1200, 1700]]
    real = ring.ring_targets

    def flaky(points, poly, *args, **kw):
        if poly[0][0] == 1200:
            raise RuntimeError("view 1 breaks")
        return real(points, poly, *args, **kw)

    monkeypatch.setattr(ring, "ring_targets", flaky)
    rows, stats = [_c(1, 450, 230), _c(2, 670, 450), _c(3, 1450, 1230), _c(4, 1670, 1450)], {}
    place_balloons(rows, dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=[[200, 200, 700, 700], [1200, 1200, 1700, 1700]],
                   outlines=[a, b], stats=stats)
    by = {r.pos: r.balloon_xy for r in rows}
    assert by[1][1] < 200 and by[2][0] > 700        # view 0: on its ring
    assert stats["ring_bubbles"] == 2 and stats["ring_fallback"] == 0
    assert all(r.balloon_xy is not None for r in rows)


def test_a_broken_ring_pass_never_fails_placement(monkeypatch):
    import app.pipeline.ring as ring
    monkeypatch.setattr(ring, "ring_targets", lambda *a, **k: 1 / 0)
    a, b = _rows(), _rows()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    place_balloons(a, dpi=DPI, ink=ink, views=VIEWS, outlines=[SQ])
    place_balloons(b, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]


# --- F3.1: ring-v2, leaders that never cross or run over a value ------------


def _crossings_and_over(rows, r, m):
    """Proper leader crossings and leaders over another callout/bubble, with
    the export's own leader segments (the guard's definitions)."""
    from app.pipeline.leaders import leader_segment, segment_hits_box, segment_hits_circle, segments_cross
    segs = [(c, leader_segment(c.balloon_xy, c.target_region, r, m)) for c in rows]
    segs = [(c, s) for c, s in segs if s is not None]
    cross = sum(1 for i, (_, a) in enumerate(segs) for _, b in segs[i + 1:]
                if segments_cross(a[0], a[1], b[0], b[1]))
    over = 0
    for c, s in segs:
        for d in rows:
            if d is c:
                continue
            g = (d.target_region[0] - m, d.target_region[1] - m,
                 d.target_region[2] + m, d.target_region[3] + m)
            if segment_hits_box(s[0], s[1], g) or segment_hits_circle(s[0], s[1], d.balloon_xy, r):
                over += 1
                break
    return cross, over


def _crowded():
    """Callouts bunched under the top edge with one far right. ring-v1 gives 0
    crossings and 7 leaders over values here. The callouts OVERLAP (15 px apart,
    40 wide), so no leader to a middle one can clear its neighbours and ring-v2
    forces those rows: the case where forced rows are excluded and the others
    must be clean. The fixtures below exercise the guard without forcing."""
    xs = [700, 715, 730, 745, 760, 775, 790, 805]
    return [_c(i + 1, x, 530) for i, x in enumerate(xs)] + [_c(9, 1470, 700)]


def test_ring_v2_leaves_no_crossing_and_no_leader_over_a_value():
    from app.pipeline.balloon_style import style_for_page
    rows, stats = _crowded(), {}
    place_balloons(rows, dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], placement="ring-v2", stats=stats)
    r = style_for_page(None).radius_pt * DPI / 72.0
    forced = stats["forced_ids"]
    checked = [c for c in rows if c.id not in forced]
    cross, over = _crossings_and_over(checked, r, 2.5 * DPI / 72.0)
    assert cross == 0 and over == 0
    assert all(c.balloon_xy is not None for c in rows)


def test_ring_v2_keeps_every_leader_within_reach_of_its_callout():
    from app.pipeline.balloon_style import style_for_page
    from app.pipeline.leaders import leader_segment
    rows = _crowded()
    place_balloons(rows, dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], placement="ring-v2")
    r = style_for_page(None).radius_pt * DPI / 72.0
    for c in rows:
        s = leader_segment(c.balloon_xy, c.target_region, r, 2.5 * DPI / 72.0)
        assert s is None or math.dist(s[0], s[1]) <= 120 * DPI / 72.0 + 1e-6


def test_nearest_is_unchanged_by_ring_v2():
    """nearest is the control ring-v2 is measured against, so it must not move
    (ring-v1's exact pin is test_ring_v1_reproduces_f3_exactly)."""
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    c, d = _rows(), _rows()
    place_balloons(c, dpi=DPI, ink=ink, views=VIEWS, outlines=[SQ], placement="nearest")
    place_balloons(d, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in c] == [r.balloon_xy for r in d]


# balloon_xy of placement="ring" on the day ring-v2 was added (F3's ring-v1),
# captured from the code before the change.
_RING_V1_ROWS = [(800.0, 420.8333333333333), (1579.1666666666667, 900.0),
                 (1100.0, 1579.1666666666667), (420.8333333333333, 1100.0),
                 (954.6431639747703, 921.439655533732)]
_RING_V1_CROWDED = [(420.8333333333333, 641.25), (420.8333333333333, 528.75),
                    (583.75, 420.8333333333333), (696.25, 420.8333333333333),
                    (808.75, 420.8333333333333), (921.25, 420.8333333333333),
                    (1033.75, 420.8333333333333), (1146.25, 420.8333333333333),
                    (1579.1666666666667, 700.0)]


def test_ring_v1_reproduces_f3_exactly():
    """ring-v1 must stay what F3 measured."""
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    for make, want in ((_rows, _RING_V1_ROWS), (_crowded, _RING_V1_CROWDED)):
        rows = make()
        place_balloons(rows, dpi=DPI, ink=ink, views=VIEWS, outlines=[SQ], placement="ring-v1")
        assert [tuple(map(float, r.balloon_xy)) for r in rows] == want


def _inked_page():
    """A drawing with line work: the part's outline 4 px thick, five hatch
    lines in the band above the part (where its top ring sits) and one
    vertical line right of it. Dense enough that ring-v2 forces rows."""
    d = np.zeros((2000, 2000), dtype=bool)
    d[498:502, 500:1500] = True
    d[1498:1502, 500:1500] = True
    d[500:1500, 498:502] = True
    d[500:1500, 1498:1502] = True
    for y in range(300, 480, 40):
        d[y:y + 2, 300:1700] = True
    d[:, 1700:1702] = True
    return d


def _dense():
    return _crowded() + [_c(10, 1000, 1000), _c(11, 530, 900), _c(12, 1100, 1470)]


# balloon_xy of placement="ring-v2" on the day ring-v3 was added (F3.1's rule),
# captured from the code before the change.
_RING_V2_ROWS = _RING_V1_ROWS
_RING_V2_CROWDED = [(420.8333333333333, 641.25), (647.86, 472.86), (730.0, 606.6666666666666),
                    (677.86, 472.86), (692.86, 472.86), (842.14, 472.86),
                    (857.14, 587.14), (1146.25, 420.8333333333333),
                    (1579.1666666666667, 700.0)]
_RING_V2_DENSE_INKED = [(420.8333333333333, 641.25), (647.86, 472.86),
                        (730.0, 606.6666666666666), (677.86, 472.86), (692.86, 472.86),
                        (842.14, 587.14), (857.14, 472.86), (1146.25, 245.83333333333331),
                        (1579.1666666666667, 700.0), (954.6431639747703, 921.439655533732),
                        (575.3568360252295, 821.439655533732),
                        (1054.6431639747705, 1391.4396555337319)]


def test_ring_v2_reproduces_f31_exactly():
    """ring-v2 must stay what F3.1 measured."""
    blank = np.zeros((2000, 2000), dtype=bool)
    for make, dark, want in ((_rows, blank, _RING_V2_ROWS),
                             (_crowded, blank, _RING_V2_CROWDED),
                             (_dense, _inked_page(), _RING_V2_DENSE_INKED)):
        rows, stats = make(), {}
        place_balloons(rows, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ],
                       placement="ring-v2", stats=stats)
        assert [tuple(map(float, r.balloon_xy)) for r in rows] == want
        assert stats["forced_ids"] == ([] if make is _rows else
                                       ["r2", "r3", "r4", "r5", "r6", "r7"])


# --- F3.2: ring-v3, bubbles never on lines ----------------------------------


def test_ring_v3_cluster_rule_places_most_overlapped_callouts():
    """design §2.1: _crowded()'s callouts overlap, so ring-v2 forces every
    middle one (no leader avoids a neighbour's grown box). Under ring-v3 the
    neighbours are the callout's cluster, and those leaders become legal."""
    blank = np.zeros((2000, 2000), dtype=bool)
    counts = {}
    for mode in ("ring-v2", "ring-v3"):
        rows, stats = _crowded(), {}
        place_balloons(rows, dpi=DPI, ink=InkMap(blank), views=VIEWS, outlines=[SQ],
                       placement=mode, stats=stats)
        counts[mode] = stats["forced"]
    assert counts["ring-v2"] == 6
    assert counts["ring-v3"] == 0, counts           # 6 -> 0 when this was written


def _pad():
    from app.pipeline.balloon_style import style_for_page
    return style_for_page(None).radius_pt * DPI / 72.0 + 3.0 * DPI / 72.0


def _off_ink(rows, dark, skip=()):
    """Rows (not in `skip`) whose bubble's padded circle box holds ink."""
    ink, p = InkMap(dark), _pad()
    return [c.id for c in rows if c.id not in skip
            and ink.ink_in((c.balloon_xy[0] - p, c.balloon_xy[1] - p,
                            c.balloon_xy[0] + p, c.balloon_xy[1] + p)) > 0]


def _one_blank_200pt_away():
    """All ink but a 200 px square whose centre is 200 pt right of the callout:
    no blank spot within the normal 120 pt, one within the stretched 240."""
    dark = np.ones((2000, 2000), dtype=bool)
    cx = 600 + round(200 * DPI / 72.0)
    dark[900:1100, cx - 100:cx + 100] = False
    return dark, [_c(1, 600, 1000)]


def test_ring_v3_stretches_a_leader_to_reach_whitespace():
    """design §2.2 step 1: before giving up on whitespace, the same guarded
    search runs with reach 240 pt (operator: a longer leader first)."""
    dark, rows = _one_blank_200pt_away()
    stats = {}
    place_balloons(rows, dpi=DPI, ink=InkMap(dark), placement="ring-v3", stats=stats)
    assert stats["stretched"] == 1 and stats["forced"] == 0 and stats["forced_on_ink"] == 0
    assert _off_ink(rows, dark) == []
    # ring-v2 had no such step: the same row is hugged on ink.
    v2, s2 = [_c(1, 600, 1000)], {}
    place_balloons(v2, dpi=DPI, ink=InkMap(dark), placement="ring-v2", stats=s2)
    assert s2["forced"] == 1 and _off_ink(v2, dark) == ["r1"]


def test_ring_v3_prefers_a_blank_spot_with_an_unchecked_leader_to_a_hug():
    """design §2.2 step 2: a callout whose every clean leader is blocked (here
    by a tall callout between it and the only whitespace) still gets a bubble
    on whitespace; it is counted forced, not forced_on_ink."""
    dark = np.ones((2000, 2000), dtype=bool)
    dark[900:1100, 800:1000] = False                 # the only blank area
    a = _c(1, 600, 1000)
    b = Characteristic(pos=2, id="r2", target_region=(740, 700, 760, 1300))
    # b does not overlap a even grown, so no cluster exempts it: every leader
    # from the blank area to a runs over b's value.
    rows, stats = [a, b], {}
    place_balloons(rows, dpi=DPI, ink=InkMap(dark), placement="ring-v3", stats=stats)
    assert "r1" in stats["forced_ids"] and "r1" not in stats["forced_on_ink_ids"]
    assert "r1" not in _off_ink(rows, dark)


def test_ring_v3_hugs_on_ink_only_when_no_blank_spot_exists():
    dark = np.ones((2000, 2000), dtype=bool)
    rows, stats = _rows(), {}
    place_balloons(rows, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ],
                   placement="ring-v3", stats=stats)
    assert stats["forced_on_ink"] == stats["forced"] == len(rows)
    assert stats["forced_on_ink_ids"] == stats["forced_ids"] == [c.id for c in rows]
    assert stats["stretched"] == 0


def test_an_unchecked_blank_spot_prefers_a_leader_that_crosses_none():
    """Review M3: with the leader checks dropped, a blank spot whose own
    leader crosses no placed leader still beats a nearer one whose leader
    does. Two blank pockets behind a tall callout (so no leader to either is
    clean); a delivered leader cuts the way to the nearer pocket only."""
    from app.pipeline.leaders import leader_segment, segments_cross
    dark = np.ones((2000, 2000), dtype=bool)
    dark[900:1100, 800:1000] = False                 # nearer pocket
    dark[1150:1350, 800:1000] = False                # farther pocket
    a = _c(1, 600, 1000)
    b = Characteristic(pos=2, id="r2", target_region=(740, 700, 760, 1300))
    prior = Characteristic(pos=9, id="p", target_region=(770, 1060, 790, 1080))
    prior.balloon_xy = (780, 880)                    # its leader runs down x = 780
    stats = {}
    place_balloons([a, b], dpi=DPI, ink=InkMap(dark), placement="ring-v3",
                   stats=stats, prior=[prior])
    r, m = _r_m()
    assert "r1" in stats["forced_ids"] and "r1" not in _off_ink([a], dark)
    own = leader_segment(a.balloon_xy, a.target_region, r, m)
    theirs = leader_segment(prior.balloon_xy, prior.target_region, r, m)
    assert not segments_cross(*own, *theirs)
    assert a.balloon_xy[1] > 1100                    # it took the farther pocket


def test_a_hug_that_lands_on_whitespace_is_not_counted_on_ink():
    """The ray search samples 18 directions at pad/2 steps, so a blank pocket
    can hold the hug's up-left spot while no search point fits in it. That
    hug is forced but readable: forced_on_ink must say what is on the page,
    not which step placed the bubble."""
    r, _ = _r_m()
    k = (r + 14.0 * 0.5 * DPI / 72.0) * 0.7071
    rows, stats = [_c(1, 1000, 1000)], {}
    hx, hy = rows[0].target_region[0] - k, rows[0].target_region[1] - k
    p = _pad() + 3                                  # a cell's worth of slack
    dark = np.ones((2000, 2000), dtype=bool)
    dark[int(hy - p):int(hy + p) + 1, int(hx - p):int(hx + p) + 1] = False
    place_balloons(rows, dpi=DPI, ink=InkMap(dark), placement="ring-v3", stats=stats)
    assert rows[0].balloon_xy == pytest.approx((hx, hy))        # the hug's own spot
    assert stats["forced"] == 1 and _off_ink(rows, dark) == []
    assert stats["forced_on_ink"] == 0 and stats["forced_on_ink_ids"] == []


def test_ring_v3_on_a_blank_page_forces_and_stretches_nothing():
    for make in (_rows, _crowded, _dense):
        rows, stats = make(), {}
        place_balloons(rows, dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                       views=VIEWS, outlines=[SQ], placement="ring-v3", stats=stats)
        assert stats["forced"] == 0 and stats["stretched"] == 0, make.__name__


def test_ring_v3_bubbles_are_off_ink_unless_counted_forced_on_ink():
    """The operator's rule (design §1): a bubble on a line is never silent."""
    dark, single = _one_blank_200pt_away()
    for make, page, kw in ((_dense, _inked_page(), dict(views=VIEWS, outlines=[SQ])),
                           (_rows, _inked_page(), dict(views=VIEWS, outlines=[SQ])),
                           (lambda: [_c(1, 600, 1000)], dark, {})):
        rows, stats = make(), {}
        place_balloons(rows, dpi=DPI, ink=InkMap(page), placement="ring-v3",
                       stats=stats, **kw)
        assert _off_ink(rows, page, skip=set(stats["forced_on_ink_ids"])) == []


def test_ring_v3_non_forced_leaders_are_clean_by_the_cluster_metric():
    """Keep-rule term 2 (design §4) measures ring-v3 with the cluster
    exemption; the guard and the metric share one helper, so every non-forced
    ring-v3 leader must count 0 there, crossings included."""
    from app.eval.numbering_metrics import leaders_over_callouts, leaders_over_values
    r, m = _r_m()
    for make, dark in ((_crowded, np.zeros((2000, 2000), dtype=bool)),
                       (_dense, _inked_page()), (_dense, np.zeros((2000, 2000), dtype=bool))):
        rows, stats = make(), {}
        place_balloons(rows, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ],
                       placement="ring-v3", stats=stats)
        skip = set(stats["forced_ids"])
        assert leaders_over_callouts(rows, r, m, skip_ids=skip, cluster=True) == 0
        assert leaders_over_values(rows, r, m, skip_ids=skip, cluster=True) == 0
        checked = [c for c in rows if c.id not in skip]
        assert _crossings_and_over(checked, r, m)[0] == 0


def test_every_mode_reports_the_ring_v3_counts():
    for mode in ("nearest", "ring-v1", "ring-v2", "ring-v3"):
        stats = {}
        place_balloons(_rows(), dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                       views=VIEWS, outlines=[SQ], placement=mode, stats=stats)
        assert stats["stretched"] == 0 and stats["forced_on_ink"] == 0
        assert stats["forced_on_ink_ids"] == []


def test_ring_v2_last_resort_hugs_the_callout_and_is_counted():
    """Ink everywhere but the callouts' own neighbourhood: nothing passes, so
    every balloon hugs its callout (operator: line work allowed) and counts."""
    dark = np.ones((2000, 2000), dtype=bool)
    rows, stats = _rows(), {}
    place_balloons(rows, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ],
                   placement="ring-v2", stats=stats)
    assert stats["forced"] == len(rows) == len(stats["forced_ids"])
    for c in rows:
        x0, y0, x1, y1 = c.target_region
        bx, by = c.balloon_xy
        # Hugging: at 300 dpi the hug distance is r + lead ~ 37.5 + 29 px.
        assert x0 - 80 <= bx <= x1 + 80 and y0 - 80 <= by <= y1 + 80


def test_ring_alias_is_the_shipped_rule_and_unknown_modes_refuse():
    from app.pipeline.ring import PLACEMENT
    assert PLACEMENT == "ring-v3"
    for make, dark in ((_rows, np.zeros((2000, 2000), dtype=bool)), (_dense, _inked_page())):
        a, b = make(), make()
        place_balloons(a, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ],
                       placement="ring")
        place_balloons(b, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ],
                       placement="ring-v3")
        assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]
    with pytest.raises(ValueError):
        place_balloons(_rows(), dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                       placement="sideways")


def _r_m():
    from app.pipeline.balloon_style import style_for_page
    return style_for_page(None).radius_pt * DPI / 72.0, 2.5 * DPI / 72.0


def _placed(rows, mode, **kw):
    stats = {}
    place_balloons(rows, dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], placement=mode, stats=stats, **kw)
    return stats


def test_ring_v2_removes_a_crossing_ring_v1_makes():
    """Callouts that do not overlap (even grown by the margin), where ring-v1's
    leaders cross: ring-v2 must leave none, and without forcing anything."""
    make = lambda: [_c(1, 1421, 611), _c(2, 632, 535), _c(3, 577, 582)]
    r, m = _r_m()
    v1 = make()
    _placed(v1, "ring-v1")
    assert _crossings_and_over(v1, r, m)[0] >= 1          # the fixture still bites
    v2 = make()
    stats = _placed(v2, "ring-v2")
    assert _crossings_and_over(v2, r, m) == (0, 0)
    assert stats["forced"] == 0


def test_ring_v2_removes_a_leader_over_a_value_ring_v1_makes():
    make = lambda: [_c(i + 1, 700 + 50 * i, 530) for i in range(8)] + [_c(9, 1470, 700)]
    r, m = _r_m()
    v1 = make()
    _placed(v1, "ring-v1")
    assert _crossings_and_over(v1, r, m)[1] >= 1          # the fixture still bites
    v2 = make()
    stats = _placed(v2, "ring-v2")
    assert _crossings_and_over(v2, r, m)[1] == 0
    assert stats["forced"] == 0


def test_prior_rows_seed_the_guard_for_the_tray_pass():
    """Tray suggestions are placed after the confirmed rows: their leaders must
    not cross the confirmed leaders either (design §2.5)."""
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    r, m = _r_m()
    conf = _c(1, 1150, 960)
    conf.balloon_xy = (850, 960)
    alone = [_c(10, 1000, 1000)]
    place_balloons(alone, dpi=DPI, ink=ink, placement="ring-v2")
    assert _crossings_and_over([conf] + alone, r, m)[0] == 1   # the fixture still bites
    tray = [_c(10, 1000, 1000)]
    place_balloons(tray, dpi=DPI, ink=ink, placement="ring-v2", prior=[conf])
    assert _crossings_and_over([conf] + tray, r, m)[0] == 0


def test_a_tray_bubble_never_covers_a_confirmed_callout():
    """A prior row's callout is a value on the page like any other: the tray
    bubble must not sit on it, not merely keep its leader off it."""
    from app.pipeline.place import _hits_box
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    r, _ = _r_m()
    # The tray row's preferred spot with nothing else on the page...
    alone = [_c(10, 1000, 1000)]
    place_balloons(alone, dpi=DPI, ink=ink, placement="ring-v2")
    bx, by = alone[0].balloon_xy
    # ...holds a confirmed callout, whose own bubble is well above it.
    conf = _c(1, round(bx), round(by))
    conf.balloon_xy = (round(bx), round(by) - 150)
    tray = [_c(10, 1000, 1000)]
    place_balloons(tray, dpi=DPI, ink=ink, placement="ring-v2", prior=[conf])
    pad = r + 3.0 * DPI / 72.0
    assert not _hits_box(tray[0].balloon_xy, pad, conf.target_region)


def test_a_failing_check_pass_falls_back_to_ring_v1(monkeypatch):
    """Never fatal (design §2.6): a raise anywhere in the ring-v2 checks places
    that drawing by ring-v1, every row from scratch, and says so in stats."""
    from app.pipeline.leaders import LeaderGuard

    def boom(self, b, own_box):
        raise RuntimeError("guard breaks")

    v1 = _rows()
    _placed(v1, "ring-v1")
    monkeypatch.setattr(LeaderGuard, "ok", boom)
    v2 = _rows()
    stats = _placed(v2, "ring-v2")
    assert [c.balloon_xy for c in v2] == [c.balloon_xy for c in v1]
    assert stats["v2_failed"] == 1
    assert stats["forced"] == 0 and stats["ring_bubbles"] == 4


def test_a_failing_ring_v3_falls_back_to_ring_v2(monkeypatch):
    """Never fatal (F3.2 §2): a raise in ring-v3's own checks re-places the
    drawing by ring-v2, the measured rule one step back (not ring-v1), and
    says so in v3_failed; v2_failed keeps meaning ring-v2 itself failed."""
    import app.pipeline.leaders as leaders

    def boom(*a, **kw):
        raise RuntimeError("cluster check breaks")

    v2 = _dense()
    want = _placed_inked(v2, "ring-v2")
    monkeypatch.setattr(leaders, "leader_meets_obstacle", boom)
    v3 = _dense()
    stats = _placed_inked(v3, "ring-v3")
    assert [c.balloon_xy for c in v3] == [c.balloon_xy for c in v2]
    assert stats["v3_failed"] == 1 and stats["v2_failed"] == 0
    assert stats["forced_ids"] == want["forced_ids"]


def test_a_failing_ring_v3_and_ring_v2_end_at_ring_v1(monkeypatch):
    from app.pipeline.leaders import LeaderGuard

    def boom(self, *a, **kw):
        raise RuntimeError("guard breaks")

    v1 = _rows()
    _placed(v1, "ring-v1")
    monkeypatch.setattr(LeaderGuard, "ok", boom)
    v3 = _rows()
    stats = _placed(v3, "ring-v3")
    assert [c.balloon_xy for c in v3] == [c.balloon_xy for c in v1]
    assert stats["v3_failed"] == 1 and stats["v2_failed"] == 1


def test_v3_failed_is_reported_by_every_mode():
    for mode in ("nearest", "ring-v1", "ring-v2", "ring-v3"):
        assert _placed(_rows(), mode)["v3_failed"] == 0


def _placed_inked(rows, mode):
    stats = {}
    place_balloons(rows, dpi=DPI, ink=InkMap(_inked_page()), views=VIEWS, outlines=[SQ],
                   placement=mode, stats=stats)
    return stats


def test_without_an_ink_map_ring_v3_is_the_fixed_offset():
    a, b = _rows(), _rows()
    place_balloons(a, dpi=DPI, placement="ring-v3")
    place_balloons(b, dpi=DPI, placement="nearest")
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]


def test_a_spaced_run_sits_in_one_straight_row_under_ring_v2():
    """The ring-v2 twin of the bunched-run test, at a pitch where the callouts
    do not overlap: the guard must not break the ring's straight row."""
    rows = [_c(i + 1, 950 + 50 * i, 530) for i in range(6)]
    stats = {}
    place_balloons(rows, dpi=DPI, short_side_pt=595,
                   ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], placement="ring-v2", stats=stats)
    ys = [r.balloon_xy[1] for r in rows]
    assert ys == [pytest.approx(ys[0])] * 6
    assert stats["ring_bubbles"] == 6 and stats["forced"] == 0


def test_without_an_ink_map_ring_v2_is_the_fixed_offset():
    """The manual-read endpoint places one row with no ink map: there is no
    search for the guard to restrict and no page for a hug, so the shipped rule
    must give exactly the fixed offset it always gave there."""
    a, b = _rows(), _rows()
    place_balloons(a, dpi=DPI)
    place_balloons(b, dpi=DPI, placement="nearest")
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]


def test_a_hug_avoids_a_placed_leader_through_its_spot():
    """A hug is exempt from the guard's checks, but it must not sit on an
    EARLIER clean leader: that leader would then run over a bubble and count as
    a non-forced leader over a value."""
    from app.pipeline.leaders import LeaderGuard, segment_hits_circle
    from app.pipeline.place import _hug
    r, m = _r_m()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    box = (980, 990, 1020, 1010)
    pad, lead = r + 3.0 * DPI / 72.0, 14.0 * 0.5 * DPI / 72.0
    free = _hug(box, r, pad, lead, [box], [], ink, 10, None)
    guard = LeaderGuard([box], r, m, 10_000)
    guard.leaders.append(((free[0] - 300, free[1]), (free[0] + 300, free[1])))
    spot = _hug(box, r, pad, lead, [box], [], ink, 10, guard)
    assert spot != free
    assert not any(segment_hits_circle(p, q, spot, r) for p, q in guard.leaders)
    # When every spot is on a leader the old ranking still returns one.
    guard.leaders.append(((0, 1000), (2000, 1000)))
    guard.leaders.append(((1000, 0), (1000, 2000)))
    guard.leaders.append(((0, 0), (2000, 2000)))
    guard.leaders.append(((0, 2000), (2000, 0)))
    assert _hug(box, r, pad, lead, [box], [], ink, 10, guard) is not None


def test_a_hugged_balloon_never_leaves_the_page():
    """A balloon off the sheet is not drawn at all: the last resort must keep
    it on the page even for a callout in the page corner."""
    from app.pipeline.balloon_style import style_for_page
    rows, stats = [_c(1, 25, 15)], {}
    place_balloons(rows, dpi=DPI, ink=InkMap(np.ones((2000, 2000), dtype=bool)),
                   placement="ring-v2", margin=10, stats=stats)
    r = style_for_page(None).radius_pt * DPI / 72.0
    x, y = rows[0].balloon_xy
    assert stats["forced"] == 1
    assert 10 + r <= x <= 2000 - 10 - r and 10 + r <= y <= 2000 - 10 - r
