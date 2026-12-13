"""Boxed callouts in a square-cornered single-cell rectangle are not ballooned;
rounded rectangles and multi-cell GD&T frames are. Synthetic images only."""
import fitz
from PIL import Image, ImageDraw

from app.models import Characteristic
from app.pipeline import boxes as bx
from app.pipeline.ballooned_pdf import _leader_segment
from app.pipeline.detect import Detection
from app.pipeline.extract import drop_plain_rectangle_detections


def _page(w=500, h=300):
    return Image.new("RGB", (w, h), "white")


def _sharp(d, box):
    d.rectangle(box, outline="black", width=3)
    d.text((box[0] + 12, box[1] + 8), "101", fill="black")


def _pill(d, box):
    d.rounded_rectangle(box, radius=(box[3] - box[1]) // 2, outline="black", width=3)
    d.text((box[0] + 20, box[1] + 8), "501", fill="black")


def test_sharp_rectangle_is_found_and_rounded_is_not():
    img = _page()
    d = ImageDraw.Draw(img)
    _sharp(d, [40, 40, 140, 84])
    _pill(d, [200, 40, 400, 84])
    rects = bx.find_plain_rectangles(img)
    assert len(rects) == 1
    assert rects[0][0] < 60 and rects[0][2] < 160


def test_multi_cell_gdt_frame_is_not_plain():
    img = _page()
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 240, 84], outline="black", width=3)
    d.line([100, 40, 100, 84], fill="black", width=3)
    d.line([170, 40, 170, 84], fill="black", width=3)
    assert bx.find_plain_rectangles(img) == []


def test_in_plain_rectangle_needs_near_coincidence():
    rect = (40, 40, 140, 84)
    assert bx.in_plain_rectangle((44, 44, 136, 80), [rect])
    # a callout merely inside a much larger frame is not a boxed one
    assert not bx.in_plain_rectangle((60, 50, 90, 70), [(0, 0, 400, 280)])
    assert not bx.in_plain_rectangle((300, 40, 360, 80), [rect])


def test_extract_drops_boxed_detections_only(monkeypatch):
    monkeypatch.setenv("SINDRI_DROP_PLAIN_RECTS", "1")
    img = _page()
    d = ImageDraw.Draw(img)
    _sharp(d, [40, 40, 140, 84])
    _pill(d, [200, 40, 400, 84])
    dets = [Detection(box=(40, 40, 141, 85), kind="theoretical", conf=0.8),
            Detection(box=(200, 40, 401, 85), kind="dimension", conf=0.9),
            Detection(box=(40, 150, 120, 180), kind="dimension", conf=0.9)]
    kept = drop_plain_rectangle_detections(img, dets)
    assert [k.box for k in kept] == [dets[1].box, dets[2].box]


def test_the_filter_is_off_by_default(monkeypatch):
    """r6 (2026-12-02, docs/plans/2026-12-01-d1-result.md): on dev the filter
    dropped 15 boxed callouts gold DOES balloon (matched note 9 -> 2, theoretical
    11 -> 3): missed +11, escaped_error +2, matched precision 0.875 -> 0.840,
    for 63 fewer false balloons that were mostly flagged already. Operator
    decision: off by default, kept as an arm (SINDRI_DROP_PLAIN_RECTS=1)."""
    monkeypatch.delenv("SINDRI_DROP_PLAIN_RECTS", raising=False)
    img = _page()
    _sharp(ImageDraw.Draw(img), [40, 40, 140, 84])
    dets = [Detection(box=(40, 40, 141, 85), kind="theoretical", conf=0.8)]
    assert drop_plain_rectangle_detections(img, dets) == dets


def test_policy_records_the_filter_only_when_on(monkeypatch):
    """Unset records nothing, so a default run's RunConfig equals r6-d1's
    (which ran with =0) and that run stays the matched dev control."""
    from app.pipeline.review import active_review_policy
    monkeypatch.delenv("SINDRI_DROP_PLAIN_RECTS", raising=False)
    assert "detect_filters" not in active_review_policy()
    monkeypatch.setenv("SINDRI_DROP_PLAIN_RECTS", "0")
    assert "detect_filters" not in active_review_policy()
    monkeypatch.setenv("SINDRI_DROP_PLAIN_RECTS", "1")
    assert active_review_policy()["detect_filters"] == ["plain_rect"]


def test_export_share_drops_boxed_rows_and_renumbers(tmp_path):
    import export_share
    scale = 300 / 72.0
    pdf = tmp_path / "d.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.draw_rect(fitz.Rect(30, 30, 80, 50), color=(0, 0, 0), width=1.5)   # sharp box
    page.insert_text((38, 45), "101", fontsize=10)
    page.insert_text((150, 120), "8.6", fontsize=10)
    doc.save(pdf)
    doc.close()
    boxed = Characteristic(pos=1, target_region=(30 * scale, 30 * scale, 80 * scale, 50 * scale))
    plain = Characteristic(pos=2, target_region=(148 * scale, 108 * scale, 175 * scale, 122 * scale))
    kept, dropped = export_share.refresh_rows([boxed, plain], pdf, scale, drop_boxed=True)
    assert dropped == 1
    assert [c.target_region for c in kept] == [plain.target_region]
    assert kept[0].pos == 1 and kept[0].balloon_xy is not None


def test_export_follows_the_pipelines_filter_setting_by_default(tmp_path, monkeypatch):
    """The export re-applies the plain-rectangle drop to stored rows. Since r6
    the pipeline does NOT drop them by default (docs/plans/2026-12-01-d1-result.md),
    and an export that still did would hand the client fewer balloons than the
    run it was made from. Unset -> keep; SINDRI_DROP_PLAIN_RECTS=1 -> drop."""
    import export_share
    scale = 300 / 72.0
    pdf = tmp_path / "d.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.draw_rect(fitz.Rect(30, 30, 80, 50), color=(0, 0, 0), width=1.5)   # sharp box
    page.insert_text((38, 45), "101", fontsize=10)
    doc.save(pdf)
    doc.close()

    def boxed():
        return Characteristic(pos=1, target_region=(30 * scale, 30 * scale, 80 * scale, 50 * scale))
    monkeypatch.delenv("SINDRI_DROP_PLAIN_RECTS", raising=False)
    assert export_share.refresh_rows([boxed()], pdf, scale)[1] == 0
    monkeypatch.setenv("SINDRI_DROP_PLAIN_RECTS", "1")
    assert export_share.refresh_rows([boxed()], pdf, scale)[1] == 1


def test_export_share_refreshes_suggestions_like_the_pipeline(tmp_path):
    """Tray rows get the same plain-rectangle drop as the confirmed rows and
    are placed AFTER them (extract.py's order), keeping pos 0 -- so a bundle
    built from a dump shows the tray exactly as a fresh run would."""
    import export_share
    scale = 300 / 72.0
    pdf = tmp_path / "d.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.draw_rect(fitz.Rect(30, 30, 80, 50), color=(0, 0, 0), width=1.5)   # sharp box
    page.insert_text((38, 45), "101", fontsize=10)
    page.insert_text((150, 120), "8.6", fontsize=10)
    page.insert_text((150, 160), "4.2", fontsize=10)
    doc.save(pdf)
    doc.close()
    plain = Characteristic(pos=1, target_region=(148 * scale, 108 * scale, 175 * scale, 122 * scale))
    boxed_s = Characteristic(pos=0, suggested=True,
                             target_region=(30 * scale, 30 * scale, 80 * scale, 50 * scale))
    plain_s = Characteristic(pos=0, suggested=True, balloon_xy=(1, 1),
                             target_region=(148 * scale, 148 * scale, 175 * scale, 162 * scale))
    kept, sugg, dropped = export_share.refresh_result(
        [plain], pdf, scale, suggestions=[boxed_s, plain_s], drop_boxed=True)
    assert dropped == 1
    assert [c.target_region for c in kept] == [plain.target_region]
    assert [c.target_region for c in sugg] == [plain_s.target_region]
    assert sugg[0].pos == 0 and sugg[0].balloon_xy not in (None, (1, 1))


def test_refresh_result_reports_the_views_it_numbered_with(tmp_path):
    """F1: the bundle must store the views the rows were numbered by, so the
    review UI renumbers identically. Without views_out the return is unchanged."""
    import export_share
    scale = 300 / 72.0
    pdf = tmp_path / "d.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((150, 120), "8.6", fontsize=10)
    doc.save(pdf)
    doc.close()
    row = Characteristic(pos=1, target_region=(148 * scale, 108 * scale, 175 * scale, 122 * scale))
    row2 = Characteristic(pos=2, target_region=(20 * scale, 20 * scale, 45 * scale, 34 * scale))
    vo = {}
    kept, _, _ = export_share.refresh_result([row, row2], pdf, scale, views_out=vo)
    # table_regions: drop stage 4 (B3b) ran on this render, so a bundle can store it.
    assert set(vo) == {"views", "views_method", "title_box", "view_outlines",
                       "table_regions"}
    # The returned rows were numbered by the returned views (the same check
    # the review UI will make when it renumbers).
    from app.pipeline import numbering
    assert [c.id for c in sorted(kept, key=lambda c: c.pos)] == [
        c.id for c in numbering.order(kept, vo["views"], vo["title_box"])]
    assert len(export_share.refresh_result([row], pdf, scale)) == 3


def test_refresh_result_stores_parts_and_reports_v2_and_stats(tmp_path):
    """F1.3a: rows leave refresh_result carrying their ink part, and the
    measurement tool can ask for the unchanged v2 detection and v3's stats."""
    import export_share
    scale = 300 / 72.0
    pdf = tmp_path / "d.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((150, 120), "8.6", fontsize=10)
    page.insert_text((30, 40), "4.2", fontsize=10)
    doc.save(pdf)
    doc.close()
    row = Characteristic(pos=1, target_region=(148 * scale, 108 * scale, 175 * scale, 122 * scale))
    row2 = Characteristic(pos=2, target_region=(28 * scale, 28 * scale, 55 * scale, 42 * scale))
    vo, v2, st = {}, {}, {}
    kept, _, _ = export_share.refresh_result(
        [row, row2], pdf, scale, views_out=vo, v2_views_out=v2, v3_stats_out=st,
        rule="v3")
    assert all(c.view is None or 0 <= c.view < len(vo["views"]) for c in kept)
    assert set(v2) == {"views", "views_method"}
    if vo["views_method"] == "ink":
        assert "islands" in st


def test_refresh_result_detects_views_from_the_rows_that_survive_the_boxed_drop(
        tmp_path, monkeypatch):
    """extract.py detects views after its policy drop, so a dropped row's
    anchor never shapes the clusters; the bundle path must agree or the same
    dump numbers differently in a bundle than in a fresh run."""
    import export_share
    import app.pipeline.views as views_mod
    scale = 300 / 72.0
    pdf = tmp_path / "d.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.draw_rect(fitz.Rect(30, 30, 80, 50), color=(0, 0, 0), width=1.5)
    page.insert_text((38, 45), "101", fontsize=10)
    page.insert_text((150, 120), "8.6", fontsize=10)
    doc.save(pdf)
    doc.close()
    boxed = Characteristic(pos=1, target_region=(30 * scale, 30 * scale, 80 * scale, 50 * scale))
    plain = Characteristic(pos=2, target_region=(148 * scale, 108 * scale, 175 * scale, 122 * scale))
    seen = {}
    real = views_mod.detect_views_v3

    def spy(image, title_box, anchors, sc, stats=None):
        seen["anchors"] = list(anchors)
        return real(image, title_box, anchors, sc, stats=stats)
    monkeypatch.setattr(views_mod, "detect_views_v3", spy)
    export_share.refresh_result([boxed, plain], pdf, scale, drop_boxed=True, rule="v3")
    assert len(seen["anchors"]) == 1


def test_leader_stops_outside_balloon_and_box():
    b = fitz.Point(100, 100)
    start, end = _leader_segment(b, (150, 150, 190, 170), 9.0, 2.5)
    assert abs(((start.x - 100) ** 2 + (start.y - 100) ** 2) ** 0.5 - 9.0) < 1e-6
    assert end.x <= 150 - 2.5 + 1e-6 or end.y <= 150 - 2.5 + 1e-6


def test_leader_omitted_when_balloon_touches_box():
    assert _leader_segment(fitz.Point(100, 100), (105, 105, 140, 120), 9.0, 2.5) is None


def _frame_with_stub(lw):
    """A 3-cell GD&T frame with a leader stub off the right edge, like the
    real ones: the stub stops the whole frame being found as one rectangle."""
    img = _page(700, 300)
    d = ImageDraw.Draw(img)
    d.rectangle([50, 50, 450, 130], outline="black", width=lw)
    d.line([150, 50, 150, 130], fill="black", width=lw)
    d.line([380, 50, 380, 130], fill="black", width=lw)
    d.line([450, 90, 600, 90], fill="black", width=lw)
    d.text((200, 80), "0.35", fill="black")
    return img


def test_gdt_frame_cells_are_never_dropped_at_any_line_weight():
    for lw in (3, 6):
        rects = bx.find_plain_rectangles(_frame_with_stub(lw))
        for det in ((50, 50, 451, 131),      # the whole frame
                    (50, 50, 152, 131),      # first (symbol) cell
                    (380, 50, 451, 131)):    # last (datum) cell
            assert not bx.in_plain_rectangle(det, rects), (lw, det)


def test_vertical_stack_of_boxed_numbers_is_still_plain():
    img = _page(300, 400)
    d = ImageDraw.Draw(img)
    for i, y in enumerate((40, 90, 140, 190)):
        d.rectangle([60, y, 160, y + 50], outline="black", width=3)
        d.text((95, y + 20), str(101 + i), fill="black")
    rects = bx.find_plain_rectangles(img)
    assert len(rects) >= 3


def test_refresh_result_defaults_to_v4_with_v2_views_and_outlines(tmp_path):
    """v3 was measured and not kept (docs/plans/2026-12-07-f1.3a-parts-result.md),
    so exports, campaign builds and share packs number by v4 (F1.3b): no stored
    part on any row, the views are detect_views' own, and the outlines ride
    alongside them, aligned (None entries where a view has none)."""
    import export_share
    from app.pipeline.views import detect_views
    from app.pipeline.numbering import point_of
    from app.pipeline import title_block as tb
    from PIL import Image
    scale = 300 / 72.0
    pdf = tmp_path / ("d." + "pdf")
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((150, 120), "8.6", fontsize=10)
    page.insert_text((30, 40), "4.2", fontsize=10)
    doc.save(pdf)
    doc.close()
    row = Characteristic(pos=1, target_region=(148 * scale, 108 * scale, 175 * scale, 122 * scale))
    row2 = Characteristic(pos=2, target_region=(28 * scale, 28 * scale, 55 * scale, 42 * scale))
    vo, page_png = {}, tmp_path / "page_copy.png"
    kept, _, _ = export_share.refresh_result([row, row2], pdf, scale, views_out=vo,
                                             page_out=page_png)
    assert all(c.view is None for c in kept)
    with Image.open(page_png) as im:
        im = im.convert("RGB")
        region = tb.locate_title_block(im)
        box = tuple(region.outer_box) if region is not None else None
        # input order: detection saw the rows before renumbering reordered them
        views, method = detect_views(im, box, [point_of(c) for c in (row, row2)], scale)
    assert vo["views"] == views and vo["views_method"] == method
    if method == "ink":
        assert len(vo["view_outlines"]) == len(views)


def _outlined_page(tmp_path):
    """Two outlined parts with a callout inside each: an ink page whose views
    have a traceable outline, so v4 has something to order along."""
    scale = 300 / 72.0
    pdf = tmp_path / ("d." + "pdf")
    doc = fitz.open()
    page = doc.new_page(width=400, height=250)
    for x, y in [(60, 60), (240, 140)]:
        page.draw_rect(fitz.Rect(x - 40, y - 40, x + 100, y + 40), width=2)
        page.insert_text((x, y), "8.6", fontsize=10)
    doc.save(pdf)
    doc.close()

    def rows():
        return [Characteristic(pos=i + 1, target_region=(
            (x - 2) * scale, (y - 12) * scale, (x + 25) * scale, (y + 3) * scale))
            for i, (x, y) in enumerate([(60, 60), (240, 140)])]
    return pdf, scale, rows


def test_refresh_result_v4_numbers_along_the_stored_outlines(tmp_path):
    import export_share
    from app.pipeline import numbering
    pdf, scale, rows = _outlined_page(tmp_path)
    vo = {}
    kept, _, _ = export_share.refresh_result(rows(), pdf, scale, views_out=vo)
    assert all(c.view is None for c in kept)
    assert vo["views_method"] == "ink"
    assert len(vo["view_outlines"]) == len(vo["views"])
    assert any(o is not None for o in vo["view_outlines"])
    assert [c.id for c in sorted(kept, key=lambda c: c.pos)] == [
        c.id for c in numbering.order(kept, vo["views"], vo["title_box"],
                                      outlines=vo["view_outlines"])]


def test_refresh_result_v2_is_the_control_without_outlines(tmp_path):
    import export_share
    from app.pipeline import numbering
    pdf, scale, rows = _outlined_page(tmp_path)
    vo = {}
    kept, _, _ = export_share.refresh_result(rows(), pdf, scale, views_out=vo, rule="v2")
    assert vo["view_outlines"] is None
    assert [c.id for c in sorted(kept, key=lambda c: c.pos)] == [
        c.id for c in numbering.order(kept, vo["views"], vo["title_box"])]


def test_refresh_result_banded_reproduces_the_pre_f1_numbering(tmp_path):
    """feedback_class_check matches the client's crossed balloons BY NUMBER,
    and round 1's exports were numbered by the banded order every pre-F1
    export carried. rule="banded" must give exactly that order -- here one
    part with a callout near each corner, where the clockwise spiral reads
    the bottom row right to left and the banded order left to right."""
    import export_share
    from app.pipeline import numbering
    scale = 300 / 72.0
    pdf = tmp_path / ("corners." + "pdf")
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.draw_rect(fitz.Rect(20, 20, 200, 140), width=2)
    spots = [(30, 40), (150, 40), (30, 125), (150, 125)]
    for x, y in spots:
        page.insert_text((x, y), "8.6", fontsize=10)
    doc.save(pdf)
    doc.close()

    def rows():
        return [Characteristic(pos=i + 1, id=f"r{i}", target_region=(
            (x - 2) * scale, (y - 12) * scale, (x + 25) * scale, (y + 3) * scale))
            for i, (x, y) in enumerate(spots)]
    vo = {}
    kept, _, _ = export_share.refresh_result(rows(), pdf, scale, views_out=vo,
                                             rule="banded")
    banded = [c.id for c in sorted(kept, key=lambda c: c.pos)]
    assert banded == [c.id for c in numbering.order(kept, None, None)]
    assert vo["views"] is None and vo["view_outlines"] is None
    shipped, _, _ = export_share.refresh_result(rows(), pdf, scale)
    assert banded != [c.id for c in sorted(shipped, key=lambda c: c.pos)]


def test_refresh_result_refuses_an_unknown_rule(tmp_path):
    import export_share
    import pytest
    pdf, scale, rows = _outlined_page(tmp_path)
    with pytest.raises(ValueError):
        export_share.refresh_result(rows(), pdf, scale, rule="v5")


def test_refresh_result_places_on_the_ring_by_default(tmp_path):
    """F3: the shipped export puts the outer band on the ring and reports what
    the pass did, so a fallback rate is measurable from the export itself."""
    import export_share
    pdf, scale, rows = _outlined_page(tmp_path)
    st = {}
    export_share.refresh_result(rows(), pdf, scale, place_stats_out=st)
    assert {"ring_bubbles", "ring_fallback", "radius_px"} <= set(st)
    # The keys alone would pass with the ring never reached (no outlines
    # passed through): the outlined part's outer band must actually ring.
    assert st["ring_bubbles"] > 0


def test_refresh_result_nearest_is_today_s_placement(tmp_path):
    """placement="nearest" must equal what v2 gives (no outlines, so no ring):
    that is the pre-F3 bubble placement the visual comparison needs."""
    import export_share
    pdf, scale, rows = _outlined_page(tmp_path)
    st = {}
    near, _, _ = export_share.refresh_result(rows(), pdf, scale, placement="nearest",
                                             place_stats_out=st)
    assert st["ring_bubbles"] == 0
    v2, _, _ = export_share.refresh_result(rows(), pdf, scale, rule="v2")
    assert [c.balloon_xy for c in near] == [c.balloon_xy for c in v2]


def test_refresh_result_refuses_an_unknown_placement(tmp_path):
    import export_share
    import pytest
    pdf, scale, rows = _outlined_page(tmp_path)
    with pytest.raises(ValueError):
        export_share.refresh_result(rows(), pdf, scale, placement="sideways")


def test_refresh_result_accepts_every_placement_mode(tmp_path):
    import export_share
    pdf, scale, rows = _outlined_page(tmp_path)
    for mode in ("ring", "ring-v1", "ring-v2", "ring-v3", "nearest"):
        kept, _, _ = export_share.refresh_result(rows(), pdf, scale, placement=mode)
        assert len(kept) == 2


def test_refresh_result_ring_v1_is_f3_as_measured(tmp_path):
    """ring-v1 through the export must equal place_balloons' own ring-v1 and
    never run the v2 guard (forced stays 0), so F3's numbers stay reproducible."""
    import export_share
    pdf, scale, rows = _outlined_page(tmp_path)
    st = {}
    v1, _, _ = export_share.refresh_result(rows(), pdf, scale, placement="ring-v1",
                                           place_stats_out=st)
    assert st["forced"] == 0 and st["ring_bubbles"] > 0
    v2, _, _ = export_share.refresh_result(rows(), pdf, scale, placement="ring-v2")
    assert len(v2) == len(v1)


def test_refresh_result_places_suggestions_with_the_confirmed_rows_as_prior(
        tmp_path, monkeypatch):
    """The tray pass must see the confirmed balloons or its leaders could cross
    them (ring-v2's guard is seeded from `prior`)."""
    import export_share
    pdf, scale, rows = _outlined_page(tmp_path)
    rs = rows()
    calls = []
    real = export_share.place_balloons

    def spy(chars, *a, **kw):
        calls.append((list(chars), kw.get("prior")))
        return real(chars, *a, **kw)
    monkeypatch.setattr(export_share, "place_balloons", spy)
    kept, sugg, _ = export_share.refresh_result(rs[:1], pdf, scale, suggestions=rs[1:])
    assert len(calls) == 2
    assert calls[1][1] is not None
    assert [id(c) for c in calls[1][1]] == [id(c) for c in calls[0][0]]


def test_main_passes_placement_through_to_export_one(tmp_path, monkeypatch):
    import export_share
    monkeypatch.delenv("CLAUDECODE", raising=False)
    seen = []

    def fake_export_one(dump_path, pdf_path, out_dir, keep_boxed=False, rule="v4",
                        stem=None, placement="ring"):
        seen.append(placement)
        (out_dir / f"{stem}.xlsx").write_text("x")
        return None, None, 1
    monkeypatch.setattr(export_share, "export_one", fake_export_one)
    root = tmp_path / "root"
    rd = root / "runs" / "run-a"
    rd.mkdir(parents=True)
    pdfs = tmp_path / "drawings"
    pdfs.mkdir()
    (pdfs / ("abc." + "pdf")).write_text("x")
    (rd / f"abc{export_share._PRED}").write_text("x")
    for extra, want in (([], "ring"), (["--placement", "nearest"], "nearest"),
                        (["--placement", "ring-v1"], "ring-v1"),
                        (["--placement", "ring-v2"], "ring-v2"),
                        (["--placement", "ring-v3"], "ring-v3")):
        out = tmp_path / f"out-{want}"
        assert export_share.main(["--root", str(root), "--pdfs", str(pdfs),
                                  "--out", str(out), "--run", "run-a",
                                  "--ids", "abc", *extra]) == 0
    assert seen == ["ring", "nearest", "ring-v1", "ring-v2", "ring-v3"]


def test_extraction_result_without_outlines_says_none():
    from app.models import ExtractionResult
    assert ExtractionResult(characteristics=[]).view_outlines is None


def test_export_run_never_overwrites_a_pair_with_the_same_doc_id(tmp_path, monkeypatch):
    """The same drawing can be both a feedback part and a dev pick, from two
    run dirs; one pair used to overwrite the other (F1.3a's renders). The
    second gets the run dir's name appended."""
    import export_share
    seen = []

    def fake_export_one(dump_path, pdf_path, out_dir, keep_boxed=False, rule="v4",
                        stem=None, placement="ring"):
        seen.append(stem)
        (out_dir / f"{stem}.xl").write_text("x")
        return None, None, 1
    monkeypatch.setattr(export_share, "export_one", fake_export_one)
    pdfs, out = tmp_path / "drawings", tmp_path / "out"
    pdfs.mkdir()
    out.mkdir()
    (pdfs / ("abc." + "pdf")).write_text("x")
    used = set()
    for run in ("run-a", "run-b"):
        rd = tmp_path / run
        rd.mkdir()
        (rd / f"abc{export_share._PRED}").write_text("x")
        assert export_share.export_run(rd, pdfs, out, ids=["abc"], used=used) == 0
    assert seen == ["abc", "abc_run-b"]
    assert sorted(p.name for p in out.glob("*.xl")) == ["abc.xl", "abc_run-b.xl"]
