"""View detection for F1 numbering (design §4): ink islands with the sheet
frame and title block stripped, callout clusters as the fallback, never
raising. Synthetic rasters only."""
from PIL import Image, ImageDraw

from app.pipeline.views import cluster_views, detect_views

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
