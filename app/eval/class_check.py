"""`score --class-check`: price the ballooning-policy candidates
(docs/superpowers/specs/2026-11-28-ballooning-policy-design.md §3.4, §5).

Control = the stored dumps through today's post-read code with the flags and
drop stages PINNED below -- the policy the candidates were registered
against, so a candidate that later ships is never priced against itself.
A drop arm = the control with the candidate applied as a THIRD stage to the
rows the control kept, then RE-SCORED, matching included. The flag arm
(material_core) re-runs the whole post-read policy with the flag added,
because a flag changes what stage 2 drops.

The matched rows an arm drops are split by the gold row they paired with:
POLICY-EXCLUDED when gold labels that row as the rule's own class -- the
client said never to balloon it, and gold, drawn from historical stamped
drawings, balloons it inconsistently -- and COLLATERAL otherwise. The
operator decided (2026-11-28) that the stated policy beats inconsistent
gold: policy-excluded drops are reported, not charged.

Counts only; never a value."""
from typing import Dict, Optional, Sequence

from app.eval.drop_check import _stats
from app.eval.models import GoldDoc, MatchParams, PredictionDump, ReviewCostWeights
from app.eval.normalize import canon_char_type
from app.eval.policy_check import _score_all
from app.eval.reapply import reapply_current_code
from app.pipeline import policy_classes as cls
from app.pipeline.policy_rules import (B3_DROPS, DROP_RULES, FLAG_RULES,
                                       POLICY_CLASS_DROPS, TINY_TEXT_DROPS,
                                       apply_drop_rules)

# Shipped when the candidates were registered (2026-11-28). Pinned, never read
# from ACTIVE_*: see the module docstring.
BASE_FLAGS = ("nondim_kind", "no_tolerance", "limit_filled")
BASE_STAGES = (("contained_duplicate",),
               ("conf_below_099", "material_kind", "tight_cluster"))
CANDIDATE_FLAGS = ("material_core",)
# B3 (round 2, registered 2026-12-06): pinned to the policy shipped THEN, i.e.
# B1's stage 3 and material_core included. Also pinned, not read from ACTIVE_*,
# so a B3 rule that later ships is never priced against itself.
B3_BASE_FLAGS = BASE_FLAGS + ("material_core",)
B3_BASE_STAGES = BASE_STAGES + (("count_multiplier", "theoretical_no_nominal",
                                 "note_number_list"),)
# Candidates priced on the B3 base: B3a, and round 3's tiny_text variants
# (docs/plans/2026-12-13-tiny-text-registration.md §2). The base stays pinned
# as above, so it holds no table stage (B3b shipped after it was pinned).
B3_FAMILY = (*B3_DROPS, *TINY_TEXT_DROPS)
# Rules judged against the rows BEFORE any stage, not the stage's survivors.
REFERENCE_DROPS = frozenset(TINY_TEXT_DROPS)
# Gold's own label for a rule's class, canonicalised (normalize.canon_char_type).
# The other classes have no gold label, so every matched drop is collateral.
POLICY_CLASS_GOLD = {"reference_dim": frozenset({"Reference"})}
# Registered: at most one fully-correct row (flagged or not) dropped outside
# the rule's class, per split.
COLLATERAL_BOUND = 1
SHAPES = {"bracketed": cls.is_bracketed,
          "count_multiplier": cls.is_count_multiplier,
          "single_letter": cls.is_single_letter,
          "number_list": cls.is_number_list,
          "material_core": cls.is_material_core,
          # Loose siblings of the strict shapes: a 0 on a strict count beside a
          # positive loose one means the mark survives the read but not as the
          # whole read, rather than "never survives".
          "has_paren": lambda raw: "(" in raw or ")" in raw,
          "ends_x": lambda raw: raw.rstrip()[-1:] in ("x", "X", "×")}
_FULLY_CORRECT = ("correct", "flagged_correct")
# matched/false x flagged everywhere, so a reader can tell rows the reviewer
# was already checking from rows that shipped silently.
_BUCKETS = ("false_flagged", "false_unflagged",
            "policy_excluded_flagged", "policy_excluded_unflagged",
            "collateral_fully_correct_flagged",
            "collateral_fully_correct_unflagged",
            "collateral_other_flagged", "collateral_other_unflagged",
            "unscored")


def passes(control: Dict, arm: Dict, dropped: Dict) -> bool:
    """The registered keep rule for a drop (spec §5), minus the feedback
    clause, which is judged from feedback_class_check's own output.
    An unmeasured precision is never a pass."""
    for k in ("delivered_precision", "matched_precision"):
        if arm[k] is None or (control[k] is not None and arm[k] < control[k]):
            return False
    if arm["escaped"] > control["escaped"]:
        return False
    if arm["counts"].get("false_detection", 0) >= \
            control["counts"].get("false_detection", 0):
        return False
    return (dropped["collateral_fully_correct_flagged"]
            + dropped["collateral_fully_correct_unflagged"]) <= COLLATERAL_BOUND


def passes_b3(control: Dict, arm: Dict, fired: Optional[int] = None):
    """B3a's keep rule (registration §4). Clause 5 reads `missed` AFTER the
    re-score: a dropped twin that was the matched one usually re-pairs through
    the survivor, which B1's collateral count would charge as a loss.

    With `fired=0` the split is "not_exercised" (the registration's word), not
    a fail: clause 4 applies only where the rule fires, and B3b's dev digest
    once read `passes: false` for a rule that never ran there."""
    if fired == 0:
        return "not_exercised"
    for k in ("delivered_precision", "matched_precision"):
        if arm[k] is None or (control[k] is not None and arm[k] < control[k]):
            return False
    if arm["escaped"] > control["escaped"]:
        return False
    cc_, ac = control["counts"], arm["counts"]
    if ac.get("false_detection", 0) >= cc_.get("false_detection", 0):
        return False
    return ac.get("missed", 0) <= cc_.get("missed", 0) + 1


def _identified(dump):
    """A copy whose rows are keyed by a unique `id`, which reapply restores.
    Stored ids are kept when every one is present and distinct; otherwise rows
    get their index in the original characteristics + suggestions. Rows cannot
    be keyed by `pos`: every tray row carries pos 0."""
    d = dump.model_copy(deep=True)
    rows = [*d.result.characteristics, *d.result.suggestions]
    ids = [c.id for c in rows]
    if not all(ids) or len(set(ids)) != len(ids):
        for k, c in enumerate(rows):
            c.id = f"row{k}"
    return d


def _control(dumps, doc_ids, flags=BASE_FLAGS, renumber=False,
             stages=BASE_STAGES):
    """The pinned policy over the stored dumps. A kept row must carry a unique
    position, or the scorer would pair or miscount it by accident. A stored
    tray row the flags put back in the list has pos 0 (the tray zeroes it);
    only the flag arm legitimately does that, and with `renumber` such rows get
    fresh positions past the largest, which nothing scored them under before."""
    out = {}
    for i in doc_ids:
        d = reapply_current_code(dumps[i], drop_stages=stages,
                                 flag_rules=flags)
        rows = d.result.characteristics
        if renumber:
            nxt = max((c.pos for c in rows), default=0) + 1
            for c in rows:
                if not c.pos:
                    c.pos, nxt = nxt, nxt + 1
        pos = [c.pos for c in rows]
        if not all(pos) or len(set(pos)) != len(pos):
            raise ValueError(
                "class_check: a kept row has no position or shares one; "
                "it cannot be scored (a stored tray row was flagged back "
                "into the list)")
        out[i] = d
    return out


def _pre_stage_rows(dump):
    """The rows reapply_current_code starts from, before any drop stage:
    stored characteristics + suggestions. A dump predicted with stage 1 active
    never stored that stage's duplicates, so they are absent here as they are
    from every re-application."""
    return [*dump.result.characteristics, *dump.result.suggestions]


def _drop_arm(control, rules, reference=None):
    """(arm dumps, {doc: rows dropped}). Rows are identified by object, not
    pos: tray rows all carry pos 0.

    `reference` ({doc: rows}) is passed to the REFERENCE_DROPS rules, which
    the registration judges against the rows before any stage dropped them;
    every other rule sees the stage's own rows, as it always has."""
    arm, dropped = {}, {}
    for i, d in control.items():
        a = d.model_copy(deep=True)
        rows = a.result.characteristics
        if reference is not None and any(r in REFERENCE_DROPS for r in rules):
            ref = reference[i]
            kept = [c for c in rows if not any(
                DROP_RULES[r](c, rows, reference=ref) if r in REFERENCE_DROPS
                else DROP_RULES[r](c, rows) for r in rules)]
        else:
            kept = apply_drop_rules(rows, rules)
        keep = {id(c) for c in kept}
        dropped[i] = [c for c in rows if id(c) not in keep]
        a.result.characteristics = kept
        a.result.suggestions = [*a.result.suggestions, *dropped[i]]
        arm[i] = a
    return arm, dropped


def _classify(rules, dropped, c_scores, golds, doc_ids) -> Dict[str, int]:
    # For the joint arm this is the union over its rules: fine for an
    # aggregate, but a hit on another rule's class counts as policy-excluded.
    own = frozenset().union(*(POLICY_CLASS_GOLD.get(r, frozenset())
                              for r in rules))
    hist = dict.fromkeys(_BUCKETS, 0)
    for doc_id, s in zip(doc_ids, c_scores):
        pairs = {p.pred_pos: p for p in s.pairs}
        false = set(s.false_positions)
        gold_type = {g.balloon: canon_char_type(g.char_type)
                     for g in golds[doc_id].characteristics}
        for c in dropped[doc_id]:
            p = pairs.get(c.pos) if c.pos else None
            if p is not None:
                fl = "flagged" if p.flagged else "unflagged"
                if gold_type.get(p.gold_balloon) in own:
                    hist["policy_excluded_" + fl] += 1
                elif p.taxonomy in _FULLY_CORRECT:
                    hist["collateral_fully_correct_" + fl] += 1
                else:
                    hist["collateral_other_" + fl] += 1
            elif c.pos and c.pos in false:
                hist["false_" + ("flagged" if c.needs_review else "unflagged")] += 1
            else:
                # Regionless or pos-0 rows: scoring never saw them.
                hist["unscored"] += 1
    hist["fired"] = sum(len(v) for v in dropped.values())
    assert hist["fired"] == sum(hist[b] for b in _BUCKETS)
    return hist


def _shapes(control, c_scores, doc_ids) -> Dict[str, Dict[str, int]]:
    """How often each raw-text shape occurs at all -- the diagnostic that says
    whether a rule keyed on it can fire (spec §2: do the reads even keep the
    parentheses?)."""
    out = {n: {"all": 0, "matched": 0, "false": 0, "tray": 0} for n in SHAPES}
    for doc_id, s in zip(doc_ids, c_scores):
        matched = {p.pred_pos for p in s.pairs}
        false = set(s.false_positions)
        d = control[doc_id].result
        rows = [(c, False) for c in d.characteristics] + \
            [(c, True) for c in d.suggestions]
        for c, in_tray in rows:
            for name, f in SHAPES.items():
                if not f(c.raw_text or ""):
                    continue
                o = out[name]
                o["all"] += 1
                if in_tray:
                    o["tray"] += 1
                elif c.pos in matched:
                    o["matched"] += 1
                elif c.pos in false:
                    o["false"] += 1
    return out


def _flag_entry(dumps, control, doc_ids, golds, weights, params, c_stats,
                name, diagnostic_only) -> Dict:
    arm = _control(dumps, doc_ids, flags=BASE_FLAGS + (name,), renumber=True)
    returned_material = returned_other = newly_flagged = remaining = 0
    for i in doc_ids:
        c_unflagged = {c.id for c in control[i].result.characteristics
                       if not c.needs_review}
        c_tray = {c.id for c in control[i].result.suggestions}
        for c in arm[i].result.characteristics:
            if c.id in c_tray:
                if cls.is_coating_or_weight(c.raw_text or ""):
                    returned_other += 1
                else:
                    returned_material += 1
            if c.needs_review and (c.id in c_unflagged or c.id in c_tray):
                newly_flagged += 1
        remaining += sum(1 for c in arm[i].result.suggestions
                         if c.kind == "material")
    # A dump predicted with stage 2 active before the tray existed had its
    # material rows DELETED: nothing can return from an empty tray.
    pre_tray = any("material_kind" in (dumps[i].config.extra.get("drop_rules")
                                       or ())
                   and not dumps[i].result.suggestions for i in doc_ids)
    entry = {"returned_material": returned_material,
             # Gold scores only Material, so these price as false detections:
             # reported, never charged.
             "returned_coating_or_weight": returned_other,
             "newly_flagged": newly_flagged,
             "material_kind_remaining": remaining,
             "not_measured": pre_tray}
    if pre_tray:
        entry["not_measured_reason"] = (
            "an input dump was predicted with material_kind active and holds "
            "no tray, so its material rows were deleted and none can return")
    if not diagnostic_only:
        a_stats = _stats(_score_all(arm, golds, doc_ids, weights, params),
                         len(doc_ids))
        entry["after"] = a_stats
        # A flag cannot ship a new value unchecked: precision and silent
        # errors must hold; the false-detection clause does not apply.
        entry["passes"] = (not pre_tray
                           and a_stats["escaped"] <= c_stats["escaped"]
                           and a_stats["delivered_precision"] is not None
                           and (c_stats["delivered_precision"] is None
                                or a_stats["delivered_precision"]
                                >= c_stats["delivered_precision"]))
    return entry


def class_report(dumps: Dict[str, PredictionDump], golds: Dict[str, GoldDoc],
                 doc_ids: Sequence[str], weights: ReviewCostWeights,
                 params: MatchParams, rules: Optional[Sequence[str]] = None,
                 diagnostic_only: bool = False) -> Dict:
    b1 = (*POLICY_CLASS_DROPS, *CANDIDATE_FLAGS)
    known = (*b1, *B3_FAMILY)
    # The default prices B1's family, as it always has; B3 is asked for by name.
    names = list(rules) if rules is not None else list(b1)
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"unknown class rule(s): {unknown}; known: {list(known)}")
    if not doc_ids:
        raise ValueError("class_report: doc_ids is empty -- nothing to price")
    assert all(n in DROP_RULES for n in (*POLICY_CLASS_DROPS, *B3_FAMILY))
    b3 = [nm in B3_FAMILY for nm in names]
    if any(b3) and not all(b3):
        raise ValueError("B1 and B3 candidates are priced on different bases; "
                         "price them in separate runs")
    flags, stages, keep = ((B3_BASE_FLAGS, B3_BASE_STAGES, True) if all(b3)
                           else (BASE_FLAGS, BASE_STAGES, False))

    n = len(doc_ids)
    dumps = {i: _identified(dumps[i]) for i in doc_ids}
    control = _control(dumps, doc_ids, flags=flags, stages=stages)
    c_scores = _score_all(control, golds, doc_ids, weights, params)
    c_stats = _stats(c_scores, n)
    out: Dict = {"n_docs": n, "base_flags": list(flags),
                 "base_stages": [list(s) for s in stages],
                 "diagnostic_only": diagnostic_only,
                 # Counts and rule names only: which policy produced each input.
                 "input_drop_rules": [list(t) for t in sorted({
                     tuple(dumps[i].config.extra.get("drop_rules") or ())
                     for i in doc_ids})],
                 "shapes": _shapes(control, c_scores, doc_ids), "rules": {}}
    if not diagnostic_only:
        out["control"] = c_stats

    reference = {i: _pre_stage_rows(dumps[i]) for i in doc_ids}

    def drop_entry(rs):
        arm, dropped = _drop_arm(control, rs, reference=reference)
        entry = {"dropped": _classify(rs, dropped, c_scores, golds, doc_ids)}
        if not diagnostic_only:
            a_stats = _stats(_score_all(arm, golds, doc_ids, weights, params), n)
            entry["after"] = a_stats
            entry["passes"] = (passes_b3(c_stats, a_stats,
                                         fired=entry["dropped"]["fired"]) if keep
                               else passes(c_stats, a_stats, entry["dropped"]))
        return entry

    for name in names:
        out["rules"][name] = (
            _flag_entry(dumps, control, doc_ids, golds, weights, params,
                        c_stats, name, diagnostic_only)
            if name in CANDIDATE_FLAGS else drop_entry((name,)))
    # tiny_text's variants are one rule at three thresholds (a larger k fires
    # on a superset), so they never enter a joint arm: it would only repeat
    # the largest k, or blur which k was selected.
    drops = tuple(nm for nm in names if nm in POLICY_CLASS_DROPS or nm in B3_DROPS)
    if not diagnostic_only and len(drops) > 1:
        out["joint"] = {"rules": list(drops), **drop_entry(drops)}
    return out
