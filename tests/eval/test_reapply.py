"""reapply_current_code re-derives what today's parser, today's review flags,
and today's ACTIVE policy rules would have produced from a stored dump's
raw_text -- the reconstruction score --reapply-policy relies on."""
from app.eval.models import PredictionDump
from app.eval.reapply import reapply_current_code
from app.eval.models import RunConfig
from app.models import Characteristic, ExtractionResult, Note, NoteBlock
from app.pipeline.parser import parse_value

SCALE = 300 / 72.0
RECT = (0.0, 0.0, 1191.0, 842.0)


def _dump(chars, notes=None):
    return PredictionDump(doc_id="D", config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars,
                                                  notes=notes))


def test_input_dump_is_not_mutated():
    c = Characteristic(pos=1, kind="dimension", char_type="Distance",
                       nominal="20", raw_text="20", confidence=0.99)
    dump = _dump([c])
    before = dump.model_dump_json()
    reapply_current_code(dump)
    assert dump.model_dump_json() == before


def test_a_stale_char_type_gets_todays_parse():
    """A gdt row whose text opens with a bare diameter sign and carries no
    recognised GD&T symbol: parser._gdt_type now infers Position for that
    shape (2026-09-25 fix), where the stored dump -- predicted before the
    fix -- still holds the old Flatness default."""
    raw = "Ø 0,05"
    # The gate: confirm today's parser actually disagrees with the stored
    # value, so this test would fail loudly if the fixture stopped exercising
    # the fix it is meant to probe.
    assert parse_value(raw, hint="gdt").char_type == "Position"
    c = Characteristic(pos=1, kind="gdt", char_type="Flatness", nominal="0",
                       upper_tol="0,05", lower_tol="0", raw_text=raw,
                       confidence=0.99)
    dump = _dump([c])
    out = reapply_current_code(dump)
    new = out.result.characteristics[0]
    assert new.char_type == "Position"
    assert new.pos == 1 and new.kind == "gdt" and new.confidence == 0.99


def test_rotation_ambiguity_survives_reapplication():
    c = Characteristic(pos=1, kind="dimension", char_type="Distance",
                       nominal="20", raw_text="20", confidence=0.99,
                       needs_review=True, review_reasons=["rotation ambiguity"])
    dump = _dump([c])
    out = reapply_current_code(dump)
    new = out.result.characteristics[0]
    assert new.needs_review is True
    assert "rotation ambiguity" in new.review_reasons


def test_identity_when_no_rules_are_active_and_fields_already_match_todays_parse(
        monkeypatch):
    """Built so every stored field is exactly what parse_value + review_flags
    produce for this raw_text today -- the gate for the runner-level identity
    test, isolated to reapply_current_code alone. ACTIVE_*_RULES are pinned to
    empty here because THIS test is about the reparse+reflag reconstruction,
    not about whatever rules happen to be shipped today."""
    from app.pipeline import policy_rules as pr
    monkeypatch.setattr(pr, "ACTIVE_FLAG_RULES", ())
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", ())
    c = Characteristic(pos=1, id="abc", kind="dimension", char_type="Distance",
                       nominal="20", raw_text="20", confidence=0.99,
                       needs_review=False, review_reasons=[])
    dump = _dump([c])
    out = reapply_current_code(dump)
    assert out.result.characteristics[0].model_dump() == c.model_dump()


def test_known_note_positions_feed_the_note_ref_check():
    top = Note(pos=101, text_en="x")
    ref = Characteristic(pos=1, kind="note", subtype="note_ref",
                         raw_text="999", note_ref_pos=999, confidence=0.99)
    dump = _dump([ref], notes=NoteBlock(region=RECT, notes=[top]))
    out = reapply_current_code(dump)
    new = out.result.characteristics[0]
    assert "unknown note reference" in new.review_reasons


# --- the general-tolerance arm (docs/plans/2026-10-05-general-tolerance-registration.md)

def _gentol_dump(chars):
    from app.models import TitleField
    d = _dump(chars)
    d.result.title_block = [TitleField(label="Tol", value="ISO 2768-mK")]
    return d


def test_fill_off_is_todays_reapply_exactly():
    """The invariant the registration pins: with the fill disabled the
    reordered path (drops -> fill -> flags) emits byte-identical rows."""
    c = Characteristic(pos=1, kind="dimension", char_type="Distance",
                       nominal="20", raw_text="20", confidence=0.99)
    d = _gentol_dump([c])
    assert (reapply_current_code(d, fill=False).model_dump_json()
            == reapply_current_code(d).model_dump_json())


def test_fill_on_fills_and_the_no_tolerance_flag_no_longer_fires():
    c = Characteristic(pos=1, kind="dimension", char_type="Distance",
                       nominal="20", raw_text="20", confidence=0.99)
    d = _gentol_dump([c])
    off = reapply_current_code(d, fill=False).result.characteristics[0]
    on = reapply_current_code(d, fill=True).result.characteristics[0]
    assert off.needs_review and not off.upper_tol
    assert (on.upper_tol, on.lower_tol) == ("0,2", "-0,2")
    assert not on.needs_review and on.review_reasons == []


def test_fill_on_keeps_other_flags():
    c = Characteristic(pos=1, kind="dimension", char_type="Distance",
                       nominal="20", raw_text="20", confidence=0.5)
    on = reapply_current_code(_gentol_dump([c]), fill=True)
    new = on.result.characteristics[0]
    assert new.upper_tol == "0,2"
    assert new.needs_review and new.review_reasons == ["low OCR confidence"]


def test_fill_runs_after_drops_so_a_dropped_row_is_never_filled():
    """contained_duplicate drops a box strictly inside a larger, related one
    at no higher confidence. The survivor is the outer box, and only it may
    be filled -- filling before dropping would have filled the dropped one
    too, harmlessly here, but a fill must never be what decides a drop."""
    from app.pipeline import policy_rules as pr
    outer = Characteristic(pos=1, kind="dimension", char_type="Distance",
                           nominal="20", raw_text="20", confidence=0.99,
                           target_region=(100.0, 100.0, 300.0, 160.0))
    inner = outer.model_copy(update={"pos": 2, "confidence": 0.9,
                                     "target_region": (120.0, 110.0,
                                                       200.0, 150.0)})
    # the gate: the fixture must actually trip the active drop rule
    assert [c.pos for c in pr.apply_drop_stages([outer, inner],
                                                pr.ACTIVE_DROP_STAGES)] == [1]
    on = reapply_current_code(_gentol_dump([outer, inner]), fill=True)
    assert [c.pos for c in on.result.characteristics] == [1]
    assert on.result.characteristics[0].upper_tol == "0,2"


def test_a_verifier_verdict_survives_reapplication():
    """Verdicts are produced on the GPU host and written into the dumps;
    re-scoring re-parses every row, and a field it does not restore is
    silently erased -- the verdicts would vanish before they were priced."""
    c = Characteristic(pos=1, kind="dimension", char_type="Distance",
                       nominal="20", upper_tol="0,1", lower_tol="-0,1",
                       raw_text="20 ±0,1", confidence=0.995, verifier_p=0.31)
    out = reapply_current_code(_dump([c]))
    assert out.result.characteristics[0].verifier_p == 0.31


# --- the suggestion tray must not move any measurement ---------------------

def _tray_row(**kw):
    base = dict(pos=1, kind="dimension", char_type="Distance", nominal="20",
                upper_tol="0,1", lower_tol="-0,1", raw_text="20 ±0,1",
                confidence=0.995, target_region=(0.0, 0.0, 100.0, 40.0))
    base.update(kw)
    return Characteristic(**base)


def test_suggestions_never_reach_the_scorer():
    """Scoring reads characteristics only: a dump with suggestions scores
    exactly as without them, so delivered precision cannot see the tray."""
    from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                                 ReviewCostWeights)
    from app.eval.score import score_doc
    c = _tray_row(target_region=(400.0, 400.0, 520.0, 440.0))
    s = _tray_row(pos=0, suggested=True,
                  target_region=(900.0, 900.0, 1000.0, 940.0))
    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=RECT,
                   characteristics=[GoldCharacteristic(
                       balloon=1, position_pt=(110, 101), char_type="Distance",
                       nominal="20")])
    plain = _dump([c])
    with_s = _dump([c])
    with_s.result.suggestions = [s]
    w, p = ReviewCostWeights(), MatchParams()
    assert score_doc(plain, gold, w, p).model_dump() == \
        score_doc(with_s, gold, w, p).model_dump()


def test_reapply_starts_from_characteristics_plus_suggestions():
    """A dump predicted WITH the tray holds stage-2 drops in suggestions;
    reapplying today's policy must see the same pre-drop set the pipeline
    saw, or every later drop_check on new dumps would price the wrong set."""
    keep = _tray_row()
    sugg = _tray_row(pos=0, confidence=0.9, suggested=True,
                     target_region=(500.0, 0.0, 600.0, 40.0))
    # stored as a suggestion, but today's policy would KEEP it: it only comes
    # back as a characteristic if reapply really starts from the union
    revived = _tray_row(pos=0, confidence=0.999, suggested=True,
                        target_region=(900.0, 0.0, 1000.0, 40.0))
    d = _dump([keep])
    d.result.suggestions = [sugg, revived]
    out = reapply_current_code(d)
    assert sorted(c.confidence for c in out.result.characteristics) == \
        [0.995, 0.999]
    assert all(not c.suggested for c in out.result.characteristics)
    assert [(c.suggested, c.confidence) for c in out.result.suggestions] == \
        [(True, 0.9)]


def test_reapply_of_a_pre_tray_dump_yields_its_drops_as_suggestions():
    """Old dumps carry their stage-2 rows in characteristics; reapplying now
    moves them to suggestions -- characteristics stay exactly what was
    scored before, so no digest moves."""
    keep = _tray_row()
    low = _tray_row(pos=2, confidence=0.9,
                    target_region=(500.0, 0.0, 600.0, 40.0))
    out = reapply_current_code(_dump([keep, low]))
    assert [c.pos for c in out.result.characteristics] == [1]
    assert [c.confidence for c in out.result.suggestions] == [0.9]


def test_reapply_prices_a_named_flag_rule_through_the_real_policy():
    """class_check prices material_core by re-running the post-read policy
    with that flag: a flagged material row is out of material_kind's reach
    (it drops only unflagged rows) and stays in front of a reviewer; under the
    default flags the same row is dropped to the tray."""
    row = _tray_row(kind="material", char_type="", nominal="", upper_tol="",
                    lower_tol="", raw_text="S235JR", confidence=0.9)
    out = reapply_current_code(_dump([row]), flag_rules=("material_core",))
    assert [c.raw_text for c in out.result.characteristics] == ["S235JR"]
    assert out.result.characteristics[0].needs_review
    assert not out.result.suggestions
    # material_core is now in the defaults, so the "without it" half names the
    # pre-stage-3 flag list explicitly; the default must match the named run.
    out = reapply_current_code(
        _dump([row]), flag_rules=("nondim_kind", "no_tolerance", "limit_filled"))
    assert not out.result.characteristics
    assert [c.raw_text for c in out.result.suggestions] == ["S235JR"]
    out = reapply_current_code(_dump([row]))
    assert [c.raw_text for c in out.result.characteristics] == ["S235JR"]


# --- drop stage 4 (B3b): only where the dump STORES its tables --------------

TABLE = (0.0, 0.0, 200.0, 100.0)


def _table_dump(regions):
    inside = _tray_row()                                    # centre (50, 20)
    outside = _tray_row(pos=2, target_region=(800.0, 600.0, 900.0, 640.0))
    d = _dump([inside, outside])
    d.result.table_regions = regions
    return d


def test_reapply_applies_the_table_stage_where_regions_are_stored():
    """A dump predicted with B3b stores its page's tables, so today's code
    re-derives stage 4 exactly: the row inside goes to the tray with the
    table reason, the one outside stays a balloon."""
    from app.pipeline.tables import TABLE_REASON
    out = reapply_current_code(_table_dump([TABLE]))
    assert [c.pos for c in out.result.characteristics] == [2]
    assert len(out.result.suggestions) == 1
    assert out.result.suggestions[0].suggested
    assert TABLE_REASON in out.result.suggestions[0].review_reasons


def test_reapply_skips_the_table_stage_on_a_dump_without_regions():
    """None = not measured (every dump from before B3b shipped). Reapply
    cannot know the page's tables, so it leaves the rows alone; the runner
    counts such documents as table_drop_not_measured instead."""
    out = reapply_current_code(_table_dump(None))
    assert [c.pos for c in out.result.characteristics] == [1, 2]
    assert not out.result.suggestions


def test_reapplying_a_stage_4_dump_is_idempotent():
    """A dump predicted WITH stage 4 already holds the table row in its
    suggestions; reapply starts from characteristics + suggestions and must
    land on the same split, with the reason once, not twice."""
    from app.pipeline.tables import TABLE_REASON
    once = reapply_current_code(_table_dump([TABLE]))
    twice = reapply_current_code(once)
    assert [c.pos for c in twice.result.characteristics] == [2]
    assert twice.result.suggestions[0].review_reasons.count(TABLE_REASON) == 1


def test_pinned_bases_never_get_the_table_stage():
    """class_check, drop_check and policy_check price against PINNED bases
    (CLAUDE.md §2) by naming their stages; stage 4 must not leak into them,
    or every pinned control would move when a new dump stores tables."""
    from app.pipeline import policy_rules as pr
    out = reapply_current_code(_table_dump([TABLE]),
                               drop_stages=pr.ACTIVE_DROP_STAGES)
    assert [c.pos for c in out.result.characteristics] == [1, 2]


def test_the_table_stage_follows_its_switch(monkeypatch):
    from app.pipeline import tables
    monkeypatch.setattr(tables, "ACTIVE_TABLE_DROP", None)
    out = reapply_current_code(_table_dump([TABLE]))
    assert [c.pos for c in out.result.characteristics] == [1, 2]
