"""The numbering rule (F1 design §3, F1.2 plan 2026-11-29-f1.2-numbering-plan.md):
per view in reading order; inside a view, convex-hull layers of the anchors
outside-in, each clockwise from its top-left-most point; title block last;
no views -> the banded order. Pure, and mirrored in
app/static/js/numbering.js -- tests/test_numbering_parity.py pins the two."""
from app.pipeline.numbering import NUMBERING, order_indices

V = [0, 0, 100, 100]                      # one square view, centre (50, 50)


def ids(n):
    return [f"r{i}" for i in range(n)]


def test_no_views_is_the_banded_order():
    # Bands of 60 px on y (floor(y/60 + 0.5)), then x.
    pts = [(50, 100), (10, 100), (500, 10), (5, 200)]
    assert order_indices(pts, ids(4), None, None) == [2, 1, 0, 3]
    assert order_indices(pts, ids(4), [], None) == [2, 1, 0, 3]   # [] = no views too


def test_half_band_rounds_up_in_both_languages():
    # y = 30 is exactly half a band: floor(0.5 + 0.5) = band 1, like JS Math.round.
    assert order_indices([(0, 30), (100, 0)], ids(2), None, None) == [1, 0]


def test_outer_ring_runs_clockwise_from_the_top_left():
    # Points on the hull (one layer): top-left, top-right, bottom-right,
    # bottom-left and two edge midpoints, given scrambled.
    pts = [(100, 100), (0, 0), (0, 100), (100, 0), (50, 0), (100, 50)]
    assert order_indices(pts, ids(6), [V], None) == [1, 4, 3, 5, 0, 2]


def test_views_in_reading_order_then_title_block_last():
    left, right, below = [0, 0, 100, 100], [200, 5, 300, 100], [0, 300, 100, 400]
    title = [200, 300, 300, 400]
    pts = [(250, 350), (50, 350), (250, 50), (50, 50)]   # title, below, right, left
    assert order_indices(pts, ids(4), [below, right, left], title) == [3, 2, 1, 0]


def test_smallest_containing_view_wins_and_outsiders_go_to_the_nearest():
    big, small = [0, 0, 1000, 1000], [400, 400, 600, 600]
    far = [2000, 0, 2100, 100]
    # (500, 500) is in both: the small one. (1900, 50) is in none: nearest is `far`.
    out = order_indices([(1900, 50), (500, 500), (10, 10)], ids(3), [big, small, far], None)
    # reading order of views: big (top 0, left 0), far (top 0, left 2000), small (top 400)
    # big holds (10,10); far holds (1900,50); small holds (500,500)
    assert out == [2, 0, 1]


def test_ties_break_on_y_then_x_then_id():
    pts = [(50, 50), (50, 50)]
    assert order_indices(pts, ["b", "a"], [V], None) == [1, 0]


def test_the_version_is_recorded():
    assert NUMBERING == "views-spiral-v4"


def test_title_block_wins_over_a_view_containing_the_point():
    # (90, 90) lies in both V and the title box: the title block is checked
    # first, so it numbers after the view's own rows.
    assert order_indices([(90, 90), (50, 50)], ids(2), [V], [60, 60, 100, 100]) == [1, 0]


def test_views_in_one_band_run_left_to_right_whatever_their_tops():
    # Tops 5 / 0 / 300 on a 400 px extent: the first two share a row (band 40),
    # so the LEFT one (top 5) comes first; sorting by top alone would not.
    a, b, c = [0, 5, 100, 100], [200, 0, 300, 100], [0, 300, 100, 400]
    assert order_indices([(250, 50), (50, 50), (50, 350)], ids(3), [a, b, c], None) == [1, 0, 2]


def test_points_outside_the_view_still_number_with_it():
    # (150, 50) is right of V and V is its nearest view: one layer with (50, 0),
    # which is top-left-most (x + y = 50 against 200) and so numbers first.
    assert order_indices([(150, 50), (50, 0)], ids(2), [V], None) == [1, 0]


def test_a_two_point_layer_starts_at_the_smaller_x_on_an_x_plus_y_tie():
    # (90, 10) and (100, 0) have the same x + y. Two points are a thin layer,
    # read along the major axis (x, as the box is square) from the end nearer
    # the top-left; a tie starts at the smaller coordinate on that axis.
    assert order_indices([(90, 10), (100, 0)], ids(2), [V], None) == [0, 1]


def test_nearest_view_tie_goes_to_the_smaller_box():
    # (150, 25) is 50 px from both the big and the small view (squared 2500
    # each). The smaller wins -- even though the big one has the lower index --
    # so the point numbers after the big view's own (50, 50).
    big, small = [0, 0, 100, 100], [200, 0, 250, 50]
    assert order_indices([(150, 25), (50, 50)], ids(2), [big, small], None) == [1, 0]


def test_nearest_view_is_by_euclidean_distance():
    # p = (160, 50): A is 60 px away in x only (squared 3600, Manhattan 60), B
    # is 40 px away in x AND y (squared 3200, Manhattan 80). Euclidean says B,
    # so p numbers with B (after A's two points, a thin pair read from the
    # smaller x on their x + y tie); Manhattan would put it into A's layer
    # between them, as [1, 0, 2, 3].
    a, b = [0, 0, 100, 100], [200, 90, 300, 190]
    pts = [(160, 50), (50, 50), (10, 90), (250, 150)]
    assert order_indices(pts, ids(4), [a, b], None) == [2, 1, 0, 3]


def test_title_block_is_banded_then_x():
    title = [200, 0, 400, 100]
    # Same 60 px band (y 10 and 25): x decides.
    assert order_indices([(300, 10), (250, 25)], ids(2), [V], title) == [1, 0]
    # Different bands (y 10 vs 40): the band wins over x.
    assert order_indices([(300, 10), (250, 40)], ids(2), [V], title) == [0, 1]


def test_empty_title_box_is_no_title_box():
    assert order_indices([(50, 50)], ids(1), [V], []) == [0]


def test_point_of_and_order_read_dicts_and_objects():
    from types import SimpleNamespace as NS

    from app.pipeline.numbering import order, point_of
    assert point_of({"target_region": [0, 0, 10, 20], "balloon_xy": [99, 99]}) == (5.0, 10.0)
    assert point_of({"target_region": None, "balloon_xy": [3, 4]}) == (3.0, 4.0)
    assert point_of({"balloon_xy": [3, 4]}) == (3.0, 4.0)
    assert point_of({}) == (0.0, 0.0)
    assert point_of(NS(target_region=[0, 0, 10, 20], balloon_xy=None)) == (5.0, 10.0)
    assert point_of(NS(target_region=None, balloon_xy=(3, 4))) == (3.0, 4.0)
    assert point_of(NS()) == (0.0, 0.0)
    a, b = {"id": "a", "target_region": [90, 0, 110, 10]}, {"id": "b", "target_region": [0, 0, 10, 10]}
    assert order([a, b]) == [b, a]
    assert order([NS(id="a", target_region=[90, 0, 110, 10], balloon_xy=None),
                  NS(id="b", target_region=[0, 0, 10, 10], balloon_xy=None)])[0].id == "b"
    # id None sorts as "" instead of raising on a tie.
    assert order([{"id": None}, {"id": "x"}]) == [{"id": None}, {"id": "x"}]
    assert order([]) == []


# --- F1 wiring: the model carries what the order was computed with ---------

def test_extraction_result_views_default_to_none_and_round_trip():
    from app.models import ExtractionResult
    r = ExtractionResult(characteristics=[])
    assert r.views is None and r.views_method is None and r.title_box is None
    r2 = ExtractionResult(characteristics=[], views=[(0, 0, 10, 10)],
                          views_method="ink", title_box=(1, 2, 3, 4))
    back = ExtractionResult.model_validate_json(r2.model_dump_json())
    assert back.views == [(0, 0, 10, 10)] and back.views_method == "ink"
    assert back.title_box == (1, 2, 3, 4)
    # A result written before F1 has none of the keys and must still load.
    old = ExtractionResult.model_validate({"characteristics": []})
    assert old.views is None


# --- F1.2: hull layers (plan 2026-11-29-f1.2-numbering-plan.md, decision 1) --

RING = {"TL": (0, 0), "TM": (50, 0), "TR": (100, 0), "RM": (100, 50), "BR": (100, 100),
        "BMj": (50, 97), "BL": (0, 100), "LM": (0, 50), "C": (50, 50)}


def names_in_order(named, views, title=None, order=None):
    """Names of `named` ({name: point}) in numbering order. The points are fed
    in REVERSED dict order so the answer cannot come from the input order."""
    keys = list(reversed(list(named)))
    pts = [named[k] for k in keys]
    out = order_indices(pts, keys, views, title)
    return [keys[i] for i in out]


def test_square_ring_with_a_jittered_edge_point_is_one_layer():
    # BMj is 3 px inside the bottom edge, inside the tolerance 0.08 * 100 = 8, so
    # it stays on layer 0 (centroid (50, 49.625)); only C is a second layer.
    assert names_in_order(RING, [V]) == ["TL", "TM", "TR", "RM", "BR", "BMj", "BL", "LM", "C"]


def test_layers_do_not_depend_on_the_view_box():
    # A missed value widens the box to the right; the balloons alone decide.
    assert names_in_order(RING, [[0, 0, 300, 100]]) == \
        ["TL", "TM", "TR", "RM", "BR", "BMj", "BL", "LM", "C"]


def test_a_point_beyond_the_tolerance_is_the_next_layer():
    named = {k: RING[k] for k in ("TL", "TM", "TR", "RM", "BR", "BL", "LM")}
    named["P"] = (50, 80)          # 20 px from the bottom edge, tolerance 8
    assert names_in_order(named, [[0, 0, 300, 100]]) == \
        ["TL", "TM", "TR", "RM", "BR", "BL", "LM", "P"]


def test_two_inner_layers_then_the_centre():
    named = {"oTL": (0, 0), "oTR": (100, 0), "oBR": (100, 100), "oBL": (0, 100),
             "iTL": (30, 30), "iTR": (70, 30), "iBR": (70, 70), "iBL": (30, 70),
             "C": (50, 50)}
    assert names_in_order(named, [V]) == \
        ["oTL", "oTR", "oBR", "oBL", "iTL", "iTR", "iBR", "iBL", "C"]


def test_collinear_points_form_one_layer_from_the_top_left_one():
    pts = [(20, 20), (0, 0), (10, 10)]
    assert order_indices(pts, ids(3), [V], None) == [1, 2, 0]


def test_duplicate_points_are_one_layer_and_the_id_decides():
    assert order_indices([(50, 50), (50, 50), (50, 50)], ["b", "c", "a"], [V], None) == [2, 0, 1]


# --- thin layers are ordered along their axis, not by angle ------------------

BIG = [[0, 0, 1000, 1000]]


def test_a_jittered_row_reads_left_to_right():
    # Around the centroid, +-2 px of jitter makes an angle sort zig-zag
    # [0, 2, 4, 6, 7, 5, 3, 1]; a layer thinner than the tolerance is read
    # along its major axis from the top-left end instead.
    pts = [(100 * k, 500 + (2 if k % 2 else -2)) for k in range(8)]
    assert order_indices(pts, ids(8), BIG, None) == list(range(8))


def test_a_jittered_column_reads_top_to_bottom():
    pts = [(500 + (2 if k % 2 else -2), 100 * k) for k in range(8)]
    assert order_indices(pts, ids(8), BIG, None) == list(range(8))
    # Shuffled input gives the same reading.
    perm = [5, 2, 7, 0, 3, 6, 1, 4]
    assert order_indices([pts[i] for i in perm], ids(8), BIG, None) == \
        [perm.index(k) for k in range(8)]


def test_a_near_collinear_inner_layer_inside_a_ring_is_numbered_in_order():
    ring = [(0, 0), (500, 0), (1000, 0), (1000, 500), (1000, 1000), (500, 1000),
            (0, 1000), (0, 500)]
    inner = [(300, 498), (400, 503), (500, 497), (600, 502), (700, 499)]
    pts = ring + inner
    assert order_indices(pts, [f"r{i:02d}" for i in range(13)], BIG, None) == list(range(13))


def test_a_row_is_read_from_the_end_nearer_the_top_left():
    # Sloping up or down, the left end has the smaller x + y and starts.
    up = [(100 * k, 500 - 10 * k) for k in range(6)]
    assert order_indices(up, ids(6), BIG, None) == list(range(6))
    down = [(100 * k, 500 + 10 * k) for k in range(6)]
    assert order_indices(list(reversed(down)), ids(6), BIG, None) == [5, 4, 3, 2, 1, 0]


def test_membership_overrides_box_assignment_and_none_is_v2():
    """F1.3a (b): a row's stored view wins over the smallest containing box;
    a row without one (UI-added, pre-v3 record) keeps v2's box rule."""
    from app.pipeline.numbering import order_indices
    views = [[0, 0, 1000, 1000], [400, 400, 600, 600]]     # 1 sits inside 0's box
    pts = [(450, 450), (100, 100), (900, 900)]
    ids = ["a", "b", "c"]
    v2 = order_indices(pts, ids, views, None)
    assert order_indices(pts, ids, views, None, [None, None, None]) == v2
    # Point 0 belongs to view 0 by ink: it joins the other two, not view 1.
    v3 = order_indices(pts, ids, views, None, [0, 0, 0])
    assert v3 != v2 and sorted(v3) == [0, 1, 2]


def test_an_out_of_range_membership_falls_back_to_the_box():
    from app.pipeline.numbering import order_indices
    views = [[0, 0, 100, 100]]
    assert order_indices([(5, 5)], ["a"], views, None, [7]) == \
        order_indices([(5, 5)], ["a"], views, None)


def test_order_reads_the_stored_view_of_each_row():
    from app.models import Characteristic
    from app.pipeline.numbering import NUMBERING, order
    views = [[0, 0, 1000, 1000], [400, 400, 600, 600]]

    def rows(view):
        return [Characteristic(pos=0, id=i, target_region=(x - 10, y - 10, x + 10, y + 10),
                               view=view)
                for i, (x, y) in (("a", (450, 450)), ("b", (100, 100)), ("c", (900, 900)))]
    # Box rule: a sits in view 1's box, numbered after view 0's b and c.
    assert [r.id for r in order(rows(None), views)] == ["b", "c", "a"]
    # Ink membership puts a in view 0: one diagonal run, read from top-left.
    assert [r.id for r in order(rows(0), views)] == ["b", "a", "c"]
    assert NUMBERING == "views-spiral-v4"
    assert Characteristic(pos=1).view is None        # never a made-up 0


SQUARE = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]


def test_v4_reads_the_outer_band_along_the_outline_then_spirals_in():
    """F1.3b: band 0 clockwise along the outline from its top-left-most
    balloon; the inner band starts where band 0 ended (left side), not back
    at the top-left, and the order ends inside."""
    from app.pipeline.numbering import order_indices
    pts = [(500, 700), (10, 500), (700, 500), (990, 500), (100, 10),
           (300, 500), (500, 990), (500, 300)]
    ids = [f"r{i}" for i in range(len(pts))]
    got = [pts[i] for i in order_indices(pts, ids, [[0, 0, 1000, 1000]], None,
                                         outlines=[SQUARE])]
    assert got == [(100, 10), (990, 500), (500, 990), (10, 500),
                   (300, 500), (500, 300), (700, 500), (500, 700)]


def test_v4_follows_a_concave_notch_edge_by_edge():
    """The "7, 8, 10, 11, 9" fault: on an L the inner-corner balloons are far
    from the convex hull but on the outline, so they are read in turn."""
    from app.pipeline.numbering import order_indices
    L = [[0, 0], [200, 0], [200, 800], [1000, 800], [1000, 1000], [0, 1000]]
    walk = [(50, 10), (190, 300), (190, 700), (500, 810), (990, 900),
            (600, 990), (100, 990), (10, 500)]          # clockwise along the L
    shuffled = [walk[i] for i in (4, 0, 6, 2, 7, 1, 5, 3)]
    ids = [f"r{i}" for i in range(len(shuffled))]
    got = [shuffled[i] for i in order_indices(shuffled, ids, [[0, 0, 1000, 1000]], None,
                                              outlines=[L])]
    assert got == walk


def test_v4_without_a_usable_outline_is_v2():
    from app.pipeline.numbering import order_indices
    pts = [(500, 700), (10, 500), (700, 500), (990, 500), (100, 10)]
    ids = [f"r{i}" for i in range(len(pts))]
    views = [[0, 0, 1000, 1000]]
    v2 = order_indices(pts, ids, views, None)
    for bad in (None, [None], [], [[[0, 0], [1, 1]]], [[[0, 0], [1, None], [2, 2]]],
                [[[0, 0], [1, float("nan")], [2, 2]]], "junk"):
        assert order_indices(pts, ids, views, None, outlines=bad) == v2


def test_a_point_outside_the_outline_is_in_the_outer_band():
    from app.pipeline.numbering import _outline_bands
    bands, pos, depth = _outline_bands([0, 1, 2], [(1200, 500), (10, 500), (500, 500)],
                                       SQUARE)
    assert depth[0] == 0.0 and bands[0] == [0, 1] and bands[1] == [2]


def test_order_passes_outlines_and_the_rule_is_v4():
    from app.models import Characteristic
    from app.pipeline.numbering import NUMBERING, order
    rows = [Characteristic(pos=0, id=f"r{i}", target_region=(x - 5, y - 5, x + 5, y + 5))
            for i, (x, y) in enumerate([(300, 500), (100, 10), (10, 500)])]
    got = [r.id for r in order(rows, [[0, 0, 1000, 1000]], None, outlines=[SQUARE])]
    assert got == ["r1", "r2", "r0"]
    assert NUMBERING == "views-spiral-v4"
