"""score --class-check prices each ballooning-policy candidate as a third
drop stage over a PINNED copy of the shipped policy, and splits the matched
rows it drops by what gold calls them (spec §3.4, §5)."""
import pytest

from app.eval import class_check as cc
from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                             PredictionDump, ReviewCostWeights, RunConfig)
from app.models import Characteristic, ExtractionResult
from tests.eval.test_phantom_profile import RECT, SCALE, _box


def _setup(bracket_gold="Klammermaß", n_counts=0, extra=None, tray=()):
    golds = [
        GoldCharacteristic(balloon=1, position_pt=(300, 300), char_type="Distance",
                           nominal="20", upper_tol="0,1", lower_tol="-0,1"),
        GoldCharacteristic(balloon=2, position_pt=(500, 300), char_type=bracket_gold,
                           nominal="28"),
    ]
    # A "4x" box over a gold "4" with no tolerance: the read is right, no_tolerance
    # flags it, so count_multiplier would drop a FLAGGED fully-correct row.
    for k in range(n_counts):
        golds.append(GoldCharacteristic(balloon=3 + k, position_pt=(700, 700 + 100 * k),
                                        char_type="Distance", nominal="4"))
    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=RECT,
                   characteristics=golds)

    def c(pos, x, y, raw, kind="dimension", **kw):
        return Characteristic(pos=pos, kind=kind, raw_text=raw, confidence=0.995,
                              target_region=_box(x, y), **kw)
    chars = [c(1, 300, 300, "20 ±0,1"),      # correct, kept by every rule
             c(2, 500, 300, "(28)"),         # bracketed, matched to gold row 2
             c(3, 700, 700, "4x"),           # a bare count (a phantom unless n_counts)
             c(4, 800, 200, "S235JR", kind="material")]
    chars += [c(5 + k, 700, 800 + 100 * k, "4x") for k in range(n_counts - 1)]
    # Tray rows as a dump predicted WITH the tray stores them: pos 0.
    suggestions = [Characteristic(pos=0, kind="material", raw_text=raw,
                                  confidence=0.995, suggested=True,
                                  target_region=_box(900, 100 + 50 * k))
                   for k, raw in enumerate(tray)]
    dump = PredictionDump(doc_id="D",
                          config=RunConfig(model_id="s", dpi=300,
                                           extra=extra or {}),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars,
                                                  suggestions=suggestions))
    return {"D": dump}, {"D": gold}


def _report(**kw):
    dumps, golds = _setup(**kw.pop("setup", {}))
    return cc.class_report(dumps, golds, ["D"], ReviewCostWeights(),
                           MatchParams(), **kw)


def _sum(d, *prefixes):
    return sum(v for k, v in d.items() if k.startswith(prefixes))


def test_a_bracketed_row_gold_calls_a_reference_is_policy_excluded():
    d = _report(rules=["reference_dim"])["rules"]["reference_dim"]["dropped"]
    assert d["fired"] == 1
    assert d["policy_excluded_flagged"] + d["policy_excluded_unflagged"] == 1
    assert _sum(d, "collateral") == 0


def test_the_same_row_gold_calls_a_distance_is_collateral():
    d = _report(rules=["reference_dim"], setup={"bracket_gold": "Distance"}
                )["rules"]["reference_dim"]["dropped"]
    assert _sum(d, "policy_excluded") == 0
    assert _sum(d, "collateral") == 1


def test_a_bare_count_with_no_gold_is_a_false_detection():
    d = _report(rules=["count_multiplier"])["rules"]["count_multiplier"]["dropped"]
    assert d["fired"] == 1 and d["false_flagged"] + d["false_unflagged"] == 1


def test_a_flagged_correct_row_the_rule_drops_is_collateral_and_fails_the_bound():
    r = _report(rules=["count_multiplier"], setup={"n_counts": 1})
    d = r["rules"]["count_multiplier"]["dropped"]
    assert d["fired"] == 1 and d["collateral_fully_correct_flagged"] == 1
    # Two collateral rows plus a phantom "4x" far from all gold: the rule now
    # also removes a false detection, so the collateral bound ALONE decides --
    # without the phantom, the false-detection clause failed it first.
    dumps, golds = _setup(n_counts=2)
    phantom = dumps["D"].result.characteristics[2].model_copy(
        update={"pos": 99, "target_region": _box(100, 900)})
    dumps["D"].result.characteristics.append(phantom)

    def priced():
        return cc.class_report(dumps, golds, ["D"], ReviewCostWeights(),
                               MatchParams(), rules=["count_multiplier"]
                               )["rules"]["count_multiplier"]
    d2 = priced()
    assert d2["dropped"]["collateral_fully_correct_flagged"] == 2
    assert _sum(d2["dropped"], "false_") == 1
    assert d2["passes"] is False
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cc, "COLLATERAL_BOUND", 100)
        assert priced()["passes"] is True


def test_the_buckets_partition_what_fired():
    for n in (0, 1, 2):
        r = _report(setup={"n_counts": n})
        entries = [(k, e) for k, e in r["rules"].items()
                   if k not in cc.CANDIDATE_FLAGS] + [("joint", r["joint"])]
        for name, entry in entries:
            d = entry["dropped"]
            assert d["fired"] == sum(v for k, v in d.items() if k != "fired"), name


def test_a_full_run_prices_every_arm_and_a_joint_one():
    r = _report()
    assert set(r["rules"]) == set(cc.POLICY_CLASS_DROPS) | set(cc.CANDIDATE_FLAGS)
    assert {"control", "joint"} <= set(r)
    assert all("after" in e and isinstance(e["passes"], bool)
               for e in r["rules"].values())
    assert r["input_drop_rules"] == [[]]


def test_the_diagnostic_shows_firings_and_shapes_but_no_price():
    r = _report(diagnostic_only=True)
    assert "control" not in r and "joint" not in r
    assert all("after" not in e and "passes" not in e for e in r["rules"].values())
    assert r["shapes"]["bracketed"]["all"] == 1
    assert r["shapes"]["count_multiplier"]["all"] == 1


def test_the_loose_shapes_count_what_the_strict_ones_cannot():
    # "(28)" and "4x" each satisfy a loose shape too; a 0 on a strict count
    # next to a positive loose one would mean the read keeps the mark but not
    # as the whole read.
    s = _report(diagnostic_only=True)["shapes"]
    assert s["has_paren"]["all"] == 1 and s["ends_x"]["all"] == 1
    assert cc.SHAPES["has_paren"]("R5 (2x)") and not cc.SHAPES["bracketed"]("R5 (2x)")
    assert cc.SHAPES["ends_x"]("3 ×") and not cc.SHAPES["ends_x"]("x4 R2")


def test_material_core_reports_what_it_returns_from_the_tray():
    # A dump with a tray, as the pipeline now writes it: tray rows carry pos 0.
    e = _report(rules=["material_core"],
                setup={"tray": ("S235JR", "verzinkt")})["rules"]["material_core"]
    # Two S235JR rows (the fixture's own, which stage 2 sends to the tray, and
    # the stored tray one) and the coating row, all flagged and kept.
    assert e["returned_material"] == 2
    assert e["returned_coating_or_weight"] == 1
    assert e["newly_flagged"] == 3
    assert e["material_kind_remaining"] == 0
    assert e["not_measured"] is False


def test_material_core_counts_the_material_row_flagged_in_place():
    # No tray: the stored material row is unflagged, so the control drops it to
    # the tray (stage 2's material_kind) and the flag keeps it. Rows are keyed
    # by id, which the fixture leaves empty.
    e = _report(rules=["material_core"])["rules"]["material_core"]
    assert e["returned_material"] == 1 and e["newly_flagged"] == 1


def test_a_dump_from_before_the_tray_cannot_measure_material_core():
    e = _report(rules=["material_core"],
                setup={"extra": {"drop_rules": ["material_kind"]}}
                )["rules"]["material_core"]
    assert e["not_measured"] is True and e["passes"] is False
    assert "tray" in e["not_measured_reason"]


def test_the_digest_records_the_input_drop_rules():
    r = _report(rules=["material_core"],
                setup={"extra": {"drop_rules": ["material_kind", "tight_cluster"]},
                       "tray": ("S235JR",)})
    assert r["input_drop_rules"] == [["material_kind", "tight_cluster"]]


def test_a_row_the_base_flags_back_without_a_position_is_refused():
    dumps, golds = _setup()
    # A stored tray row the pinned flags now flag: it re-enters the list at
    # pos 0, where scoring could not tell it from any other tray row.
    dumps["D"].result.suggestions = [Characteristic(
        pos=0, kind="dimension", raw_text="20", confidence=0.995, suggested=True,
        target_region=_box(100, 100))]
    with pytest.raises(ValueError, match="position"):
        cc.class_report(dumps, golds, ["D"], ReviewCostWeights(), MatchParams())


def test_an_unknown_rule_is_refused():
    with pytest.raises(ValueError):
        _report(rules=["conf_below_099"])


def test_the_keep_rule():
    c = {"delivered_precision": 0.8, "matched_precision": 0.9, "escaped": 5,
         "counts": {"false_detection": 10}}
    ok = {"delivered_precision": 0.82, "matched_precision": 0.9, "escaped": 5,
          "counts": {"false_detection": 8}}
    clean = {"collateral_fully_correct_flagged": 0,
             "collateral_fully_correct_unflagged": 1}
    assert cc.passes(c, ok, clean)
    assert not cc.passes(c, {**ok, "escaped": 6}, clean)
    assert not cc.passes(c, {**ok, "matched_precision": 0.89}, clean)
    assert not cc.passes(c, {**ok, "matched_precision": None}, clean)
    assert not cc.passes(c, {**ok, "delivered_precision": 0.79}, clean)
    # "Does not fall" includes equal: a `<=` mutant must not survive.
    assert cc.passes(c, {**ok, "delivered_precision": 0.8}, clean)
    assert not cc.passes(c, {**ok, "counts": {"false_detection": 10}}, clean)
    assert not cc.passes(c, ok, {**clean, "collateral_fully_correct_flagged": 1})
    assert not cc.passes(c, {**ok, "delivered_precision": None}, clean)


# ---- B3a (docs/plans/2026-12-06-b3-overlap-duplicate-registration.md) -------

def test_b3_candidates_are_priced_on_todays_pinned_policy():
    """B1's pinned base predates B1's own stage 3; pricing a round-2 rule on it
    would credit the new rule with what stage 3 already removes."""
    r = _report(rules=["overlap_duplicate"])
    assert r["base_stages"][-1] == ["count_multiplier", "theoretical_no_nominal",
                                    "note_number_list"]
    assert "material_core" in r["base_flags"]
    assert cc.B3_BASE_STAGES[:2] == cc.BASE_STAGES


def test_b1_and_b3_candidates_are_never_priced_in_one_run():
    with pytest.raises(ValueError, match="different bases"):
        _report(rules=["overlap_duplicate", "count_multiplier"])


def test_the_b3_keep_rule_reads_missed_after_the_rescore():
    """A dropped twin that was the matched one usually re-pairs through the
    survivor, so B1's collateral count would charge a swap as a loss."""
    c = {"delivered_precision": 0.8, "matched_precision": 0.9, "escaped": 5,
         "counts": {"false_detection": 10, "missed": 20}}
    ok = {**c, "counts": {"false_detection": 8, "missed": 21}}
    assert cc.passes_b3(c, ok)
    assert not cc.passes_b3(c, {**ok, "counts": {"false_detection": 8, "missed": 22}})
    assert not cc.passes_b3(c, {**ok, "counts": {"false_detection": 10, "missed": 20}})
    assert not cc.passes_b3(c, {**ok, "escaped": 6})
    assert not cc.passes_b3(c, {**ok, "delivered_precision": 0.79})
    assert not cc.passes_b3(c, {**ok, "matched_precision": 0.89})
    assert not cc.passes_b3(c, {**ok, "delivered_precision": None})


def test_a_split_where_the_rule_never_fired_is_not_exercised_not_failed():
    """B3a/B3b §4: clause 4 applies "wherever the rule fires". B3b's dev
    (0 firings) read `passes: false` because the clause ran unconditionally,
    which is the code disagreeing with the registration it implements."""
    c = {"delivered_precision": 0.8, "matched_precision": 0.9, "escaped": 5,
         "counts": {"false_detection": 10, "missed": 20}}
    assert cc.passes_b3(c, c, fired=0) == "not_exercised"
    assert cc.passes_b3(c, c, fired=1) is False
    ok = {**c, "counts": {"false_detection": 9, "missed": 20}}
    assert cc.passes_b3(c, ok, fired=1) is True


def test_a_twin_box_is_dropped_and_the_survivor_keeps_the_match():
    dumps, golds = _setup()
    d = dumps["D"]
    twin = d.result.characteristics[0].model_copy(deep=True)
    x0, y0, x1, y1 = twin.target_region
    twin.pos, twin.confidence = 9, 0.990
    # 55 px across a 125 px box: 56% overlap, but centres beyond stage 2's
    # tight_cluster radius (50 px), which would otherwise send BOTH unflagged
    # boxes to the tray before this rule ever saw them.
    twin.target_region = (x0 + 55, y0, x1 + 55, y1)
    d.result.characteristics.append(twin)
    r = cc.class_report(dumps, golds, ["D"], ReviewCostWeights(), MatchParams(),
                        rules=["overlap_duplicate"])
    e = r["rules"]["overlap_duplicate"]
    assert e["dropped"]["fired"] == 1
    c_counts, a_counts = r["control"]["counts"], e["after"]["counts"]
    assert a_counts.get("false_detection", 0) == c_counts.get("false_detection", 0) - 1
    assert a_counts.get("missed", 0) == c_counts.get("missed", 0)
    assert e["passes"] is True


# ---- tiny_text (docs/plans/2026-12-13-tiny-text-registration.md) ------------

def _tiny_setup(low_conf=2):
    """Five single-line dimension callouts and one tiny surface index. The
    first `low_conf` callouts read at 0.90 and ship unflagged, so the pinned
    stage 2 (conf_below_099) moves them to the tray BEFORE the candidate runs:
    the survivors alone are too few for a median, the rows before any stage
    are not."""
    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=RECT,
                   characteristics=[GoldCharacteristic(
                       # On a confident callout, so the control delivers a
                       # value and its precision is measured.
                       balloon=1, position_pt=(300, 100), char_type="Distance",
                       nominal="20", upper_tol="0,1", lower_tol="-0,1")])
    # 100 pt apart: well beyond tight_cluster's 50 px, so stage 2 leaves the
    # confident ones alone.
    chars = [Characteristic(pos=k + 1, kind="dimension", raw_text="20 ±0,1",
                            confidence=0.90 if k < low_conf else 0.995,
                            target_region=_box(100 + 100 * k, 100))
             for k in range(5)]
    chars.append(Characteristic(pos=6, kind="surface", raw_text="3",
                                confidence=0.995,
                                target_region=_box(800, 600, w=2, h=1)))
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars))
    return {"D": dump}, {"D": gold}


def test_tiny_text_is_priced_on_the_pinned_b3_base():
    dumps, golds = _tiny_setup()
    for name in ("tiny_text_045", "tiny_text_055", "tiny_text_065"):
        r = cc.class_report(dumps, golds, ["D"], ReviewCostWeights(),
                            MatchParams(), rules=[name])
        assert r["base_stages"] == [list(s) for s in cc.B3_BASE_STAGES]
        assert "material_core" in r["base_flags"]
        assert list(r["rules"]) == [name]


def test_tiny_text_and_b1_candidates_are_never_priced_in_one_run():
    with pytest.raises(ValueError, match="different bases"):
        _report(rules=["tiny_text_055", "count_multiplier"])


def test_tiny_text_median_is_taken_before_any_stage_drops_rows():
    """Registration §1: the median is over the drawing's rows BEFORE any stage
    drops them. Stage 2 trays two of the five callouts; judged on the three
    survivors alone the rule could never fire (no median), so a firing here
    means the reference was the pre-stage rows."""
    dumps, golds = _tiny_setup()
    r = cc.class_report(dumps, golds, ["D"], ReviewCostWeights(), MatchParams(),
                        rules=["tiny_text_055"])
    e = r["rules"]["tiny_text_055"]
    assert e["dropped"]["fired"] == 1
    # The surface index is flagged (nondim_kind) and matches no gold row.
    assert e["dropped"]["false_flagged"] == 1
    c_counts, a_counts = r["control"]["counts"], e["after"]["counts"]
    assert a_counts["false_detection"] == c_counts["false_detection"] - 1
    assert e["passes"] is True


def test_tiny_text_variants_are_not_priced_jointly():
    """The three variants are one rule at three thresholds (a larger k fires on
    a superset); a "joint" arm of them would only repeat the largest k."""
    dumps, golds = _tiny_setup()
    r = cc.class_report(dumps, golds, ["D"], ReviewCostWeights(), MatchParams(),
                        rules=list(cc.TINY_TEXT_DROPS))
    assert set(r["rules"]) == set(cc.TINY_TEXT_DROPS)
    assert "joint" not in r


def test_a_drawing_with_no_tiny_text_leaves_the_split_not_exercised():
    dumps, golds = _tiny_setup()
    dumps["D"].result.characteristics.pop()          # the tiny index
    r = cc.class_report(dumps, golds, ["D"], ReviewCostWeights(), MatchParams(),
                        rules=["tiny_text_065"])
    assert r["rules"]["tiny_text_065"]["passes"] == "not_exercised"
