"""Score one prediction dump against one GoldDoc: match, compare fields, tag
the error taxonomy, and price the result in expected review effort (§4 of the
handoff). Pure CPU; imports nothing from the model stack."""
import math
import re
from typing import Dict, List

from app.eval.dump import to_points
from app.eval.matching import Cand, match_candidates
from app.eval.models import (DocScore, GoldDoc, MatchParams, MatchedPair,
                             PredictionDump, ReviewCostWeights)
from app.eval.normalize import (CHAR_TYPE_SYNONYMS, canon_value,
                                char_type_equal, reachable_char_types,
                                values_equal)

# Same numeric token shape as app/pipeline/parser.py's _NUM (kept local so the
# eval package never imports pipeline internals that may move under tuning).
_NUM_RE = re.compile(r"[+\-±]?\d+(?:[.,]\d+)?")

_FIELDS = ("nominal", "upper_tol", "lower_tol")

# Read-confidence buckets. 0.6 and 0.8 are both boundaries on purpose: 0.6 was
# app.pipeline.review.LOW_CONF and 0.8 is what it was raised to, so the joint
# histogram of bucket x taxonomy answers "how many rows would a threshold move
# flag, and how many of those are actually wrong?" without a GPU re-run. It is
# what priced that move: the 0.6-0.8 band was 18 rows, 100% wrong, 0 correct.
# Keep an edge on the live threshold, or the next such move cannot be priced.
# Duplicated rather than imported: eval must not import the pipeline module
# whose constant is under review, and a drifting copy would change only this
# diagnostic's bucket labels, not any scored result.
_CONF_EDGES = (0.2, 0.4, 0.6, 0.8)


# The char_type values app/pipeline/parser.py can emit: its module constants plus
# the _GDT_SYMBOLS names. A deliberate local copy, for the same reason _NUM_RE and
# _CONF_EDGES are copies -- eval must not import pipeline internals that move
# under tuning, and tests/eval/test_score.py fails if the two ever diverge.
# It doubles as a safety whitelist: anything outside it is reported as "unmapped"
# rather than echoed, so no digest can carry a string off the inspection sheet.
_PARSER_CHAR_TYPES = frozenset({
    "Diameter", "Radius", "Flatness", "Distance", "Material", "Note",
    "Theoretical", "Reference", "Position", "Circularity", "Concentricity",
    "Cylindricity", "Parallelism", "Perpendicularity", "Angularity",
    "Surface profile", "Angle"})


def _ctype_label(v) -> str:
    """A char_type as a closed-vocabulary name, or 'unmapped(<projection>)'.

    Never the raw string. Gold char_type comes off the client's inspection
    sheet, and an unmapped label in this corpus is a German requirement
    sentence (normalize.char_type_kind documents the long tail of them), so
    echoing one would put client text into a digest built to be committed. The
    COUNT is the finding; the string is the leak.

    The projection exists because CHAR_TYPE_SYNONYMS is matched on the WHOLE
    label while char_type_kind matches on word CONTAINMENT — so a compound gold
    label ("Diameter MIN", "Ebenheit 0,05 zu C") is scored as a dimension yet
    can never equal the parser's bare constant. 68 of dev's 115 char_type
    disagreements are exactly that. Whether relaxing the map to containment is
    a fix or an over-credit depends on what those labels hold, so the label
    reports which single synonym its WORDS resolve to:

      unmapped(Flatness)   one value — containment would resolve this row
      unmapped(none)       no recognised word — containment would not
      unmapped(ambiguous)  two or more — containment has no principled answer

    Still a closed vocabulary, so still values-blind."""
    text = " ".join(str(v or "").split())
    if not text:
        return "empty"
    canon = CHAR_TYPE_SYNONYMS.get(text.casefold(), text)
    if canon in _PARSER_CHAR_TYPES:
        return canon
    words = {w.strip(".,;:()[]").casefold() for w in text.split()}
    reachable = reachable_char_types(words)
    if not reachable:
        return "unmapped(none)"
    if len(reachable) > 1:
        return "unmapped(ambiguous)"
    return f"unmapped({reachable.pop()})"


def _conf_bucket(conf: float) -> str:
    """Label for the confidence band `conf` falls in, lower edge inclusive."""
    lo = 0.0
    for edge in _CONF_EDGES:
        if conf < edge:
            return f"<{edge:.1f}" if lo == 0.0 else f"{lo:.1f}-{edge:.1f}"
        lo = edge
    return f">={_CONF_EDGES[-1]:.1f}"


def _center_pt(char, dump):
    box = to_points(char.target_region, dump.scale, dump.page_rect)
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


def _compare_fields(pred, gold) -> List[str]:
    errors = []
    if gold.char_type and not char_type_equal(pred.char_type, gold.char_type):
        errors.append(f"char_type: {pred.char_type!r}!={gold.char_type!r}")
    for f in _FIELDS:
        pv, gv = getattr(pred, f), getattr(gold, f)
        if not values_equal(pv, gv):
            errors.append(f"{f}: {pv!r}!={gv!r}")
    return errors


def _failure_modes(pred, gold) -> List[str]:
    """Values-blind tags saying HOW each wrong field is wrong.

    `missing:<field>`  the pipeline produced nothing and gold has a value;
    `wrong:<field>`    both are non-empty and disagree;
    `spurious:<field>` the pipeline invented a value gold does not have.

    This is the routing decision for a read-prompt arm. A dropped tolerance is
    an instruction problem — the prompt never says "transcribe every number
    printed, including a zero" — while a disagreeing one is a perception
    problem, and they need different prompt text. field_errors already records
    which field, but the digest cannot read its values, so the distinction had
    nowhere to live.

    Only emptiness is inspected, never the value itself, which is what makes
    these safe for the values-blind digest. The predicates are exactly
    _compare_fields', so the two can never disagree on WHICH fields are wrong."""
    modes = []
    if gold.char_type and not char_type_equal(pred.char_type, gold.char_type):
        empty = not str(pred.char_type or "").strip()
        modes.append(f"{'missing' if empty else 'wrong'}:char_type")
    for f in _FIELDS:
        pv, gv = getattr(pred, f), getattr(gold, f)
        if values_equal(pv, gv):
            continue
        if not canon_value(pv):
            modes.append(f"missing:{f}")
        elif not canon_value(gv):
            modes.append(f"spurious:{f}")
        else:
            modes.append(f"wrong:{f}")
    return modes


def _cause(pred, gold) -> str:
    """misparse: the raw transcription contains the gold nominal (reader saw the
    right glyphs; parsing/structuring lost them). misread otherwise. A heuristic
    — good enough to steer Rung 1 (parser) vs Rung 2/3 (perception) effort."""
    gold_nom = canon_value(gold.nominal)
    raw_nums = {canon_value(t) for t in _NUM_RE.findall(pred.raw_text or "")}
    return "misparse" if gold_nom and gold_nom in raw_nums else "misread"


def _reconcile_pos(pos, gold_rect, dump_rect, mode: str):
    """Map a gold balloon position from the gold page's space into the dump's.

    Gold geometry comes from the stamped drawing, predictions from the clean
    original, and nothing has ever reconciled the two. "scale" treats the stamped
    sheet as a scaled-to-fit export of the same drawing; "center" treats it as the
    same drawing with different margins. Which one recovers recall is the evidence
    for which relationship actually holds."""
    if mode == "none" or pos is None:
        return pos
    gw, gh = gold_rect[2] - gold_rect[0], gold_rect[3] - gold_rect[1]
    dw, dh = dump_rect[2] - dump_rect[0], dump_rect[3] - dump_rect[1]
    if gw <= 0 or gh <= 0:
        return pos
    if mode == "scale":
        return (dump_rect[0] + (pos[0] - gold_rect[0]) * dw / gw,
                dump_rect[1] + (pos[1] - gold_rect[1]) * dh / gh)
    if mode == "center":
        return (pos[0] + (dump_rect[0] - gold_rect[0]) + (dw - gw) / 2.0,
                pos[1] + (dump_rect[1] - gold_rect[1]) + (dh - gh) / 2.0)
    raise ValueError(f"unknown reconcile_frames mode {mode!r} "
                     f"(expected none|scale|center)")


def _frac_inside(a, b) -> float:
    """Share of box a's area that lies inside box b."""
    area = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return (w * h / area) if area > 0 and w > 0 and h > 0 else 0.0


def _false_category(p, matched_preds, dump, gold_pts, matched_gold, diag,
                    params) -> str:
    """Why one false-detection prediction `p` is false. Read-only over
    geometry score_doc has already computed; it moves no pairing. See
    DocScore.false_diagnosis for the category order and meanings."""
    if not (p.raw_text or "").strip():
        return "empty_read"
    box = p.target_region
    for m in matched_preds:
        if (_frac_inside(box, m.target_region) >= 0.5
                or _frac_inside(m.target_region, box) >= 0.5):
            return "inside_matched"
    pc = _center_pt(p, dump)
    if p.nominal:
        for m in matched_preds:
            if (values_equal(p.nominal, m.nominal)
                    and math.dist(pc, _center_pt(m, dump)) / diag
                    <= params.max_geo_frac):
                return "same_value_as_matched"
    near = [b for b, pos in gold_pts.items()
            if math.dist(pc, pos) / diag <= params.max_geo_frac]
    if near:
        return ("near_matched_gold" if any(b in matched_gold for b in near)
                else "near_missed_gold")
    return "far_numeric" if canon_value(p.nominal) else "far_other"


def score_doc(dump: PredictionDump, gold: GoldDoc,
              weights: ReviewCostWeights, params: MatchParams) -> DocScore:
    # Regionless rows can't be matched or counted as false detections; today
    # every VLM and manual row carries target_region, so nothing is dropped.
    # Score only the kinds in scope. A verbal requirement was never ballooned,
    # so it cannot be "missed" by a ballooning pipeline; counting it would swamp
    # the metric. The excluded count is recorded, never hidden.
    scored_gold = [g for g in gold.characteristics
                   if getattr(g, "kind", "dimension") in params.score_kinds]
    excluded_by_kind = len(gold.characteristics) - len(scored_gold)

    preds = [c for c in dump.result.characteristics if c.target_region is not None]
    # Cand list below is built from `preds`, NOT this dict — so duplicate pos
    # values reach match_candidates and fail loudly there. Keep it that way.
    pred_by_pos = {c.pos: c for c in preds}
    gold_by_num = {g.balloon: g for g in scored_gold}

    def gold_pos(g):
        return _reconcile_pos(g.position_pt, gold.page_rect, dump.page_rect,
                              params.reconcile_frames)

    # When gold has been mapped into the dump's page space, the gate has to be
    # normalised by THAT page's diagonal too -- everything is in the dump's frame
    # now. Unreconciled scoring keeps the gold diagonal it has always used.
    rect_for_diag = (gold.page_rect if params.reconcile_frames == "none"
                     else dump.page_rect)
    diag = math.dist(rect_for_diag[:2], rect_for_diag[2:])
    pairs_raw = match_candidates(
        [Cand(key=c.pos, center_pt=_center_pt(c, dump), nominal=c.nominal)
         for c in preds],
        [Cand(key=g.balloon, center_pt=gold_pos(g), nominal=g.nominal)
         for g in scored_gold],
        diag, params)

    pairs, counts = [], {}
    # Gold (upper, lower) pairs on rows where the pipeline produced NO tolerance.
    # A set, because it is the CARDINALITY that distinguishes a general-tolerance
    # table from tolerances printed per callout — see DocScore.dropped_tol_rows.
    dropped_tol_rows = 0
    dropped_tol_values = set()

    def bump(k):
        counts[k] = counts.get(k, 0) + 1

    for pk, gk, dist in pairs_raw:
        p, g = pred_by_pos[pk], gold_by_num[gk]
        errors = _compare_fields(p, g)
        notes = [f"conf:{_conf_bucket(p.confidence)}"]
        if dist > params.misplaced_frac:
            notes.append("misplaced")
        if errors:
            taxonomy = "flagged_error" if p.needs_review else "escaped_error"
            notes.append(f"cause:{_cause(p, g)}")
            modes = _failure_modes(p, g)
            notes.extend(modes)
            # WHICH two types were confused, not merely that char_type is wrong.
            # Those route to different work: Diameter read as Distance is a
            # dropped leading symbol the read stage can fix, an invented one is
            # the reverse, and a Position/Flatness swap is the GD&T symbol table.
            # Keyed off `modes` rather than re-comparing, so this can never
            # disagree with _compare_fields about which fields are wrong.
            if any(m.endswith(":char_type") for m in modes):
                notes.append(f"ctype:{_ctype_label(g.char_type)}"
                             f"->{_ctype_label(p.char_type)}")
            if {"missing:upper_tol", "missing:lower_tol"} & set(modes):
                dropped_tol_rows += 1
                dropped_tol_values.add((canon_value(g.upper_tol),
                                        canon_value(g.lower_tol)))
        else:
            taxonomy = "flagged_correct" if p.needs_review else "correct"
        bump(taxonomy)
        box = p.target_region
        pairs.append(MatchedPair(
            gold_balloon=gk, pred_pos=pk, distance_frac=round(dist, 5),
            fields_correct=not errors, field_errors=errors,
            flagged=p.needs_review, taxonomy=taxonomy, notes=notes,
            pred_box_h_px=(round(abs(box[3] - box[1]), 3)
                           if box is not None else None),
            pred_kind=(p.kind or None)))

    matched_g = {gk for _, gk, _ in pairs_raw}
    matched_p = {pk for pk, _, _ in pairs_raw}
    missed = sorted(set(gold_by_num) - matched_g)
    false = sorted(set(pred_by_pos) - matched_p)
    for _ in missed:
        bump("missed")
    for _ in false:
        bump("false_detection")

    flagged_rows = counts.get("flagged_correct", 0) + counts.get("flagged_error", 0)
    escaped = counts.get("escaped_error", 0)
    cost = (weights.miss * len(missed) + weights.escaped * escaped
            + weights.false * len(false) + weights.flag * flagged_rows)

    def _kind(c) -> str:
        return c.kind or "unset"

    pred_kinds: Dict[str, int] = {}
    for c in preds:
        pred_kinds[_kind(c)] = pred_kinds.get(_kind(c), 0) + 1
    false_kinds: Dict[str, int] = {}
    for pk in false:
        k = _kind(pred_by_pos[pk])
        false_kinds[k] = false_kinds.get(k, 0) + 1
    matched_kinds: Dict[str, int] = {}
    for pk in matched_p:
        k = _kind(pred_by_pos[pk])
        matched_kinds[k] = matched_kinds.get(k, 0) + 1

    # Why the misses happened. Read-only over geometry already computed above;
    # it does not influence a single pairing. A gold row with no recovered
    # position can never be matched by any detection change, so it is separated
    # from the two that a detection knob could actually move.
    # Do the two page frames even agree? Reported, not enforced: raising here
    # would refuse to score runs the harness has been scoring all along, and the
    # size of the disagreement is the diagnostic. Expressed as fractions of the
    # diagonal so they carry no page dimensions.
    g, d = gold.page_rect, dump.page_rect
    frame_origin = max(abs(g[0] - d[0]), abs(g[1] - d[1])) / diag if diag else 0.0
    frame_extent = (max(abs((g[2] - g[0]) - (d[2] - d[0])),
                        abs((g[3] - g[1]) - (d[3] - d[1]))) / diag
                    if diag else 0.0)

    pred_centers = [_center_pt(c, dump) for c in preds]
    # Over ALL scored gold, not only the missed rows: an unlocated row that
    # matched by value is still an unlocated row, and it is the difference
    # between the two counts that says whether the value path is carrying them.
    n_gold_unlocated = sum(1 for g in scored_gold if gold_pos(g) is None)
    contended = isolated = unlocated = 0
    for b in missed:
        pos = gold_pos(gold_by_num[b])
        if pos is None:
            unlocated += 1
        elif any(math.dist(pos, pc) / diag <= params.max_geo_frac
                 for pc in pred_centers):
            contended += 1
        else:
            isolated += 1

    # Why each false detection is false. Read-only over geometry already
    # computed above (matched_preds, gold_pts, matched_gold); it moves no
    # pairing and settles no count -- it is a partition of `false` alone.
    matched_preds = [pred_by_pos[pk] for pk in matched_p]
    gold_pts = {g.balloon: gold_pos(g) for g in scored_gold
                if gold_pos(g) is not None}
    false_diag: Dict[str, int] = {}
    false_diag_kind: Dict[str, Dict[str, int]] = {}
    for pk in false:
        p = pred_by_pos[pk]
        cat = _false_category(p, matched_preds, dump, gold_pts, matched_g,
                              diag, params)
        false_diag[cat] = false_diag.get(cat, 0) + 1
        k = _kind(p)
        per_kind = false_diag_kind.setdefault(k, {})
        per_kind[cat] = per_kind.get(cat, 0) + 1

    n_gold, n_pred = len(gold_by_num), len(pred_by_pos)
    return DocScore(
        doc_id=gold.doc_id, gold_hash=gold.gold_hash(),
        n_gold=n_gold, n_pred=n_pred, pairs=pairs,
        missed_balloons=missed, false_positions=false, counts=counts,
        false_unflagged=sum(1 for pk in false
                            if not pred_by_pos[pk].needs_review),
        excluded_by_kind=excluded_by_kind,
        effective_dpi=dump.scale * 72.0,
        pred_kinds=pred_kinds, false_kinds=false_kinds,
        matched_kinds=matched_kinds,
        missed_contended=contended, missed_isolated=isolated,
        missed_unlocated=unlocated, n_gold_unlocated=n_gold_unlocated,
        false_diagnosis=false_diag, false_diagnosis_by_kind=false_diag_kind,
        dropped_tol_rows=dropped_tol_rows,
        dropped_tol_distinct=len(dropped_tol_values),
        frame_origin_frac=round(frame_origin, 6),
        frame_extent_frac=round(frame_extent, 6),
        detect_stats=dump.result.detect_stats,
        review_cost=cost,
        recall=(len(matched_g) / n_gold) if n_gold else 1.0,
        precision=(len(matched_p) / n_pred) if n_pred else 1.0,
        escaped_rate=(escaped / n_gold) if n_gold else 0.0,
    )
