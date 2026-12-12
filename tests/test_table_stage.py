"""B3b SHIPPED as drop stage 4 (docs/plans/2026-12-07-b3b-table-drop-result.md
§3): the client says no table is ballooned, and the operator saw tables still
ballooned on the latest renders. Shipped AS REGISTERED: a confirmed row whose
box centre is inside a ruled table goes to the TRAY (never deleted, never
exported unconfirmed), GD&T and material_core rows are spared, and it runs
after drop stages 1-3 and the flags. The page's tables are STORED on the
result so --reapply-policy can re-derive the stage from a dump alone."""
import pytest

from app.models import Characteristic
from app.pipeline import tables
from app.pipeline.detect import Detection
from tests.conftest import StubVLMBackend

REGION = (200, 200, 560, 360)


def _row(box=(300, 250, 340, 270), **kw):
    base = dict(pos=3, kind="dimension", raw_text="12", nominal="12",
                target_region=box)
    base.update(kw)
    return Characteristic(**base)


# --- the stage itself ---------------------------------------------------------

def test_move_table_rows_sends_table_rows_to_the_tray_with_a_reason():
    """A moved row becomes a suggestion exactly as a stage 2+ drop does
    (suggested, pos 0, a reviewer-readable reason appended), so the review UI
    shows it violet with a tooltip and no export writes it unconfirmed."""
    inside = _row(review_reasons=["missing tolerance"], needs_review=True)
    outside = _row(box=(900, 900, 940, 920))
    old = _row(box=(1000, 1000, 1040, 1020), suggested=True, pos=0)
    kept, sugg, n = tables.move_table_rows([inside, outside], [old], [REGION])
    assert kept == [outside] and n == 1
    assert sugg == [old, inside]
    assert inside.suggested and inside.pos == 0
    assert inside.review_reasons == ["missing tolerance", tables.TABLE_REASON]
    assert outside.pos == 3 and not outside.suggested


def test_move_table_rows_keeps_the_registered_exemptions():
    """GD&T frames and material / coating / weight rows stay balloons inside a
    table too: that is the rule as registered and priced."""
    gdt = _row(kind="gdt", raw_text="0.1")
    mat = _row(kind="material", raw_text="S235JR")
    kept, sugg, n = tables.move_table_rows([gdt, mat], [], [REGION])
    assert kept == [gdt, mat] and sugg == [] and n == 0


def test_move_table_rows_never_retags_existing_suggestions():
    """Only CONFIRMED rows are judged: a tray row inside a table is already
    not ballooned, and appending a second reason would misdescribe why."""
    old = _row(suggested=True, pos=0, review_reasons=["x"])
    kept, sugg, n = tables.move_table_rows([], [old], [REGION])
    assert sugg == [old] and old.review_reasons == ["x"] and n == 0


def test_no_regions_moves_nothing():
    r = _row()
    assert tables.move_table_rows([r], [], []) == ([r], [], 0)


# --- extraction --------------------------------------------------------------

@pytest.fixture
def quiet_page(monkeypatch):
    """extract() on the sample drawing with every locator silenced, so the
    only rows are the two canned detections below."""
    import app.pipeline.boxes as boxes_mod
    import app.pipeline.extract as extract_mod
    import app.pipeline.title_block as tb_mod
    monkeypatch.setattr(boxes_mod, "detect_boxes", lambda image: [])
    monkeypatch.setattr("app.pipeline.notes_block.locate_notes_block",
                        lambda image, backend: None)
    monkeypatch.setattr("app.pipeline.marks_block.locate_marks_block",
                        lambda image: None)
    monkeypatch.setattr(tb_mod, "locate_title_block", lambda image: None)
    monkeypatch.setattr(tb_mod, "loose_text", lambda image, backend, ex: [])
    inside = Detection(box=(300, 250, 340, 270), kind="dimension", conf=0.9,
                       inner_box=(300, 250, 340, 270))
    outside = Detection(box=(900, 900, 960, 930), kind="dimension", conf=0.9,
                        inner_box=(900, 900, 960, 930))
    monkeypatch.setattr(extract_mod, "detect_characteristics",
                        lambda image, backend, **kw: [inside, outside])
    return extract_mod


def _extract(extract_mod, sample_pdf, tmp_path):
    # "20" carries no tolerance, so no_tolerance flags both rows and drop
    # stage 2 (unflagged rows only) leaves them: only stage 4 can move one.
    return extract_mod.extract(sample_pdf, work_dir=tmp_path, dpi=300,
                               backend=StubVLMBackend(detections=[], text="20"))


def test_extract_stores_the_regions_and_trays_the_table_row(
        quiet_page, sample_pdf, tmp_path, monkeypatch):
    seen = []

    def fake_regions(image, *a, **kw):
        seen.append(image)
        return [REGION]
    monkeypatch.setattr(tables, "table_regions_or_none", fake_regions)
    res = _extract(quiet_page, sample_pdf, tmp_path)
    assert len(seen) == 1                       # computed ONCE per page
    assert res.table_regions == [REGION]
    assert [c.target_region for c in res.characteristics] == [(900, 900, 960, 930)]
    moved = [c for c in res.suggestions if c.target_region == (300, 250, 340, 270)]
    assert len(moved) == 1 and moved[0].suggested and moved[0].pos == 0
    assert tables.TABLE_REASON in moved[0].review_reasons
    # numbered AFTER the move: the surviving balloon is number 1
    assert res.characteristics[0].pos == 1


def test_extract_finds_tables_on_the_unmasked_page(
        sample_pdf, tmp_path, monkeypatch, quiet_page):
    """The title block is masked before detection, and it is a table itself
    (as priced by table_check, which renders the unmasked page). Tables must
    be found on the page as drawn, not on the detector's masked copy."""
    from PIL import Image
    import app.pipeline.title_block as tb_mod

    class _Region:
        outer_box = (1, 1, 50, 50)
    masked = []

    def fake_mask(image, region):
        m = Image.new("RGB", image.size, "white")
        masked.append(m)
        return m
    monkeypatch.setattr(tb_mod, "locate_title_block", lambda image: _Region())
    monkeypatch.setattr(tb_mod, "read_title_block", lambda image, r, b: [])
    monkeypatch.setattr(tb_mod, "mask_region", fake_mask)
    seen = []
    monkeypatch.setattr(tables, "table_regions_or_none",
                        lambda image, *a, **kw: seen.append(image) or [])
    _extract(quiet_page, sample_pdf, tmp_path)
    assert masked and seen and all(s is not m for s in seen for m in masked)


def test_a_table_failure_never_fails_the_drawing(
        quiet_page, sample_pdf, tmp_path, monkeypatch):
    """table_regions_or_none already returns None on its own errors; anything
    escaping it must still not fail extraction. Nothing was measured, so the
    stored value is None (not measured), never a lying []."""
    def boom(image, *a, **kw):
        raise RuntimeError("no")
    monkeypatch.setattr(tables, "table_regions_or_none", boom)
    res = _extract(quiet_page, sample_pdf, tmp_path)
    assert res.table_regions is None
    assert len(res.characteristics) == 2


def test_a_cv_failure_is_not_measured_rather_than_no_table(monkeypatch):
    """table_regions swallows every error into [] (what table_check priced
    with), which stored on a dump would claim "measured, no table". The
    stored value must come from table_regions_or_none: None on failure."""
    import app.pipeline.boxes as boxes_mod
    from PIL import Image

    def boom(*a, **kw):
        raise RuntimeError("cv")
    monkeypatch.setattr(boxes_mod, "_find_rectangles", boom)
    im = Image.new("RGB", (200, 200), "white")
    assert tables.table_regions_or_none(im) is None
    assert tables.table_regions(im) == []
    from app.pipeline.extract import _page_tables
    assert _page_tables(im) is None


def test_extract_stores_none_when_the_cv_fails(
        quiet_page, sample_pdf, tmp_path, monkeypatch):
    import app.pipeline.boxes as boxes_mod

    def boom(*a, **kw):
        raise RuntimeError("cv")
    monkeypatch.setattr(boxes_mod, "_find_rectangles", boom)
    res = _extract(quiet_page, sample_pdf, tmp_path)
    assert res.table_regions is None and len(res.characteristics) == 2


def test_the_stage_can_be_switched_off_and_still_measures(
        quiet_page, sample_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(tables, "ACTIVE_TABLE_DROP", None)
    monkeypatch.setattr(tables, "table_regions_or_none",
                        lambda image, *a, **kw: [REGION])
    res = _extract(quiet_page, sample_pdf, tmp_path)
    assert res.table_regions == [REGION]
    assert len(res.characteristics) == 2


# --- recording ---------------------------------------------------------------

def test_run_config_records_the_table_stage():
    """A run with stage 4 must differ in RunConfig from one without, or
    _reusable_dump could skip documents as "already predicted" across the
    change, and compare_runs's "table drop differs" warning (which reads this
    key) could not fire."""
    from app.pipeline.review import active_review_policy
    assert active_review_policy()["table_drop"] == "b3b-v1" == tables.TABLE_DROP


def test_run_config_omits_the_table_stage_when_off(monkeypatch):
    from app.pipeline.review import active_review_policy
    monkeypatch.setattr(tables, "ACTIVE_TABLE_DROP", None)
    assert "table_drop" not in active_review_policy()


def test_review_header_records_the_table_stage(sample_pdf):
    from app.review.header import build_header
    assert build_header(sample_pdf, consent=False)["pipeline"]["table_drop"] == "b3b-v1"


# --- the export refresh (share packs, campaign bundles) ----------------------

SCALE = 300 / 72.0


def _table_drawing(tmp_path):
    """A page with a ruled 3 x 4 table (points 40..160 x 40..88) and a
    dimension far from it. Returns (pdf, row in the table, row outside)."""
    import fitz
    pdf = tmp_path / "d.pdf"
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    for r in range(4):
        for c in range(3):
            x, y = 40 + 40 * c, 40 + 12 * r
            page.draw_rect(fitz.Rect(x, y, x + 40, y + 12), color=(0, 0, 0), width=1)
    page.insert_text((83, 62), "12", fontsize=8)
    page.insert_text((300, 220), "8.6", fontsize=10)
    doc.save(pdf)
    doc.close()
    s = SCALE
    cell = Characteristic(pos=1, kind="dimension", raw_text="12",
                          target_region=(82 * s, 54 * s, 96 * s, 63 * s))
    free = Characteristic(pos=2, kind="dimension", raw_text="8.6",
                          target_region=(298 * s, 208 * s, 325 * s, 222 * s))
    return pdf, cell, free


def test_refresh_result_trays_table_rows_and_reports_it(tmp_path):
    """Share packs and campaign bundles are rebuilt from stored dumps by
    refresh_result, which renders the page itself: computing the tables
    there makes them stop ballooning tables at once, with no GPU run. The
    table row joins the suggestions BEFORE numbering, so the survivors are
    numbered from 1; the regions reach views_out so a bundle can store them;
    the 3-tuple return is unchanged (a moved row is not a dropped one)."""
    import export_share
    pdf, cell, free = _table_drawing(tmp_path)
    vo, st = {}, {}
    kept, sugg, n = export_share.refresh_result(
        [cell, free], pdf, SCALE, views_out=vo, table_stats_out=st)
    assert [c.raw_text for c in kept] == ["8.6"] and kept[0].pos == 1
    assert [c.raw_text for c in sugg] == ["12"]
    assert sugg[0].suggested and sugg[0].pos == 0
    assert tables.TABLE_REASON in sugg[0].review_reasons
    assert n == 0
    assert st == {"tables": 1, "to_tray": 1}
    assert len(vo["table_regions"]) == 1


def test_refresh_result_can_keep_table_rows(tmp_path):
    """drop_tables=False reproduces an export made before B3b shipped
    (feedback_class_check must match round-1 numbers; numbering_check keeps
    its recorded measurements). Nothing is measured then: None, not []."""
    import export_share
    pdf, cell, free = _table_drawing(tmp_path)
    vo, st = {}, {}
    kept, sugg, _ = export_share.refresh_result(
        [cell, free], pdf, SCALE, views_out=vo, table_stats_out=st,
        drop_tables=False)
    assert sorted(c.raw_text for c in kept) == ["12", "8.6"] and not sugg
    assert vo["table_regions"] is None
    assert st == {"tables": None, "to_tray": 0}


def test_refresh_result_reports_a_cv_failure_as_not_measured(tmp_path, monkeypatch):
    import export_share
    import app.pipeline.boxes as boxes_mod
    pdf, cell, free = _table_drawing(tmp_path)

    def boom(*a, **kw):
        raise RuntimeError("cv")
    monkeypatch.setattr(boxes_mod, "_find_rectangles", boom)
    vo, st = {}, {}
    kept, sugg, _ = export_share.refresh_result(
        [cell, free], pdf, SCALE, views_out=vo, table_stats_out=st)
    assert len(kept) == 2 and not sugg
    assert st == {"tables": None, "to_tray": 0} and vo["table_regions"] is None


def test_the_export_refresh_follows_the_pipeline_switch(tmp_path, monkeypatch):
    """drop_tables None (the default) follows tables.ACTIVE_TABLE_DROP, as
    drop_boxed follows the pipeline's own switch: an export that trays what
    the pipeline keeps would hand the client fewer balloons than a run."""
    import export_share
    monkeypatch.setattr(tables, "ACTIVE_TABLE_DROP", None)
    pdf, cell, free = _table_drawing(tmp_path)
    rows, _ = export_share.refresh_rows([cell, free], pdf, SCALE)
    assert sorted(c.raw_text for c in rows) == ["12", "8.6"]


def test_refresh_rows_passes_the_table_switch_through(tmp_path):
    """refresh_rows is the client-share export's path: confirmed rows only,
    so a table row is simply no longer exported."""
    import export_share
    pdf, cell, free = _table_drawing(tmp_path)
    rows, _ = export_share.refresh_rows([cell.model_copy(), free.model_copy()], pdf, SCALE)
    assert [c.raw_text for c in rows] == ["8.6"]
    rows, _ = export_share.refresh_rows([cell, free], pdf, SCALE, drop_tables=False)
    assert len(rows) == 2
