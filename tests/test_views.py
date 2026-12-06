"""View detection for F1 numbering (design §4): ink islands with the sheet
frame and title block stripped, callout clusters as the fallback, never
raising. Synthetic rasters only."""
from PIL import Image, ImageDraw

from app.pipeline.views import cluster_views, detect_views, fold_satellites

SCALE = 300 / 72.0          # px per pt
MM = SCALE * 72 / 25.4      # px per mm


def page(w_mm=420, h_mm=297):
    return Image.new("L", (int(w_mm * MM), int(h_mm * MM)), 255)


def rect(d, x0, y0, x1, y1, w=3):
    d.rectangle([x0 * MM, y0 * MM, x1 * MM, y1 * MM], outline=0, width=w)


def test_two_views_separated_by_paper_are_two_islands_inside_a_frame():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 10, 10, 410, 287)                  # sheet frame
    rect(d, 40, 40, 140, 140)                  # view 1
    rect(d, 220, 40, 330, 150)                 # view 2
    anchors = [(90 * MM, 90 * MM), (275 * MM, 95 * MM)]
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "ink" and len(views) == 2
    # Boxes snap to ~1 mm cells, so a left edge is within a millimetre.
    lefts = sorted(v[0] / MM for v in views)
    assert abs(lefts[0] - 40) <= 1 and abs(lefts[1] - 220) <= 1


def test_the_title_block_is_not_a_view():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    title = (300 * MM, 240 * MM, 410 * MM, 287 * MM)
    d.rectangle(title, outline=0, width=3)
    views, method = detect_views(im, title, [(90 * MM, 90 * MM)], SCALE)
    assert method == "ink" and len(views) == 1


def test_a_line_bridging_two_views_merges_them():
    # Known limitation, pinned so a change to it is deliberate: a leader or
    # extension line across the gap joins the islands.
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    rect(d, 220, 40, 330, 150)
    d.line([140 * MM, 90 * MM, 220 * MM, 90 * MM], fill=0, width=3)
    views, _ = detect_views(im, None, [(90 * MM, 90 * MM), (275 * MM, 95 * MM)], SCALE)
    assert len(views) == 1


def test_a_blank_page_falls_back_to_callout_clusters():
    anchors = [(50 * MM, 50 * MM), (60 * MM, 55 * MM), (300 * MM, 200 * MM)]
    views, method = detect_views(page(), None, anchors, SCALE)
    assert method == "clusters" and len(views) == 2


def test_clusters_join_within_25_mm_and_pad_by_5_mm():
    views = cluster_views([(0.0, 0.0), (20 * MM, 0.0), (100 * MM, 0.0)], MM)
    assert len(views) == 2
    first = min(views, key=lambda v: v[0])
    assert round(first[0] / MM) == -5 and round(first[2] / MM) == 25


def test_a_failure_yields_no_views_never_an_exception():
    assert detect_views(None, None, [], SCALE) == (None, None)


def test_a4_portrait_filing_margin_frame_is_stripped():
    # DIN frames keep a 20 mm filing margin, wider than 8% of 210 mm, so the
    # left frame line sat outside the percentage zone and survived as a view.
    im = page(210, 297)
    d = ImageDraw.Draw(im)
    rect(d, 20, 10, 200, 287)
    rect(d, 28, 60, 120, 160)                  # 8 mm inside the left frame line
    views, method = detect_views(im, None, [(74 * MM, 110 * MM)], SCALE)
    assert method == "ink" and len(views) == 1
    assert abs(views[0][0] / MM - 28) <= 1


def test_a_row_of_separated_segments_is_not_a_frame_line():
    # Ink totalling >80% of the width but in short runs is dimension text or
    # hatching, not a frame line; only a contiguous run counts.
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    for k in range(10):                        # 10 segments of 35 mm, 5 mm gaps (83% in total)
        x = 5 + k * 40
        d.line([x * MM, 275 * MM, (x + 35) * MM, 275 * MM], fill=0, width=3)
    d.rectangle([60 * MM, 279 * MM, 100 * MM, 292 * MM], outline=0, width=3)
    views, method = detect_views(im, None, [(90 * MM, 90 * MM), (80 * MM, 285 * MM)], SCALE)
    assert method == "ink"
    assert any(v[3] / MM > 290 for v in views)  # the near-edge view survived


def test_a_uniformly_grey_page_is_not_one_big_view():
    im = Image.new("L", page().size, 100)       # a scan: all "ink"
    anchors = [(50 * MM, 50 * MM), (300 * MM, 200 * MM)]
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "clusters" and len(views) == 2


def test_ink_is_unusable_when_fewer_than_half_the_anchors_fall_in_a_view():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    anchors = [(90 * MM, 90 * MM), (300 * MM, 200 * MM), (310 * MM, 210 * MM)]
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "clusters"


# --- F1.2: grid lines are barriers; satellites fold into parts --------------

def anchors_in(cx, cy, n=3):
    return [((cx + 8 * k) * MM, (cy + 5 * k) * MM) for k in range(n)]


def test_a_2x2_grid_of_cells_is_four_views():
    # Lines spanning the frame interior join every cell into one island unless
    # a long straight run is a barrier (it is: 400 mm of a 420 mm page).
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 10, 10, 410, 287)
    d.line([210 * MM, 10 * MM, 210 * MM, 287 * MM], fill=0, width=3)
    d.line([10 * MM, 148 * MM, 410 * MM, 148 * MM], fill=0, width=3)
    anchors = []
    # Each part stops 10 mm short of the grid lines: inside the 2 x 6 mm
    # dilation, so the lines bridge the cells exactly as they do on a table.
    for x0, y0, x1, y1 in ((30, 30, 200, 138), (220, 30, 400, 138),
                           (30, 158, 200, 270), (220, 158, 400, 270)):
        rect(d, x0, y0, x1, y1)
        anchors += anchors_in(x0 + 20, y0 + 20)
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "ink" and len(views) == 4


def test_a_long_part_outline_does_not_split_into_two_parts_of_balloons():
    # A 0.6-page-wide outline: its long edges are barrier-length, so the two
    # sides separate -- but the hatching and anchors between them must
    # not leave two views that BOTH hold three or more anchors.
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 100, 292, 160)                 # 252 mm = 0.6 of 420
    for x in range(48, 292, 8):                # section hatching, 8 mm apart
        d.line([x * MM, 100 * MM, x * MM, 160 * MM], fill=0, width=3)
    anchors = anchors_in(60, 110, 3) + anchors_in(200, 110, 3)
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "ink"
    heavy = [v for v in views if sum(v[0] <= a[0] <= v[2] and v[1] <= a[1] <= v[3]
                                     for a in anchors) >= 3]
    assert len(heavy) <= 1


def test_fold_keeps_only_parts_when_one_exists():
    big, small = [0, 0, 100, 100], [200, 0, 220, 20]
    anchors = [(10, 10), (20, 20), (30, 30), (40, 40), (50, 50), (210, 10)]
    assert fold_satellites([big, small], anchors) == [big]


def test_fold_keeps_every_view_with_anchors_when_none_is_a_part():
    a, b = [0, 0, 100, 100], [200, 0, 300, 100]
    anchors = [(10, 10), (20, 20), (210, 10), (220, 20)]
    assert fold_satellites([a, b], anchors) == [a, b]


def test_fold_drops_a_view_with_no_anchors_when_another_has_some():
    a, b = [0, 0, 100, 100], [200, 0, 300, 100]
    assert fold_satellites([a, b], [(10, 10)]) == [a]


def test_fold_returns_the_views_unchanged_without_anchors():
    a, b = [0, 0, 100, 100], [200, 0, 300, 100]
    assert fold_satellites([a, b], []) == [a, b]


def test_fold_counts_by_smallest_containing_view_ties_to_the_lower_index():
    big, small = [0, 0, 100, 100], [10, 10, 50, 50]
    # Three anchors inside both: all count for `small`. Equal boxes go to index 0.
    anchors = [(20, 20), (30, 30), (40, 40)]
    assert fold_satellites([big, small], anchors) == [small]
    twin = [0, 0, 100, 100]
    assert fold_satellites([big, twin], [(20, 20), (30, 30), (40, 40)]) == [big]


# --- review fixes: a barrier runs frame to frame, a centreline does not -----

def _shaft(centreline: bool):
    """A stepped 250 mm shaft on an A3, dimensions above and below, and an
    optional dash-dot centreline overshooting the outline by 12 mm."""
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 10, 10, 410, 287)
    rect(d, 80, 130, 180, 170)
    rect(d, 180, 120, 280, 180)
    rect(d, 280, 135, 330, 165)
    if centreline:
        x = 68
        while x < 342:     # 6 mm dash, gap, dot, gap: ~1 mm cells fill the gaps
            d.line([x * MM, 150 * MM, min(x + 6, 342) * MM, 150 * MM], fill=0, width=2)
            x += 6.75
            d.line([x * MM, 150 * MM, (x + 0.15) * MM, 150 * MM], fill=0, width=2)
            x += 0.9
    anchors = [(100 * MM, 126 * MM), (200 * MM, 116 * MM), (300 * MM, 131 * MM),
               (110 * MM, 174 * MM), (220 * MM, 184 * MM), (300 * MM, 169 * MM)]
    for ax, ay in anchors:
        d.line([(ax - 5 * MM, ay), (ax + 5 * MM, ay)], fill=0, width=3)
    return im, anchors


def test_a_long_centreline_through_a_part_does_not_split_it():
    # The centreline is a 274 mm straight run (0.65 of the page) at ~1 mm
    # cells, but it stops a few mm past the part, nowhere near a frame, so it
    # is no barrier. Without that rule the shaft splits into two views of
    # three anchors each.
    im, anchors = _shaft(centreline=True)
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "ink" and len(views) == 1


def test_the_same_shaft_without_a_centreline_is_one_view():
    im, anchors = _shaft(centreline=False)
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "ink" and len(views) == 1


def test_grid_lines_that_stop_at_the_title_block_clearance_still_separate():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 10, 10, 410, 287)
    title = (150 * MM, 237 * MM, 270 * MM, 287 * MM)
    d.rectangle(title, outline=0, width=3)
    d.line([210 * MM, 10 * MM, 210 * MM, 237 * MM], fill=0, width=3)   # stops at the title
    d.line([10 * MM, 148 * MM, 410 * MM, 148 * MM], fill=0, width=3)
    anchors = []
    for x0, y0, x1, y1 in ((30, 30, 200, 138), (220, 30, 400, 138),
                           (30, 158, 200, 228), (220, 158, 400, 228)):
        rect(d, x0, y0, x1, y1)
        anchors += anchors_in(x0 + 20, y0 + 20)
    views, method = detect_views(im, title, anchors, SCALE)
    assert method == "ink" and len(views) == 4


# --- the F1-era detection stays reachable, for the measurement ---------------

def _grid_page():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 10, 10, 410, 287)
    d.line([210 * MM, 10 * MM, 210 * MM, 287 * MM], fill=0, width=3)
    d.line([10 * MM, 148 * MM, 410 * MM, 148 * MM], fill=0, width=3)
    anchors = []
    for x0, y0, x1, y1 in ((30, 30, 200, 138), (220, 30, 400, 138),
                           (30, 158, 200, 270), (220, 158, 400, 270)):
        rect(d, x0, y0, x1, y1)
        anchors += anchors_in(x0 + 20, y0 + 20)
    return im, anchors


def test_without_barriers_a_grid_is_one_view_as_before_f12():
    im, anchors = _grid_page()
    assert len(detect_views(im, None, anchors, SCALE)[0]) == 4
    views, method = detect_views(im, None, anchors, SCALE, barriers=False, fold=False)
    assert method == "ink" and len(views) == 1


def test_without_folding_an_island_with_no_anchors_stays_a_view():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    rect(d, 220, 40, 330, 150)                  # nobody balloons this one
    anchors = anchors_in(60, 60) + anchors_in(80, 100)
    assert len(detect_views(im, None, anchors, SCALE)[0]) == 1
    assert len(detect_views(im, None, anchors, SCALE, fold=False)[0]) == 2


def test_islands_report_their_ink_and_label_and_match_ink_views():
    """F1.3a decides part vs satellite by INK, so the labelling must keep each
    island's ink-cell count and the label grid; the boxes stay ink_views'."""
    from app.pipeline.views import _islands, ink_views
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)                  # big part
    rect(d, 220, 40, 235, 50)                  # small island
    islands, label, cell, reach = _islands(im, None, SCALE)
    assert [i["box"] for i in islands] == ink_views(im, None, SCALE)
    big, small = sorted(islands, key=lambda i: -i["ink"])
    assert big["ink"] > 5 * small["ink"]
    cy, cx = int(90 * MM // cell), int(40 * MM // cell)    # on the big outline
    assert label[cy, cx] == big["label"]
    assert reach >= 1


def test_a_part_with_one_balloon_stays_a_part_by_its_ink():
    """F1.3a (a): v2 folded any island with < 3 balloons into its neighbour,
    so a real part whose callouts were half-missed shared another's order."""
    from app.pipeline.views import detect_views_v3
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)                  # part A, 3 balloons
    rect(d, 220, 40, 320, 140)                 # part B, ONE balloon, same ink
    anchors = [(40 * MM, 60 * MM), (90 * MM, 40 * MM), (140 * MM, 120 * MM),
               (220 * MM, 90 * MM)]
    views, method, members = detect_views_v3(im, None, anchors, SCALE)
    assert method == "ink" and len(views) == 2
    assert members[0] == members[1] == members[2] != members[3]


def test_a_small_island_is_a_satellite_whatever_its_balloon_count():
    from app.pipeline.views import detect_views_v3
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 200, 200)                  # the part
    rect(d, 260, 60, 272, 70)                  # a small text-like island
    anchors = [(266 * MM, 65 * MM)] * 3 + [(120 * MM, 40 * MM)]
    views, method, members = detect_views_v3(im, None, anchors, SCALE)
    assert len(views) == 1 and set(members) == {0}


def test_membership_follows_ink_not_the_bounding_box():
    """F1.3a (b): an L's box covers its neighbour; ink membership does not."""
    from app.pipeline.views import detect_views_v3
    im = page()
    d = ImageDraw.Draw(im)
    for box in ((40, 40, 60, 200), (40, 180, 260, 200)):     # an L
        d.rectangle([v * MM for v in box], fill=0)
    rect(d, 120, 60, 220, 150, w=int(3 * MM))  # a part inside the L's box, inked enough to be one
    # The last anchor is in the inner part's grown margin: outside its ink box
    # (right edge ~221 mm), inside the L's box -- the box rule gives the L.
    anchors = [(50 * MM, 100 * MM), (150 * MM, 190 * MM), (121 * MM, 100 * MM),
               (225 * MM, 100 * MM)]
    views, method, members = detect_views_v3(im, None, anchors, SCALE)
    assert len(views) == 2 and members[0] == members[1] != members[2]
    assert members[3] == members[2]
    from app.pipeline.numbering import _assign
    assert members != [_assign(a, views) for a in anchors]


def test_an_anchor_in_open_paper_gets_no_membership():
    from app.pipeline.views import detect_views_v3
    im = page()
    rect(ImageDraw.Draw(im), 40, 40, 140, 140)
    views, method, members = detect_views_v3(
        im, None, [(90 * MM, 40 * MM), (380 * MM, 260 * MM)], SCALE)
    assert members[0] == 0 and members[1] is None


def test_v3_falls_back_to_v2_clusters_with_no_membership():
    from app.pipeline.views import detect_views_v3
    im = page()                                # blank: no ink views
    anchors = [(50 * MM, 50 * MM), (60 * MM, 55 * MM)]
    views, method, members = detect_views_v3(im, None, anchors, SCALE)
    assert method == "clusters" and members == [None, None]
    assert views == detect_views(im, None, anchors, SCALE)[0]


def test_v3_never_raises():
    """Never fatal, and the fallback is v2's: a None image clusters with no
    membership, a genuine internal failure gives the banded fallback."""
    from app.pipeline.views import detect_views_v3
    anchors = [(1.0, 1.0)]
    assert detect_views_v3(None, None, anchors, SCALE) == (
        *detect_views(None, None, anchors, SCALE), [None])
    assert detect_views_v3(page(), None, [("x", "y")], SCALE) == (None, None, [None])
    assert detect_views_v3(page(), None, None, SCALE) == (None, None, [])


def test_a_membership_failure_keeps_the_v3_views(monkeypatch):
    """Design §2.6: a membership failure yields None for the rows (v2's box
    rule on v3's views), not the banded order for the whole drawing; and a
    stats failure must not lose the views either."""
    from app.pipeline import views as V
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    rect(d, 220, 40, 320, 140)
    anchors = [(40 * MM, 90 * MM), (220 * MM, 90 * MM)]
    want, _, _ = V.detect_views_v3(im, None, anchors, SCALE)
    assert want and len(want) == 2

    def boom(*a, **k):
        raise RuntimeError("membership")
    monkeypatch.setattr(V, "_label_near", boom)
    stats = {}
    views, method, members = V.detect_views_v3(im, None, anchors, SCALE, stats=stats)
    assert (views, method, members) == (want, "ink", [None, None])

    monkeypatch.undo()
    monkeypatch.setattr(V, "fold_satellites", boom)     # only the stats call it on this path
    views, method, members = V.detect_views_v3(im, None, anchors, SCALE, stats={})
    assert views == want and method == "ink" and None not in members


def test_v3_stats_count_islands_reclassified_from_count_to_ink():
    from app.pipeline.views import detect_views_v3
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    rect(d, 220, 40, 320, 140)                 # one balloon: v2 satellite, v3 part
    anchors = [(60 * MM, 40 * MM)] * 3 + [(220 * MM, 90 * MM)]
    stats = {}
    detect_views_v3(im, None, anchors, SCALE, stats=stats)
    # members_via_satellite: anchors whose label belongs to a satellite island
    # (their part comes from box distance, design §2.1); none here, both are parts.
    assert stats == {"islands": 2, "islands_satellite_to_part": 1,
                     "islands_part_to_satellite": 0, "members_via_satellite": 0,
                     "parts_without_balloons": 0}


def test_v3_stats_count_parts_no_anchor_belongs_to():
    """v3 keeps a part with no balloon on it (a table or notes block outside
    the title box) where v2's fold_satellites dropped it; such a view enters
    view ranking, so it is counted."""
    from app.pipeline.views import detect_views_v3
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    rect(d, 220, 40, 320, 140)                 # no anchor near it
    stats = {}
    views, _, members = detect_views_v3(im, None, [(40 * MM, 90 * MM)], SCALE, stats=stats)
    assert len(views) == 2 and members == [0]
    assert stats["parts_without_balloons"] == 1


def test_a_satellites_balloons_go_to_the_nearest_part():
    """With two parts, 'always parts[0]' must fail."""
    from app.pipeline.views import detect_views_v3
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140, w=int(3 * MM))
    rect(d, 220, 40, 320, 140, w=int(3 * MM))
    rect(d, 335, 60, 347, 70)                  # small island beside the SECOND part
    anchors = [(40 * MM, 90 * MM), (220 * MM, 90 * MM), (341 * MM, 65 * MM)]
    stats = {}
    views, method, members = detect_views_v3(im, None, anchors, SCALE, stats=stats)
    assert len(views) == 2 and members[0] != members[1]
    assert members[2] == members[1]
    assert stats["members_via_satellite"] == 1


def test_trace_outer_walks_a_region_clockwise_and_skips_its_hole():
    """F1.3b's outline is the island's OUTER boundary only: a hole (the
    inside of an outlined part) must not become part of it."""
    import numpy as np
    from app.pipeline.views import _trace_outer
    m = np.zeros((6, 7), dtype=bool)
    m[1:5, 1:6] = True
    m[2:4, 2:5] = False                       # a hole
    assert _trace_outer(m) == [(1, 1), (6, 1), (6, 5), (1, 5)]


def test_trace_outer_follows_a_concave_notch():
    import numpy as np
    from app.pipeline.views import _trace_outer
    m = np.zeros((5, 5), dtype=bool)
    m[0:4, 0:1] = True                        # an L: a column...
    m[3:4, 0:4] = True                        # ...and a foot
    assert _trace_outer(m) == [(0, 0), (1, 0), (1, 3), (4, 3), (4, 4), (0, 4)]


def test_view_outlines_are_aligned_clockwise_and_capped():
    from app.pipeline.views import MAX_OUTLINE_VERTICES, detect_views, view_outlines
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    rect(d, 220, 40, 320, 140)
    anchors = [(40 * MM, 60 * MM)] * 3 + [(220 * MM, 90 * MM)] * 3
    views, method = detect_views(im, None, anchors, SCALE)
    outs = view_outlines(im, None, views, SCALE)
    assert method == "ink" and len(outs) == len(views) == 2
    for v, o in zip(views, outs):
        assert 3 <= len(o) <= MAX_OUTLINE_VERTICES
        assert all(isinstance(c, int) for p in o for c in p)
        # Starts at its top-left-most vertex and stays near its view box.
        assert o[0] == min(o, key=lambda p: (p[0] + p[1], p[1]))
        xs, ys = [p[0] for p in o], [p[1] for p in o]
        assert min(xs) <= v[0] and max(xs) >= v[2] - 1
        # Clockwise on screen (y down) = positive shoelace sum.
        s = sum(o[k][0] * o[(k + 1) % len(o)][1] - o[(k + 1) % len(o)][0] * o[k][1]
                for k in range(len(o)))
        assert s > 0


def test_view_outlines_none_where_there_is_no_island():
    from app.pipeline.views import view_outlines
    im = page()
    rect(ImageDraw.Draw(im), 40, 40, 140, 140)
    assert view_outlines(im, None, None, SCALE) is None
    assert view_outlines(im, None, [], SCALE) is None
    # A cluster-style box no island has: None for that view only.
    outs = view_outlines(im, None, [[1.0, 2.0, 3.0, 4.0]], SCALE)
    assert outs == [None]
    assert view_outlines(None, None, [[1.0, 2.0, 3.0, 4.0]], SCALE) == [None]
