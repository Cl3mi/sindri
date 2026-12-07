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
    row. With the clearance in d they all keep the ring's offset."""
    rows = [_c(i + 1, 950 + 20 * i, 530) for i in range(6)]
    stats = {}
    place_balloons(rows, dpi=DPI, short_side_pt=595,
                   ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], stats=stats)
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
