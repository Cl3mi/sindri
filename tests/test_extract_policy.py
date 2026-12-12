"""The pipeline applies the ACTIVE rules through the same functions the
counterfactual priced them with, and records them in RunConfig."""
from app.models import Characteristic
from app.pipeline import policy_rules as pr
from app.pipeline.detect import Detection
from app.pipeline.extract import _apply_active_policy
from app.pipeline.review import active_review_policy
from tests.conftest import StubVLMBackend


def test_active_policy_flags_and_drops_through_the_registry(monkeypatch):
    monkeypatch.setattr(pr, "ACTIVE_FLAG_RULES", ("nondim_kind",))
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", (("empty_read",),))
    a = Characteristic(pos=0, kind="gdt", raw_text="0,05",
                       target_region=(0, 0, 10, 10))
    b = Characteristic(pos=0, kind="dimension", raw_text="",
                       target_region=(20, 0, 30, 10))
    out = _apply_active_policy([a, b])
    assert out == [a]
    assert a.needs_review and pr.FLAG_REASONS["nondim_kind"] in a.review_reasons


def test_a_row_already_flagged_keeps_its_reasons_and_gains_the_rule(monkeypatch):
    monkeypatch.setattr(pr, "ACTIVE_FLAG_RULES", ("nondim_kind",))
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", ())
    a = Characteristic(pos=0, kind="gdt", raw_text="0,05", needs_review=True,
                       review_reasons=["low OCR confidence"],
                       target_region=(0, 0, 10, 10))
    _apply_active_policy([a])
    assert a.review_reasons == ["low OCR confidence",
                                pr.FLAG_REASONS["nondim_kind"]]


def test_run_config_records_the_active_rules(monkeypatch):
    monkeypatch.setattr(pr, "ACTIVE_FLAG_RULES", ("nondim_kind",))
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", ())
    pol = active_review_policy()
    assert pol["flag_rules"] == ["nondim_kind"]
    assert "drop_rules" not in pol


def test_no_active_rules_leaves_run_config_as_it_was(monkeypatch):
    monkeypatch.setattr(pr, "ACTIVE_FLAG_RULES", ())
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", ())
    monkeypatch.setenv("SINDRI_DROP_PLAIN_RECTS", "0")   # the detect filter is on by default
    from app.pipeline import conventions as conv
    monkeypatch.setattr(conv, "ACTIVE", conv.BASELINE)
    from app.pipeline import tables
    monkeypatch.setattr(tables, "ACTIVE_TABLE_DROP", None)   # drop stage 4 (B3b)
    # "No active rules" means a baseline run, so the balloon style is baseline too.
    monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "1.5")
    monkeypatch.setenv("SINDRI_BALLOON_LEADER_PT", "1.0")
    monkeypatch.setenv("SINDRI_BALLOON_SCALING", "off")
    assert active_review_policy() == {"review_low_conf": 0.8}


def test_extract_applies_active_drop_before_numbering_and_excludes_the_dropped_box(
        sample_pdf, tmp_path, monkeypatch):
    """extract() runs _apply_active_policy BEFORE number_characteristics
    (app/pipeline/extract.py), and the loose_text exclusion it hands
    title_block.loose_text must still cover a DROPPED box's region -- or that
    box's text resurfaces as a title field even though the row itself never
    reaches the caller. Exercised at the extract() level, not just on
    _apply_active_policy directly, so a regression in extract's WIRING
    (drop before numbering, pre-drop regions into exclude) fails here even if
    _apply_active_policy in isolation still behaves."""
    import app.pipeline.boxes as boxes_mod
    import app.pipeline.extract as extract_mod
    import app.pipeline.title_block as tb_mod

    monkeypatch.setattr(boxes_mod, "detect_boxes", lambda image: [])
    monkeypatch.setattr("app.pipeline.notes_block.locate_notes_block",
                        lambda image, backend: None)
    monkeypatch.setattr("app.pipeline.marks_block.locate_marks_block",
                        lambda image: None)
    monkeypatch.setattr("app.pipeline.title_block.locate_title_block",
                        lambda image: None)

    # A big dimension box wholly containing a small one, both reading the
    # same value -- exactly what contained_duplicate (in ACTIVE_DROP_STAGES by
    # default) drops. inner_box == box on both so extract skips
    # boxes.tighten_to_ink, which would otherwise perturb these coordinates.
    big = Detection(box=(20, 20, 220, 120), kind="dimension", conf=0.9,
                    inner_box=(20, 20, 220, 120))
    small = Detection(box=(40, 40, 90, 90), kind="dimension", conf=0.9,
                      inner_box=(40, 40, 90, 90))
    monkeypatch.setattr(extract_mod, "detect_characteristics",
                        lambda image, backend, **kw: [big, small])

    captured = {}

    def fake_loose_text(image, backend, exclude_boxes):
        captured["exclude"] = list(exclude_boxes)
        return []
    monkeypatch.setattr(tb_mod, "loose_text", fake_loose_text)

    backend = StubVLMBackend(detections=[], text="20")
    result = extract_mod.extract(sample_pdf, work_dir=tmp_path, dpi=300,
                                 backend=backend)
    rows = result.characteristics

    # One row survives the drop (equal confidence keeps the LARGER box: see
    # policy_rules._contained_duplicate's confidence-tie comment).
    assert len(rows) == 1
    assert rows[0].target_region == (20, 20, 220, 120)
    # pos is assigned by number_characteristics AFTER the drop, so it is
    # contiguous over the SURVIVING rows only, not the pre-drop count.
    assert sorted(r.pos for r in rows) == list(range(1, len(rows) + 1))
    # The dropped box's pre-drop region must still be excluded from
    # loose_text, or its text would resurface as an unlabelled title field.
    assert (40, 40, 90, 90) in captured["exclude"]


# --- the suggestion tray (docs/plans/2026-10-07-suggestion-tray-design.md) ---

def _dim(**kw):
    base = dict(pos=0, kind="dimension", raw_text="20 ±0,1", nominal="20",
                upper_tol="0,1", lower_tol="-0,1", confidence=0.995,
                target_region=(0, 0, 200, 60))
    base.update(kw)
    return Characteristic(**base)


def test_stage_two_drops_become_suggestions_and_stage_one_drops_vanish():
    from app.pipeline.extract import SUGGESTION_REASON, _policy_with_suggestions
    outer = _dim()
    dup = _dim(confidence=0.99, target_region=(60, 10, 140, 50))
    low = _dim(confidence=0.9, target_region=(500, 0, 600, 40))
    kept, suggestions = _policy_with_suggestions([outer, dup, low])
    assert kept == [outer]
    assert suggestions == [low] and low.suggested is True and low.pos == 0
    assert SUGGESTION_REASON in low.review_reasons
    assert dup not in suggestions


def test_apply_active_policy_still_returns_only_the_kept_rows():
    assert _apply_active_policy([_dim(confidence=0.9)]) == []


def test_run_config_records_the_conventions(monkeypatch):
    """A dump made with the new column rules must never be mistaken for one
    made without them (_reusable_dump compares the whole RunConfig)."""
    from app.pipeline import conventions as conv
    pol = active_review_policy()
    assert pol["conventions"] == list(conv.ACTIVE)
    monkeypatch.setattr(conv, "ACTIVE", conv.BASELINE)
    assert "conventions" not in active_review_policy()


def test_run_config_records_the_balloon_style():
    """Placement depends on the style, so a dump placed with it must never be
    config-identical to one placed before (_reusable_dump)."""
    pol = active_review_policy()
    assert pol["balloon_style"] == {"radius_pt": 9.0, "circle_pt": 1.75,
                                    "leader_pt": 1.25, "font_pt": 10.0,
                                    "ref_format": "A3", "scaling": "sqrt"}


def test_baseline_balloon_style_is_not_recorded(monkeypatch):
    monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "1.5")
    monkeypatch.setenv("SINDRI_BALLOON_LEADER_PT", "1.0")
    monkeypatch.setenv("SINDRI_BALLOON_SCALING", "off")
    assert "balloon_style" not in active_review_policy()


# ---- B1: tray reasons and the flag-rules seam (2026-11-28) ----------------
from app.models import Characteristic
from app.pipeline import policy_rules as _pr
from app.pipeline.extract import SUGGESTION_REASON, _policy_with_suggestions


def _row(pos, **kw):
    base = dict(pos=pos, target_region=(pos * 100, 0, pos * 100 + 50, 20),
                confidence=0.995, kind="dimension")
    base.update(kw)
    return Characteristic(**base)


def test_a_policy_class_drop_reaches_the_tray_with_its_own_reason():
    rows = [_row(1, raw_text="20", nominal="20", upper_tol="0,1", lower_tol="-0,1"),
            _row(2, raw_text="(12,5)", nominal="12,5", char_type="Reference")]
    stages = (("contained_duplicate",), (), ("reference_dim",))
    kept, sugg = _policy_with_suggestions(rows, stages, flag_rules=())
    assert [c.raw_text for c in kept] == ["20"]
    assert sugg[0].suggested and sugg[0].pos == 0
    assert sugg[0].review_reasons[-1] == _pr.DROP_REASONS["reference_dim"]
    assert SUGGESTION_REASON not in sugg[0].review_reasons


def test_a_phantom_drop_keeps_the_generic_tray_reason():
    rows = [_row(1, raw_text="20", nominal="20", upper_tol="0,1",
                 lower_tol="-0,1", confidence=0.9)]
    _, sugg = _policy_with_suggestions(rows, (("contained_duplicate",),
                                              ("conf_below_099",)), flag_rules=())
    assert sugg[0].review_reasons[-1] == SUGGESTION_REASON


def test_flag_rules_can_be_named_so_a_flag_candidate_can_be_priced():
    row = _row(1, kind="material", raw_text="S235JR", confidence=0.9)
    stages = (("contained_duplicate",), ("material_kind",))
    kept, sugg = _policy_with_suggestions([row], stages,
                                          flag_rules=("material_core",))
    assert kept == [row] and not sugg and row.needs_review
    row2 = _row(1, kind="material", raw_text="S235JR", confidence=0.9)
    kept, sugg = _policy_with_suggestions([row2], stages, flag_rules=())
    assert not kept and sugg == [row2]


def test_a_tray_reason_is_judged_on_the_list_its_stage_saw(monkeypatch):
    """Stage 0 removes A, so stage 1 sees [B, C] and drops C. A rule that
    depends on the list must be asked about THAT list: on the original
    [A, B, C] it would not fire, and on the final kept list [B] it would not
    fire for C either -- either mistake silently falls back to the generic
    reason."""
    monkeypatch.setitem(_pr.DROP_RULES, "t_first", lambda c, chars: c is chars[0])
    monkeypatch.setitem(_pr.DROP_RULES, "t_short_tail",
                        lambda c, chars: len(chars) <= 2 and c is chars[-1])
    monkeypatch.setitem(_pr.DROP_REASONS, "t_short_tail", "short-list reason")
    a, b, c = (_row(i, raw_text=str(i)) for i in (1, 2, 3))
    kept, sugg = _policy_with_suggestions([a, b, c],
                                          (("t_first",), ("t_short_tail",)),
                                          flag_rules=())
    assert kept == [b] and sugg == [c]
    assert c.review_reasons[-1] == "short-list reason"


def test_the_default_policy_sends_a_flagged_bare_count_to_the_tray():
    """End to end through the ACTIVE policy (no stages passed): a bare "4x"
    read with no tolerance is flagged by no_tolerance and then dropped by
    stage 3's count_multiplier -- a FLAGGED tray row, which stage 2 never
    produced -- carrying its own reason, while the dimension beside it ships."""
    rows = [_row(1, raw_text="20 ±0,1", nominal="20", upper_tol="0,1",
                 lower_tol="-0,1"),
            _row(5, raw_text="4x", nominal="4")]
    kept, sugg = _policy_with_suggestions(rows)
    assert [c.raw_text for c in kept] == ["20 ±0,1"]
    assert [c.raw_text for c in sugg] == ["4x"]
    assert sugg[0].needs_review and sugg[0].suggested and sugg[0].pos == 0
    assert sugg[0].review_reasons[-1] == _pr.DROP_REASONS["count_multiplier"]


def test_extract_numbers_by_the_views_it_returns(sample_pdf, tmp_path, monkeypatch):
    """F1 wiring: extract() must hand the views it detected to
    number_characteristics, and report the same views, or the review UI
    renumbers by a rule the stored `pos` never followed."""
    import app.pipeline.extract as extract_mod
    from app.pipeline import numbering

    monkeypatch.setattr("app.pipeline.notes_block.locate_notes_block",
                        lambda image, backend: None)
    monkeypatch.setattr("app.pipeline.marks_block.locate_marks_block",
                        lambda image: None)
    monkeypatch.setattr("app.pipeline.title_block.locate_title_block",
                        lambda image: None)
    # Left-to-right along a row, then one far below: banded reading order
    # (top-to-bottom, left-to-right) differs from the clockwise spiral the
    # views give, so ignoring the views changes the ids' order.
    dets = [Detection(box=b, kind="dimension", conf=0.9, inner_box=b)
            for b in [(20, 20, 70, 50), (300, 20, 350, 50),
                      (160, 20, 210, 50), (20, 400, 70, 430),
                      (300, 400, 350, 430), (160, 400, 210, 430)]]
    monkeypatch.setattr(extract_mod, "detect_characteristics",
                        lambda image, backend, **kw: dets)

    res = extract_mod.extract(sample_pdf, work_dir=tmp_path, dpi=300,
                              backend=StubVLMBackend(detections=[], text="20"))
    assert res.characteristics
    assert res.views_method in ("ink", "clusters")
    by_pos = [c.id for c in sorted(res.characteristics, key=lambda c: c.pos)]
    assert by_pos == [c.id for c in numbering.order(
        res.characteristics, res.views, res.title_box)]


def test_extract_ships_v2_and_stores_no_ink_part(tmp_path, monkeypatch):
    """Extraction ships views-spiral-v4: the views are still v2's (F1.3a's ink
    parts were not kept, docs/plans/2026-12-07-f1.3a-parts-result.md, so no row,
    balloon or suggestion stores a `view`), plus each ink view's outline, which
    numbering reads the balloons along (F1.3b)."""
    import app.pipeline.extract as extract_mod

    monkeypatch.setattr("app.pipeline.notes_block.locate_notes_block",
                        lambda image, backend: None)
    monkeypatch.setattr("app.pipeline.marks_block.locate_marks_block",
                        lambda image: None)
    monkeypatch.setattr("app.pipeline.title_block.locate_title_block",
                        lambda image: None)
    # A page with real ink under every anchor (sample's fixture has none there,
    # so every view would come back None and the test would prove nothing).
    import fitz
    drawing = tmp_path / ("ink." + "pdf")
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    spots = [(120, 120), (320, 120), (320, 280)]
    for x, y in spots:
        # An outlined part with the callout inside: an island above the
        # speck floor, so the ink path is usable.
        page.draw_rect(fitz.Rect(x - 40, y - 40, x + 100, y + 40), width=2)
        page.insert_text((x, y), "8.6 +0.1", fontsize=10)
    doc.save(drawing)
    doc.close()
    k = 300 / 72.0
    dets = [Detection(box=b, kind="dimension", conf=0.9, inner_box=b)
            for b in [(int((x - 2) * k), int((y - 12) * k),
                       int((x + 40) * k), int((y + 3) * k)) for x, y in spots]]
    monkeypatch.setattr(extract_mod, "detect_characteristics",
                        lambda image, backend, **kw: dets)
    # Force the last row into the tray: which policy rule sends rows there is
    # not what this test is about.
    real = extract_mod._policy_with_suggestions

    def tray_last(results, *a, **kw):
        kept, sugg = real(results, *a, **kw)
        return kept[:-1], [*sugg, kept[-1]]
    monkeypatch.setattr(extract_mod, "_policy_with_suggestions", tray_last)

    res = extract_mod.extract(drawing, work_dir=tmp_path, dpi=300,
                              backend=StubVLMBackend(detections=[], text="20"))
    assert res.suggestions and res.characteristics
    assert all(c.view is None for c in [*res.characteristics, *res.suggestions])
    from PIL import Image
    from app.pipeline.numbering import point_of
    from app.pipeline.views import detect_views
    with Image.open(tmp_path / "page.png") as im:
        want, method = detect_views(
            im.convert("RGB"), None,
            [point_of(c) for c in [*res.characteristics, *res.suggestions]], res.render_scale)
    assert [list(v) for v in res.views] == [list(v) for v in want]
    assert res.views_method == method
    assert res.view_outlines is not None and len(res.view_outlines) == len(res.views)
    assert any(o is not None for o in res.view_outlines)
    # F3: the outer band's bubbles sit on a ring just outside the outline. Each
    # callout is inside its part, so a bubble outside every outline can only
    # have come from the ring pass (nearest-blank would stay beside the text).
    from app.pipeline.numbering import _inside_poly
    polys = [o for o in res.view_outlines if o is not None]
    assert any(not any(_inside_poly(c.balloon_xy, p) for p in polys)
               for c in res.characteristics)


def test_extract_places_suggestions_with_the_confirmed_rows_as_prior(tmp_path, monkeypatch):
    """The tray pass is seeded with the confirmed balloons (F3.1), so a
    suggestion's leader cannot cross a real balloon's."""
    import fitz
    import app.pipeline.extract as extract_mod

    monkeypatch.setattr("app.pipeline.notes_block.locate_notes_block",
                        lambda image, backend: None)
    monkeypatch.setattr("app.pipeline.marks_block.locate_marks_block",
                        lambda image: None)
    monkeypatch.setattr("app.pipeline.title_block.locate_title_block",
                        lambda image: None)
    drawing = tmp_path / ("ink." + "pdf")
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    spots = [(120, 120), (320, 120), (320, 280)]
    for x, y in spots:
        page.draw_rect(fitz.Rect(x - 40, y - 40, x + 100, y + 40), width=2)
        page.insert_text((x, y), "8.6 +0.1", fontsize=10)
    doc.save(drawing)
    doc.close()
    k = 300 / 72.0
    dets = [Detection(box=b, kind="dimension", conf=0.9, inner_box=b)
            for b in [(int((x - 2) * k), int((y - 12) * k),
                       int((x + 40) * k), int((y + 3) * k)) for x, y in spots]]
    monkeypatch.setattr(extract_mod, "detect_characteristics",
                        lambda image, backend, **kw: dets)
    real = extract_mod._policy_with_suggestions

    def tray_last(results, *a, **kw):
        kept, sugg = real(results, *a, **kw)
        return kept[:-1], [*sugg, kept[-1]]
    monkeypatch.setattr(extract_mod, "_policy_with_suggestions", tray_last)
    calls = []
    real_place = extract_mod.place_balloons

    def spy(chars, *a, **kw):
        calls.append((list(chars), kw.get("prior")))
        return real_place(chars, *a, **kw)
    monkeypatch.setattr(extract_mod, "place_balloons", spy)

    res = extract_mod.extract(drawing, work_dir=tmp_path, dpi=300,
                              backend=StubVLMBackend(detections=[], text="20"))
    assert res.suggestions and res.characteristics
    assert len(calls) >= 2
    assert calls[1][1] is not None
    assert [id(c) for c in calls[1][1]] == [id(c) for c in calls[0][0]]
