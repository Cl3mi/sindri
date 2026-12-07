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


def test_a_broken_ring_pass_never_fails_placement(monkeypatch):
    import app.pipeline.ring as ring
    monkeypatch.setattr(ring, "ring_targets", lambda *a, **k: 1 / 0)
    a, b = _rows(), _rows()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    place_balloons(a, dpi=DPI, ink=ink, views=VIEWS, outlines=[SQ])
    place_balloons(b, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]
