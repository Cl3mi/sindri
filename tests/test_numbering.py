"""The F1 numbering rule (docs/plans/2026-11-29-f1-numbering-design.md §3):
per view in reading order, clockwise from the top-left, outside-in; title
block last; no views -> the banded order. Pure, and mirrored in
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
    # Points on the view's edge (ring 0): top-left, top-right, bottom-right,
    # bottom-left, given scrambled.
    pts = [(100, 100), (0, 0), (0, 100), (100, 0), (50, 0), (100, 50)]
    # t: TL 0, top-mid 1, TR 2, right-mid 3, BR 4, BL 6
    assert order_indices(pts, ids(6), [V], None) == [1, 4, 3, 5, 0, 2]


def test_outer_ring_before_inner_rings():
    centre, edge = (50, 50), (100, 50)
    assert order_indices([centre, edge], ids(2), [V], None) == [1, 0]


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
    assert NUMBERING == "views-spiral-v1"


def test_title_block_wins_over_a_view_containing_the_point():
    # (90, 90) lies in both V and the title box: the title block is checked
    # first, so it numbers after the view's own rows.
    assert order_indices([(90, 90), (50, 50)], ids(2), [V], [60, 60, 100, 100]) == [1, 0]


def test_views_in_one_band_run_left_to_right_whatever_their_tops():
    # Tops 5 / 0 / 300 on a 400 px extent: the first two share a row (band 40),
    # so the LEFT one (top 5) comes first; sorting by top alone would not.
    a, b, c = [0, 5, 100, 100], [200, 0, 300, 100], [0, 300, 100, 400]
    assert order_indices([(250, 50), (50, 50), (50, 350)], ids(3), [a, b, c], None) == [1, 0, 2]


def test_points_outside_the_view_are_clamped_onto_its_edge():
    # (150, 50) is right of V: clamped to the right edge (t = 3), after the top
    # edge's mid point (t = 1). Unclamped it would get a negative ring and jump first.
    assert order_indices([(150, 50), (50, 0)], ids(2), [V], None) == [1, 0]


def test_rings_are_thirds_of_the_half_size():
    # a: s = 0.7 (ring 0 of 3), right edge t = 3. b: s = 0.62 (ring 1), top edge
    # t = 1. Only RINGS = 3 puts a before b: with 1, 2, 4 or 5 rings both land in
    # one ring and b's smaller t wins.
    a, b = (85, 50), (50, 19)
    assert order_indices([b, a], ids(2), [V], None) == [1, 0]


def test_ties_break_on_y_before_x():
    # Same ring and same t (both on the top-right corner's ray): y decides.
    assert order_indices([(90, 10), (100, 0)], ids(2), [V], None) == [1, 0]


def test_nearest_view_tie_goes_to_the_smaller_box():
    # (150, 25) is 50 px from both the big and the small view (squared 2500
    # each). The smaller wins -- even though the big one has the lower index --
    # so the point numbers after the big view's own (50, 50).
    big, small = [0, 0, 100, 100], [200, 0, 250, 50]
    assert order_indices([(150, 25), (50, 50)], ids(2), [big, small], None) == [1, 0]


def test_nearest_view_is_by_euclidean_distance():
    # (130, 130): 30 px in x AND y from A (squared 1800, Manhattan 60) but 50 px
    # from B (2500, Manhattan 50). Euclidean says A, so the point leads A's rows.
    a, b = [0, 0, 100, 100], [180, 100, 280, 200]
    assert order_indices([(130, 130), (50, 50)], ids(2), [a, b], None) == [0, 1]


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
