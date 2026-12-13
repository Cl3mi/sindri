"""Gold-free rules over a finished Characteristic. The pipeline and the eval
counterfactual call the SAME functions, which is what makes the offline price
exact rather than an estimate."""
import random

from app.models import Characteristic
from app.pipeline import policy_rules as pr


def _c(pos=1, box=(0, 0, 100, 40), **kw):
    return Characteristic(pos=pos, target_region=box, **kw)


def test_flag_rules_fire_on_what_they_name():
    assert pr.FLAG_RULES["nondim_kind"](_c(kind="theoretical"))
    assert not pr.FLAG_RULES["nondim_kind"](_c(kind="dimension"))
    assert pr.FLAG_RULES["gdt_guessed"](_c(kind="gdt", raw_text="0,05 A"))
    assert not pr.FLAG_RULES["gdt_guessed"](_c(kind="gdt", raw_text="⌖ Ø0,1 A"))
    assert pr.FLAG_RULES["tall_box"](_c(box=(0, 0, 50, 80)))
    assert not pr.FLAG_RULES["tall_box"](_c(box=(0, 0, 50, 79)))
    assert pr.FLAG_RULES["diameter_sign"](_c(raw_text="Ø20"))
    assert pr.FLAG_RULES["multiline"](_c(raw_text="20\n+0,1"))
    assert not pr.FLAG_RULES["multiline"](_c(raw_text="20\n"))
    assert pr.FLAG_RULES["no_tolerance"](_c(kind="dimension", nominal="20"))
    assert not pr.FLAG_RULES["no_tolerance"](
        _c(kind="dimension", nominal="20", upper_tol="0,1"))
    # Reference (Klammermaß) rows carry no tolerance by definition -- not a
    # missing-tolerance fault.
    assert not pr.FLAG_RULES["no_tolerance"](
        _c(kind="dimension", char_type="Reference", nominal="20"))
    assert pr.FLAG_RULES["asymmetric_tol"](
        _c(kind="dimension", upper_tol="+0,2", lower_tol="-0,1"))
    assert not pr.FLAG_RULES["asymmetric_tol"](
        _c(kind="dimension", upper_tol="+0,1", lower_tol="-0,1"))


def test_asymmetric_tol_is_dimension_only_and_numeric():
    # GD&T rows carry upper_tol=<zone>, lower_tol="0" by construction -- that
    # is a zone width, not a sign asymmetry, so the rule must never fire on
    # a non-dimension row at all.
    gdt_row = _c(kind="gdt", raw_text="⌖ Ø0,1 A", upper_tol="0,1", lower_tol="0")
    assert not pr.FLAG_RULES["asymmetric_tol"](gdt_row)
    # Formatting differences (leading "+", trailing zero) must not read as
    # asymmetric: compare the values NUMERICALLY, not as strings.
    assert not pr.FLAG_RULES["asymmetric_tol"](
        _c(kind="dimension", upper_tol="+0,1", lower_tol="-0,10"))
    assert pr.FLAG_RULES["asymmetric_tol"](
        _c(kind="dimension", upper_tol="+0,2", lower_tol="-0,1"))


def test_apply_flag_rules_returns_one_reason_per_rule_that_fired():
    c = _c(kind="gdt", raw_text="0,05 A")
    assert pr.apply_flag_rules(c, ("nondim_kind", "gdt_guessed", "tall_box")) \
        == [pr.FLAG_REASONS["nondim_kind"], pr.FLAG_REASONS["gdt_guessed"]]


def test_every_flag_rule_has_a_human_reason():
    """review_reasons reaches a reviewer as a tooltip (app/static/js/table.js,
    viewer.js) -- a bare `rule:no_tolerance` there is jargon, not guidance."""
    assert set(pr.FLAG_REASONS) == set(pr.FLAG_RULES)
    for name, text in pr.FLAG_REASONS.items():
        assert isinstance(text, str) and text.strip(), name
        assert not text.startswith("rule:"), name


def test_contained_duplicate_drops_the_smaller_box_only():
    big = _c(pos=1, box=(0, 0, 100, 40), raw_text="20")
    small = _c(pos=2, box=(10, 5, 50, 35), raw_text="20")
    kept = pr.apply_drop_rules([big, small], ("contained_duplicate",))
    assert kept == [big]


def test_contained_duplicate_requires_a_content_relation():
    """Containment alone is not enough: an oversized phantom box (a detection
    artefact, a title-block frame) must not silently swallow every real
    callout that happens to fall inside it."""
    frame = _c(pos=1, box=(0, 0, 200, 200), raw_text="frame border")
    real = _c(pos=2, box=(10, 10, 50, 50), raw_text="20")
    kept = pr.apply_drop_rules([frame, real], ("contained_duplicate",))
    assert real in kept


def test_contained_duplicate_requires_matching_kind():
    """A note box's boilerplate text can happen to contain a real dimension's
    digits ("...SEE NOTE 5"), but a note and a dimension are never the same
    read -- so a cross-kind containment must never drop the real value."""
    note_box = _c(pos=1, box=(0, 0, 200, 50), kind="note",
                  raw_text="ISO 2768-m, SEE NOTE 5")
    real = _c(pos=2, box=(150, 10, 190, 40), kind="dimension", raw_text="5")
    kept = pr.apply_drop_rules([note_box, real], ("contained_duplicate",))
    assert real in kept


def test_contained_duplicate_substring_match_is_whole_token():
    """A bare digit-string containment check would match "5" inside "25" or
    "2768" -- require a WHOLE-TOKEN match so an unrelated number that happens
    to embed the small box's digits does not count as the same read."""
    big_25 = _c(pos=1, box=(0, 0, 100, 40), kind="dimension", raw_text="25")
    small_5 = _c(pos=2, box=(10, 5, 50, 35), kind="dimension", raw_text="5")
    kept = pr.apply_drop_rules([big_25, small_5], ("contained_duplicate",))
    assert small_5 in kept

    big_zone = _c(pos=1, box=(0, 0, 100, 40), kind="dimension",
                  raw_text="Ø20 ±0,1")
    small_frag = _c(pos=2, box=(10, 5, 50, 35), kind="dimension", raw_text="20")
    kept = pr.apply_drop_rules([big_zone, small_frag], ("contained_duplicate",))
    assert small_frag not in kept


def test_contained_duplicate_defers_to_the_more_confident_read():
    """contained_duplicate must not delete a callout that repeated_value_nearby
    would otherwise keep: if the smaller (contained) row is the MORE
    confident read, containment must not drop it, so the two rules together
    can settle on exactly one survivor instead of deleting both."""
    outer = _c(pos=1, box=(0, 0, 100, 40), kind="dimension", nominal="20",
               raw_text="20", confidence=0.80)
    inner = _c(pos=2, box=(10, 5, 50, 35), kind="dimension", nominal="20",
               raw_text="20", confidence=0.99)
    kept = pr.apply_drop_rules([outer, inner],
                               ("contained_duplicate", "repeated_value_nearby"))
    assert kept == [inner]


def test_contained_duplicate_chain_drops_only_up_to_the_largest():
    """A subset-of B subset-of C, all naming the same value: each smaller box
    is a duplicate of a still-larger one, but C has nothing bigger to defer
    to and survives."""
    c_box = _c(pos=3, box=(0, 0, 100, 100), nominal="20", raw_text="20")
    b_box = _c(pos=2, box=(10, 10, 60, 60), nominal="20", raw_text="20")
    a_box = _c(pos=1, box=(20, 20, 40, 40), nominal="20", raw_text="20")
    kept = pr.apply_drop_rules([a_box, b_box, c_box], ("contained_duplicate",))
    assert kept == [c_box]


def test_equal_boxes_are_never_both_dropped():
    """Ties keep both: `pos` is assigned by number_characteristics only AFTER
    the drop rules run, and `extract` discards its return value, so the list
    a rule sees is in raw detection order, not reading order -- no order is
    guaranteed twice. An order-dependent tie-break would make one call site
    disagree with another, and the offline price would stop being exact."""
    a = _c(pos=1, box=(0, 0, 100, 40))
    b = _c(pos=2, box=(0, 0, 100, 40))
    assert pr.apply_drop_rules([a, b], ("contained_duplicate",)) == [a, b]


def test_drop_rules_do_not_depend_on_pos():
    """pos is assigned strictly after the rules run, so a rule that reads
    `c.pos` (or relies on list order matching it) would disagree between the
    pipeline's pre-numbering call and a dump reloaded with pos already set."""
    chars = [_c(pos=i, box=(i * 7 % 50, i * 3 % 40, i * 7 % 50 + 30 + i,
                            i * 3 % 40 + 12), nominal=str(i % 3),
                raw_text=str(i % 3), kind=("note", "dimension")[i % 2],
                confidence=0.5 + (i % 4) / 10)
             for i in range(1, 12)]
    names = tuple(pr.DROP_RULES)
    base_ids = {id(c) for c in pr.apply_drop_rules(chars, names)}
    for c, new_pos in zip(chars, reversed(range(1, len(chars) + 1))):
        c.pos = new_pos
    renumbered_ids = {id(c) for c in pr.apply_drop_rules(chars, names)}
    assert renumbered_ids == base_ids


def test_drop_rules_are_order_independent():
    rng = random.Random(7)
    chars = [_c(pos=i, box=(i * 7 % 50, i * 3 % 40, i * 7 % 50 + 30 + i,
                            i * 3 % 40 + 12), nominal=str(i % 3),
                raw_text=str(i % 3), kind=("note", "dimension")[i % 2],
                confidence=0.5 + (i % 4) / 10)
             for i in range(1, 12)]
    names = tuple(pr.DROP_RULES)
    base = {c.pos for c in pr.apply_drop_rules(chars, names)}
    for _ in range(5):
        shuffled = chars[:]
        rng.shuffle(shuffled)
        assert {c.pos for c in pr.apply_drop_rules(shuffled, names)} == base


def test_repeated_value_nearby_requires_full_read_match():
    """GD&T rows all carry nominal '0' by construction (no dimension value);
    two stacked frames with different zones are different reads and must
    not collide just because their nominal happens to coincide."""
    a = _c(pos=1, box=(0, 0, 40, 20), kind="gdt", nominal="0",
           upper_tol="0,1", lower_tol="0", confidence=0.90)
    b = _c(pos=2, box=(0, 10, 40, 30), kind="gdt", nominal="0",
           upper_tol="0,2", lower_tol="0", confidence=0.95)
    assert not pr.DROP_RULES["repeated_value_nearby"](a, [a, b])
    assert not pr.DROP_RULES["repeated_value_nearby"](b, [a, b])


def test_repeated_value_nearby_is_non_transitive():
    """Dropping must chase a LOCAL maximum, not any more-confident neighbour
    transitively. row2 is more confident than row3 and within reach, but
    row2 is itself shadowed by row1 -- so row3 has no surviving neighbour to
    defer to and must be kept, even though naive transitivity would drop it."""
    row1 = _c(pos=1, box=(0, 10, 40, 30), nominal="20", confidence=0.99)
    row2 = _c(pos=2, box=(0, 60, 40, 80), nominal="20", confidence=0.90)
    row3 = _c(pos=3, box=(0, 110, 40, 130), nominal="20", confidence=0.80)
    kept = pr.apply_drop_rules([row1, row2, row3], ("repeated_value_nearby",))
    assert kept == [row1, row3]


def test_other_drop_rules():
    assert pr.DROP_RULES["empty_read"](_c(raw_text="  "), [])
    assert pr.DROP_RULES["no_digit"](_c(kind="dimension", raw_text="A-A"), [])
    assert not pr.DROP_RULES["no_digit"](_c(kind="dimension", raw_text="R5"), [])
    assert pr.DROP_RULES["theoretical_no_nominal"](_c(kind="theoretical"), [])
    assert pr.DROP_RULES["note_kind"](_c(kind="note"), [])
    assert pr.DROP_RULES["theoretical_kind"](_c(kind="theoretical",
                                                nominal="20"), [])
    near_hi = _c(pos=1, box=(0, 0, 40, 20), nominal="20", confidence=0.99)
    near_lo = _c(pos=2, box=(0, 30, 40, 50), nominal="20", confidence=0.90)
    far = _c(pos=3, box=(900, 900, 940, 920), nominal="20", confidence=0.5)
    chars = [near_hi, near_lo, far]
    assert pr.DROP_RULES["repeated_value_nearby"](near_lo, chars)
    assert not pr.DROP_RULES["repeated_value_nearby"](near_hi, chars)
    assert not pr.DROP_RULES["repeated_value_nearby"](far, chars)


def test_active_sets_are_exactly_what_the_result_docs_kept():
    """docs/plans/2026-09-25-policy-arms-result.md kept the flags and the first
    drop stage; docs/plans/2026-10-06-phantom-drops-result.md kept the second.
    Each passed its registered rule on train, dev and test. Change a result doc
    and this together, or not at all. limit_filled is decided by
    docs/plans/2026-11-27-limit-flag-registration.md; stage 3 and
    material_core by docs/plans/2026-11-28-ballooning-policy-result.md."""
    assert pr.ACTIVE_FLAG_RULES == ("nondim_kind", "no_tolerance",
                                    "limit_filled", "material_core")
    assert pr.ACTIVE_DROP_STAGES == (
        ("contained_duplicate",),
        ("conf_below_099", "material_kind", "tight_cluster"),
        ("count_multiplier", "theoretical_no_nominal", "note_number_list"),
    )
    assert pr.active_drop_rules() == (
        "contained_duplicate", "conf_below_099", "material_kind",
        "tight_cluster", "count_multiplier", "theoretical_no_nominal",
        "note_number_list")


def test_drop_stages_run_in_order_exactly_as_priced():
    """The phantom drops were priced on dumps contained_duplicate had ALREADY
    thinned. In one pass over the original list, tight_cluster would also see
    the duplicate contained_duplicate removes, and delete the box that
    survived it -- an outcome nobody priced."""
    outer = _c(pos=1, box=(0, 0, 200, 60), kind="dimension", raw_text="20",
               nominal="20", confidence=0.995)
    inner = _c(pos=2, box=(60, 10, 140, 50), kind="dimension", raw_text="20",
               nominal="20", confidence=0.99)
    one_pass = pr.apply_drop_rules([outer, inner], pr.active_drop_rules())
    staged = pr.apply_drop_stages([outer, inner], pr.ACTIVE_DROP_STAGES)
    assert [c.pos for c in one_pass] == []          # the unpriced outcome
    assert [c.pos for c in staged] == [1]           # what was priced


# --- the phantom drops (docs/plans/2026-10-06-phantom-drops-registration.md) ---
#
# Precision at any recall: each fires ONLY on a row that would ship unflagged.
# A flagged row is not delivered, so dropping it could only cost recall.

PHANTOM_DROPS = ("conf_below_090", "conf_below_095", "conf_below_099",
                 "material_kind", "tight_cluster")


def test_only_the_selected_phantom_configuration_is_active():
    for name in PHANTOM_DROPS:
        assert name in pr.DROP_RULES
    for name in ("conf_below_090", "conf_below_095"):
        assert name not in pr.active_drop_rules()


def test_confidence_drops_are_strict_thresholds():
    for name, t in (("conf_below_090", 0.90), ("conf_below_095", 0.95),
                    ("conf_below_099", 0.99)):
        rule = pr.DROP_RULES[name]
        assert rule(_c(confidence=t - 0.001), [])
        assert not rule(_c(confidence=t), [])


def test_material_drop_is_material_only():
    assert pr.DROP_RULES["material_kind"](_c(kind="material"), [])
    assert not pr.DROP_RULES["material_kind"](_c(kind="dimension"), [])


def test_tight_cluster_is_a_centre_within_50_px():
    a = _c(pos=1, box=(0, 0, 100, 40))           # centre (50, 20)
    near = _c(pos=2, box=(30, 0, 130, 40))       # centre (80, 20): 30 px
    far = _c(pos=3, box=(60, 0, 160, 40))        # centre (110, 20): 60 px
    assert pr.DROP_RULES["tight_cluster"](a, [a, near])
    assert pr.DROP_RULES["tight_cluster"](near, [a, near])
    assert not pr.DROP_RULES["tight_cluster"](a, [a, far])
    assert not pr.DROP_RULES["tight_cluster"](a, [a])


def test_no_phantom_drop_touches_a_flagged_row():
    flagged = dict(needs_review=True, review_reasons=["no tolerance read"])
    a = _c(pos=1, confidence=0.5, kind="material", **flagged)
    b = _c(pos=2, box=(5, 0, 105, 40), confidence=0.5, kind="material",
           **flagged)
    for name in PHANTOM_DROPS:
        assert not pr.DROP_RULES[name](a, [a, b]), name


def test_a_regionless_row_is_never_a_cluster_member():
    a = _c(pos=1)
    manual = Characteristic(pos=2, target_region=None)
    assert not pr.DROP_RULES["tight_cluster"](a, [a, manual])
    assert not pr.DROP_RULES["tight_cluster"](manual, [a, manual])


# --- the verifier candidates (docs/plans/2026-10-07-verifier-registration.md §4)

VERIFIER_DROPS = ("verifier_below_050", "verifier_below_070",
                  "verifier_below_090")


def test_verifier_drops_are_registered_and_not_active():
    for name in VERIFIER_DROPS:
        assert name in pr.DROP_RULES
        assert name not in pr.active_drop_rules()


def test_verifier_drops_are_strict_thresholds():
    for name, t in zip(VERIFIER_DROPS, (0.50, 0.70, 0.90)):
        rule = pr.DROP_RULES[name]
        assert rule(_c(verifier_p=t - 0.001), [])
        assert not rule(_c(verifier_p=t), [])


def test_a_row_without_a_verdict_is_never_dropped():
    for name in VERIFIER_DROPS:
        assert not pr.DROP_RULES[name](_c(verifier_p=None), [])


def test_verifier_drops_never_touch_a_flagged_row():
    row = _c(verifier_p=0.0, needs_review=True,
             review_reasons=["no tolerance read"])
    for name in VERIFIER_DROPS:
        assert not pr.DROP_RULES[name](row, [row])


def test_split_drop_stages_keeps_what_apply_keeps_and_names_each_stage():
    """The tray needs to know WHICH stage dropped a row: stage 1 deletes a
    duplicate, later stages make a suggestion. `kept` must be exactly
    apply_drop_stages's, or the shipped behaviour would drift."""
    outer = _c(pos=1, box=(0, 0, 200, 60), kind="dimension", raw_text="20",
               nominal="20", confidence=0.995)
    inner = _c(pos=2, box=(60, 10, 140, 50), kind="dimension", raw_text="20",
               nominal="20", confidence=0.99)
    low = _c(pos=3, box=(500, 0, 600, 40), kind="dimension", raw_text="7",
             nominal="7", confidence=0.9)
    kept, dropped = pr.split_drop_stages([outer, inner, low],
                                         pr.ACTIVE_DROP_STAGES)
    assert [c.pos for c in kept] == [1]
    assert [[c.pos for c in s] for s in dropped] == [[2], [3], []]   # stage 3 drops nothing here
    assert [c.pos for c in pr.apply_drop_stages([outer, inner, low],
                                                pr.ACTIVE_DROP_STAGES)] == [1]


# --- limit_filled (2026-11-27, docs/plans/2026-11-27-limit-flag-registration.md)

def test_limit_filled_flags_what_min_and_max_limit_write():
    """min_limit/max_limit fill one column with 0, which defeats no_tolerance;
    on a misread MIN row that flag was the only thing holding it in review
    (value-conventions result, 3/1/1 new silent errors)."""
    from app.pipeline.parser import parse_value
    for text in ("5 MIN", "Ø5 min.", "5 MAX", "R0,5 MAX"):
        c = parse_value(text)
        c.kind = "dimension"
        assert pr.FLAG_RULES["limit_filled"](c), text


def test_limit_filled_leaves_toleranced_and_plain_rows_alone():
    from app.pipeline.parser import parse_value
    for text in ("5 +0,1 MIN", "5 ±0,1", "5", "5 -0,1", "5 MINUTEN"):
        c = parse_value(text)
        c.kind = "dimension"
        assert not pr.FLAG_RULES["limit_filled"](c), text
    c = parse_value("5 MIN")
    c.kind = "gdt"
    assert not pr.FLAG_RULES["limit_filled"](c)


def test_limit_filled_is_active_and_explained():
    assert "limit_filled" in pr.ACTIVE_FLAG_RULES
    assert "limit_filled" in pr.FLAG_REASONS

# ---- B1 ballooning-policy candidates (2026-11-28) -------------------------

def _drops(name, c, chars=None):
    return pr.DROP_RULES[name](c, chars or [c])


def test_policy_class_drops_fire_on_their_class_flagged_or_not():
    """Never-balloon classes leave the list whether or not a flag is set:
    nondim_kind flags every gdt/theoretical/note row, so an unflagged-only
    rule would never fire on four of these (spec §3.2)."""
    for flagged in (False, True):
        kw = dict(needs_review=flagged)
        assert _drops("reference_dim", _c(kind="dimension", raw_text="(12,5)", **kw))
        assert _drops("count_multiplier", _c(kind="dimension", raw_text="4x", **kw))
        assert _drops("gdt_no_zone", _c(kind="gdt", raw_text="A", upper_tol="", **kw))
        assert _drops("single_letter", _c(kind="theoretical", raw_text="B", **kw))
        assert _drops("single_letter", _c(kind="material", raw_text="B", **kw))
        assert _drops("note_number_list", _c(kind="note", raw_text="201, 202", **kw))
        assert _drops("dimension_no_value", _c(kind="dimension", raw_text="A-A",
                                               nominal="", **kw))


def test_policy_class_drops_spare_the_dimension_beside_them():
    assert not _drops("reference_dim", _c(kind="dimension", raw_text="R5 (2x)"))
    assert not _drops("reference_dim", _c(kind="note", raw_text="(12)"))
    # Two groups are not one reference value, whatever char_type the parser
    # gave the row.
    assert not _drops("reference_dim", _c(kind="dimension", char_type="Reference",
                                          raw_text="(1) (2)"))
    assert not _drops("count_multiplier", _c(kind="dimension", raw_text="4x R2,5"))
    assert not _drops("gdt_no_zone", _c(kind="gdt", raw_text="⏥ 0,05",
                                        upper_tol="0,05"))
    assert not _drops("single_letter", _c(kind="dimension", raw_text="B"))
    assert not _drops("single_letter", _c(kind="note", raw_text="M6"))
    assert not _drops("note_number_list", _c(kind="dimension", raw_text="5 6"))
    assert not _drops("dimension_no_value", _c(kind="dimension", raw_text="20",
                                               nominal="20"))


def test_material_core_flags_only_material_coating_and_weight():
    assert pr.FLAG_RULES["material_core"](_c(kind="material", raw_text="S235JR"))
    assert pr.FLAG_RULES["material_core"](_c(kind="material", raw_text="0,45 kg"))
    assert not pr.FLAG_RULES["material_core"](_c(kind="material", raw_text="B"))
    assert not pr.FLAG_RULES["material_core"](_c(kind="note", raw_text="verzinkt"))


def test_a_flagged_material_row_is_out_of_material_kinds_reach():
    """The material split needs no change to material_kind: it drops only
    UNFLAGGED rows, so flagging the core rows first keeps them for review."""
    row = _c(kind="material", raw_text="S235JR", confidence=1.0)
    row.needs_review = bool(pr.apply_flag_rules(row, ("material_core",)))
    assert row.needs_review
    assert pr.apply_drop_rules([row], ("material_kind",)) == [row]


def test_every_policy_class_drop_has_a_reviewer_reason_and_nothing_else_does():
    """Tray drops (B1 classes and B3) say why; stage 1-2 drops do not need
    to, since their rows vanish or carry the generic low-confidence reason."""
    tray = set(pr.POLICY_CLASS_DROPS) | set(pr.B3_DROPS) | set(pr.TINY_TEXT_DROPS)
    assert set(pr.DROP_REASONS) == tray
    assert tray <= set(pr.DROP_RULES)
    assert all(r and "rule:" not in r for r in pr.DROP_REASONS.values())


def test_drop_reasons_name_only_the_rules_that_fired():
    row = _c(kind="dimension", raw_text="(12,5)", nominal="12,5")
    assert pr.drop_reasons(row, [row], ("reference_dim", "count_multiplier",
                                        "conf_below_099")) == \
        [pr.DROP_REASONS["reference_dim"]]


def test_exactly_the_kept_candidates_are_active():
    """The ballooning-policy result kept stage 3 and material_core; the rest
    of the candidates were priced and rejected."""
    active = set(pr.active_drop_rules()) | set(pr.ACTIVE_FLAG_RULES)
    kept = {"count_multiplier", "theoretical_no_nominal", "note_number_list",
            "material_core"}
    assert kept <= active
    for name in ("gdt_no_zone", "single_letter", "dimension_no_value",
                 "reference_dim"):
        assert name not in active


# ---- B3a: overlap_duplicate (docs/plans/2026-12-06-b3-overlap-duplicate-registration.md)

def _dup(box, conf=0.9, nominal="20", kind="dimension", **kw):
    return _c(box=box, confidence=conf, nominal=nominal, raw_text=nominal,
              kind=kind, **kw)


def test_overlap_duplicate_drops_the_weaker_of_one_callout_seen_twice():
    """Round-2 finding U: overlapping detect tiles return the same callout
    with slightly different boxes; contained_duplicate needs full containment."""
    a = _dup((0, 0, 100, 40), conf=0.95)
    b = _dup((20, 5, 120, 45), conf=0.90)       # shares 80x35 of a 100x40 box
    assert pr.apply_drop_rules([a, b], ("overlap_duplicate",)) == [a]


def test_overlap_duplicate_keeps_two_real_neighbours_with_the_same_value():
    """The difference from the rejected repeated_value_nearby: side-by-side
    callouts reading the same value (a symmetric part) do not overlap."""
    a = _dup((0, 0, 100, 40))
    b = _dup((110, 0, 210, 40), conf=0.5)
    assert pr.apply_drop_rules([a, b], ("overlap_duplicate",)) == [a, b]


def test_overlap_duplicate_needs_half_the_smaller_box():
    a = _dup((0, 0, 100, 40), conf=0.95)
    b = _dup((60, 0, 160, 40), conf=0.90)       # 40% of the smaller box
    assert pr.apply_drop_rules([a, b], ("overlap_duplicate",)) == [a, b]


def test_overlap_duplicate_needs_the_same_kind_and_value():
    a = _dup((0, 0, 100, 40), conf=0.95)
    assert pr.apply_drop_rules([a, _dup((10, 0, 110, 40), nominal="25")],
                               ("overlap_duplicate",))[1:] != []
    assert len(pr.apply_drop_rules([a, _dup((10, 0, 110, 40), kind="note")],
                                   ("overlap_duplicate",))) == 2
    # An empty value is never "the same value".
    e1, e2 = _dup((0, 0, 100, 40), nominal=""), _dup((10, 0, 110, 40), nominal="")
    assert len(pr.apply_drop_rules([e1, e2], ("overlap_duplicate",))) == 2


def test_overlap_duplicate_compares_gdt_rows_on_the_full_read():
    """GD&T rows all carry nominal '0'; two frames overlapping a little must
    not collide unless their whole read agrees."""
    a = _dup((0, 0, 100, 40), nominal="0", kind="gdt", upper_tol="0.1")
    b = _dup((10, 0, 110, 40), nominal="0", kind="gdt", upper_tol="0.05", conf=0.5)
    assert len(pr.apply_drop_rules([a, b], ("overlap_duplicate",))) == 2
    c = _dup((10, 0, 110, 40), nominal="0", kind="gdt", upper_tol="0.1", conf=0.5)
    assert pr.apply_drop_rules([a, c], ("overlap_duplicate",)) == [a]


def test_overlap_duplicate_ties_break_on_size_then_position_never_pos():
    big = _dup((0, 0, 100, 40), pos=9)
    small = _dup((5, 2, 100, 40), pos=1)
    assert pr.apply_drop_rules([big, small], ("overlap_duplicate",)) == [big]
    upper = _dup((0, 0, 100, 40), pos=9)
    lower = _dup((0, 4, 100, 44), pos=1)
    assert pr.apply_drop_rules([upper, lower], ("overlap_duplicate",)) == [upper]
    # A complete tie keeps both, the drop rules' convention.
    twin1, twin2 = _dup((0, 0, 100, 40)), _dup((0, 0, 100, 40))
    assert len(pr.apply_drop_rules([twin1, twin2], ("overlap_duplicate",))) == 2


def test_overlap_duplicate_chain_keeps_the_local_maximum():
    """a overlaps b, b overlaps c, a and c do not. b is weakest: it goes;
    a and c each top their own neighbourhood and both stay."""
    a = _dup((0, 0, 100, 40), conf=0.95)
    b = _dup((50, 0, 150, 40), conf=0.80)
    c = _dup((100, 0, 200, 40), conf=0.90)
    assert pr.apply_drop_rules([a, b, c], ("overlap_duplicate",)) == [a, c]


def test_overlap_duplicate_is_a_b3_drop_with_a_reviewer_reason():
    assert "overlap_duplicate" in pr.B3_DROPS
    assert "overlap_duplicate" in pr.DROP_REASONS


# ---- tiny_text (docs/plans/2026-12-13-tiny-text-registration.md) -----------

def _row(w, h, kind="dimension", x=0, y=0, **kw):
    """A row whose box is w x h render px, at (x, y)."""
    return _c(box=(x, y, x + w, y + h), kind=kind, raw_text="20", **kw)


def _normals(n=5, w=100, h=40):
    # Spread out so no other rule's geometry ever ties them together.
    return [_row(w, h, x=300 * i) for i in range(n)]


def test_tiny_text_fires_on_a_tiny_box_among_normal_callouts():
    """The operator's "half px font in a symbol": a value far smaller than
    the drawing's own callout text. The normal callouts set the scale."""
    normals = _normals()
    tiny = _row(20, 10, kind="surface", x=2000)
    chars = [*normals, tiny]
    rule = pr.DROP_RULES["tiny_text_045"]
    assert rule(tiny, chars)                     # 10 < 0.45 * 40 = 18
    assert not any(rule(c, chars) for c in normals)


def test_tiny_text_threshold_is_strict_and_the_variants_nest():
    """k sets the cut: a box exactly at k x median stays (the registration
    says "below"), and a larger k fires on a superset of a smaller one."""
    normals = _normals()
    at_055 = _row(60, 22, x=2000)               # 0.55 * 40 = 22
    chars = [*normals, at_055]
    assert not pr.DROP_RULES["tiny_text_055"](at_055, chars)
    assert pr.DROP_RULES["tiny_text_065"](at_055, chars)
    assert not pr.DROP_RULES["tiny_text_045"](at_055, chars)


def test_tiny_text_needs_five_single_line_dimension_rows():
    """Four rows give no stable median, so the rule stays silent rather than
    measuring a drawing against a scale it does not have. The tiny row is a
    single-line dimension too, so it is the fourth; a fifth row arms it."""
    normals = _normals(n=3)
    tiny = _row(20, 10, x=2000)
    assert not pr.DROP_RULES["tiny_text_065"](tiny, [*normals, tiny])
    fifth = _row(100, 40, x=2500)
    assert pr.DROP_RULES["tiny_text_065"](tiny, [*normals, fifth, tiny])


def test_tiny_text_reference_is_single_line_dimension_rows_only():
    """Stacked tolerances (h > 1.6 w) and non-dimension rows are not the
    drawing's text height: counting them would raise the median and send
    ordinary callouts to the tray. Without them only four rows remain
    (three normal callouts and the tiny one)."""
    stacked = [_row(50, 100, x=300 * i, y=500) for i in range(6)]   # 100 > 80
    notes = [_row(100, 200, kind="note", x=300 * i, y=900) for i in range(6)]
    normals = _normals(n=3)
    tiny = _row(20, 10, x=2000)
    assert pr.tiny_text_median([*stacked, *notes, *normals, tiny]) is None
    assert not pr.DROP_RULES["tiny_text_065"](
        tiny, [*stacked, *notes, *normals, tiny])
    # A fifth single-line dimension row makes the median 40, not 100.
    plain = _row(100, 40, x=2500)
    rows = [*stacked, *notes, *normals, plain, tiny]
    assert pr.tiny_text_median(rows) == 40
    assert pr.DROP_RULES["tiny_text_065"](tiny, rows)
    assert not any(pr.DROP_RULES["tiny_text_065"](c, rows)
                   for c in [*normals, plain])


def test_tiny_text_never_fires_on_gdt_or_material_core():
    """Exempt as in B3b: a GD&T frame's cells are small by construction, and
    material / coating / weight rows are the class the client balloons
    "99% of the time"."""
    normals = _normals()
    gdt = _row(20, 10, kind="gdt", x=2000)
    core = _c(box=(2000, 300, 2020, 310), kind="material", raw_text="S235JR")
    other_material = _c(box=(2000, 600, 2020, 610), kind="material",
                        raw_text="tiny")
    chars = [*normals, gdt, core, other_material]
    rule = pr.DROP_RULES["tiny_text_065"]
    assert pr.FLAG_RULES["material_core"](core)
    assert not rule(gdt, chars)
    assert not rule(core, chars)
    # Only the CORE material rows are exempt, not the kind as a whole.
    assert rule(other_material, chars)


def test_tiny_text_measures_vertical_boxes_across_their_lines():
    """Rotated text: the box's height runs along the text, so the text's own
    height is the box's WIDTH (extract._is_vertical's convention). A tall
    narrow box is tiny text, a tall wide one normal-sized."""
    normals = _normals()
    tiny_vertical = _row(10, 60, x=2000)        # across: 10 < 18
    normal_vertical = _row(40, 120, x=2500)     # across: 40
    chars = [*normals, tiny_vertical, normal_vertical]
    rule = pr.DROP_RULES["tiny_text_045"]
    assert rule(tiny_vertical, chars)
    assert not rule(normal_vertical, chars)


def test_tiny_text_vertical_test_is_extracts():
    """One definition of "vertical" for the read and for this rule, or a box
    read as rotated text would be measured as horizontal here."""
    from app.pipeline.extract import _is_vertical
    for box in [(0, 0, 100, 40), (0, 0, 40, 52), (0, 0, 40, 53),
                (0, 0, 10, 60), (0, 0, 50, 50)]:
        assert pr._is_vertical(box) == _is_vertical(box), box


def test_tiny_text_reference_rows_can_be_given_explicitly():
    """The registration takes the median over the rows BEFORE any stage
    drops them. A later stage sees only the survivors; given the earlier
    rows as the reference, an earlier stage's drops cannot move the median."""
    normals = _normals()
    tiny = _row(20, 10, x=2000)
    survivors = [normals[0], tiny]              # stages 1-4 left only these
    rule = pr.DROP_RULES["tiny_text_065"]
    assert not rule(tiny, survivors)            # 2 rows: no median at all
    assert rule(tiny, survivors, reference=[*normals, tiny])


def test_tiny_text_is_a_registered_candidate_not_an_active_stage():
    """Priced by class_check before anything ships (registration §2)."""
    assert pr.TINY_TEXT_DROPS == ("tiny_text_045", "tiny_text_055",
                                  "tiny_text_065")
    for name in pr.TINY_TEXT_DROPS:
        assert name in pr.DROP_RULES and name in pr.DROP_REASONS
        assert name not in pr.active_drop_rules()
