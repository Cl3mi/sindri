"""Aggregate DocScores into a RunReport; compare two RunReports with paired
per-document deltas + bootstrap CIs. compare_runs is the comparability
gatekeeper: it RAISES on any mismatch (doc set, per-doc gold hash, weights,
match params) instead of producing a quietly meaningless number."""
import random
from typing import Dict, List, Optional, Tuple

from app.eval.models import (DocScore, MatchParams, ReviewCostWeights,
                             RunConfig, RunReport, SCHEMA_VERSION)
from app.eval.score import _PARSER_CHAR_TYPES
from app.pipeline import conventions as _conv

N_BOOTSTRAP = 10_000

# How many clamped documents `summarize` lists in detail. Deliberately NOT
# summarize()'s `top`, which sizes the worst-docs triage list: a diagnostic list
# must not shorten because someone retuned an unrelated knob. The true count is
# always clamped_vs_unclamped.clamped.n, so truncation is visible by comparing
# len(clamped_docs) against it.
CLAMP_LIST_MAX = 25


def aggregate(run_name: str, config: RunConfig, weights: ReviewCostWeights,
              match_params: MatchParams, doc_scores: List[DocScore],
              splits_hash: str = "", split_used: str = "all",
              max_pages: Optional[int] = None,
              exclude_clamped: bool = False,
              missing_dumps: Optional[int] = None) -> RunReport:
    n_gold = sum(d.n_gold for d in doc_scores)
    n_pred = sum(d.n_pred for d in doc_scores)
    matched_gold = sum(round(d.recall * d.n_gold) for d in doc_scores)
    matched_pred = sum(round(d.precision * d.n_pred) for d in doc_scores)
    taxonomy: Dict[str, int] = {}
    for d in doc_scores:
        for k, v in d.counts.items():
            taxonomy[k] = taxonomy.get(k, 0) + v
    escaped = taxonomy.get("escaped_error", 0)
    return RunReport(
        run_name=run_name, config=config, weights=weights,
        match_params=match_params, splits_hash=splits_hash,
        split_used=split_used, max_pages=max_pages,
        exclude_clamped=exclude_clamped, missing_dumps=missing_dumps,
        doc_scores=sorted(doc_scores, key=lambda d: d.doc_id),
        mean_review_cost=(sum(d.review_cost for d in doc_scores)
                          / len(doc_scores)) if doc_scores else 0.0,
        micro_recall=(matched_gold / n_gold) if n_gold else 1.0,
        micro_precision=(matched_pred / n_pred) if n_pred else 1.0,
        escaped_rate=(escaped / n_gold) if n_gold else 0.0,
        taxonomy=taxonomy,
    )


# Crop-height buckets, tied to the knobs rather than to round numbers:
#   <28    below Qwen's patch factor -- the model refuses a crop this short, and
#          `_prep_crop` / `title_block._prep_cell` upscale to clear it
#   28-40  above that floor but below `_MIN_CROP_H`, so still upscaled
#   40-80  passed through untouched
#   >=80   comfortably resolved
# The boundaries ARE the settings a crop-resolution arm would move, so a shift
# between adjacent buckets reads as "that knob would have reached these rows".
# Re-cut 2026-09-16 after the resolution knobs were refuted. The first three
# boundaries are unchanged so every number already published stays reproducible
# -- the old ">=80" is the sum of the three tall buckets. The tall end is split
# because it is 56% of matched rows at the worst accuracy on the page, and
# whether accuracy keeps FALLING with height decides the shape of the
# height-dependent pad: still falling means the pad should scale with height,
# flattening means one threshold is enough. At 300 dpi these are roughly
# 2, 3 and 5+ lines of callout text.
_CROP_H_BUCKETS = ((None, 28.0, "<28"), (28.0, 40.0, "28-40"),
                   (40.0, 80.0, "40-80"), (80.0, 120.0, "80-120"),
                   (120.0, 200.0, "120-200"), (200.0, None, ">=200"))


def _read_accuracy_by_crop_height(report: RunReport) -> Dict:
    """Field accuracy on matched rows, split by how tall the crop was.

    Nothing related read accuracy to crop SIZE, and without that `_MIN_CROP_H`
    and `_MAX_UPSCALE` cannot be proposed at all: CLAUDE.md section 2 requires a
    bucket that predicts the move, and section 4 requires it to be one the
    treatment can actually move -- the lesson from the crop dose, whose
    registered damage counter was flat before it was ever registered.

    GPU-free, and it can CLOSE the family for nothing: if short crops are not
    over-represented among wrong rows, raising the floor cannot help.

    Pairs predating `pred_box_h_px` count as not_measured rather than bucketing
    at 0, which would put every one of them in `<28` and manufacture the very
    signal this exists to detect."""
    counts = {label: [0, 0] for _, _, label in _CROP_H_BUCKETS}   # [n, correct]
    kinds = {label: {} for _, _, label in _CROP_H_BUCKETS}
    unmeasured = 0
    for d in report.doc_scores:
        for p in d.pairs:
            h = p.pred_box_h_px
            if h is None:
                unmeasured += 1
                continue
            for lo, hi, label in _CROP_H_BUCKETS:
                if (lo is None or h >= lo) and (hi is None or h < hi):
                    counts[label][0] += 1
                    counts[label][1] += int(p.fields_correct)
                    # Composition, not accuracy: per-cell accuracy would be too
                    # sparse to read, while counts settle both open questions.
                    k = p.pred_kind or "unrecorded"
                    kinds[label][k] = kinds[label].get(k, 0) + 1
                    break
    return {
        "buckets": [{"range": label, "n": n,
                     "field_acc": round(ok / n, 4) if n else None,
                     "kinds": dict(sorted(kinds[label].items()))}
                    for _, _, label in _CROP_H_BUCKETS
                    for n, ok in [counts[label]]],
        "not_measured": unmeasured,
    }


def _read_accuracy_by_kind(report: RunReport) -> Dict:
    """How well each detector kind reads, and how much fixing it could recover.

    `matched_by_pred_kind` has always given counts and never accuracy, and the
    crop-height table showed why that matters: the worst band on the page
    (80-120 px, 0.242) is the only one where non-dimension kinds concentrate --
    61% against 91-97% dimension everywhere else. So the bottom of that curve is
    a KIND effect, and nothing measured kinds.

    `escaped_error` per kind is reported alongside accuracy because r3-tallpad
    proved accuracy alone routes work wrongly. `flagged_error` and
    `flagged_correct` both cost 1, so fixing a read on an already-flagged row
    saves NOTHING -- that arm fixed six flagged rows for zero saving and lost.
    Two kinds can be equally wrong and worth completely different amounts, and
    this is the column that tells them apart.

    `wrong_fields` is the signature histogram of each kind's WRONG rows, and it
    exists because of the `theoretical` arm (2026-09-22). That bucket read at
    0.0000 with every row carrying a char_type gold never holds, so a char_type
    fix looked like it would free all of it -- and it freed nothing, because the
    rows were wrong in their values too. A fix pays only when it is the LAST
    fault on the row, and field_acc cannot tell "wrong for one reason" from
    "wrong for two". Its values sum to the kind's wrong rows.

    `char_type_only_confusion` narrows `char_type_confusion` to the rows that
    are wrong in char_type ALONE -- the ones a char_type fix would free. Which
    pair of types they confused is what says where that fix lives: a gold label
    in words the synonym map does not know, or a parser that defaulted. The
    global confusion mixes them with every multi-fault row and cannot answer
    that. It sums to the kind's `fields:char_type` signature."""
    acc = {}
    unmeasured = 0
    for d in report.doc_scores:
        for p in d.pairs:
            if p.pred_kind is None:
                unmeasured += 1
                continue
            # [n, correct, escaped, wrong-field signatures, ctype-only confusion]
            slot = acc.setdefault(p.pred_kind, [0, 0, 0, {}, {}])
            slot[0] += 1
            slot[1] += int(p.fields_correct)
            slot[2] += int(p.taxonomy == "escaped_error")
            if not p.fields_correct:
                key = _field_signature(_wrong_field_names(p))
                slot[3][key] = slot[3].get(key, 0) + 1
            if is_char_type_only(p):
                ckey = _ctype_key(p) or "chartype:not_measured"
                slot[4][ckey] = slot[4].get(ckey, 0) + 1
    return {
        "kinds": [{"kind": k, "n": n, "field_acc": round(ok / n, 4) if n else None,
                   "escaped_error": esc, "wrong_fields": sig,
                   "char_type_only_confusion": conf}
                  for k, (n, ok, esc, sig, conf) in sorted(
                      acc.items(), key=lambda kv: -kv[1][0])],
        "not_measured": unmeasured,
    }


def _unlocated_coverage(report: RunReport) -> Dict:
    """How many scored gold rows had no position, and how many paired anyway.

    `missed_unlocated` has always been reported without its denominator, so the
    question it exists to answer could not be asked: an unlocated gold row has
    no position, `matching.py` pairs it on value similarity ALONE, and
    `unlocated_carried` is how many that rescues. The remainder is either a
    fixable gold-coverage defect or the residue of a mechanism already working,
    and those route to completely different work.

    Reports predating the field carry None, and a missing denominator is
    reported as `*_not_measured` rather than folded in as 0 -- which would make
    `unlocated_carried` negative and claim a coverage the run never had."""
    known = [d for d in report.doc_scores if d.n_gold_unlocated is not None]
    unmeasured = len(report.doc_scores) - len(known)
    out = {"not_measured": unmeasured}
    if unmeasured:
        return out
    unlocated_gold = sum(d.n_gold_unlocated for d in known)
    out["unlocated_gold"] = unlocated_gold
    out["carried_by_value"] = unlocated_gold - sum(d.missed_unlocated
                                                   for d in known)
    return out


_DETECT_KEYS = ("tiles", "ok", "salvaged", "failed", "empty", "unknown",
                "error", "capped")


def _detect_totals(report: RunReport):
    """Detect-tile parse outcomes summed over the documents that carry them, and
    how many documents do not. tiles == ok + salvaged + failed + empty + unknown
    + error by construction of detect_characteristics (`capped` overlays it),
    and the digest keeps that identity checkable. Dumps from before D1 are counted, never folded in as 0:
    "salvaged 0" would claim no tile lost items when nothing looked."""
    known = [d.detect_stats for d in report.doc_scores if d.detect_stats is not None]
    totals = {k: sum(s.get(k, 0) for s in known) for k in _DETECT_KEYS}
    return totals, len(report.doc_scores) - len(known)


def _false_diagnosis_totals(report: RunReport) -> Dict:
    """Sum of DocScore.false_diagnosis. `total` must equal
    taxonomy.false_detection whenever not_measured_docs is 0."""
    cats: Dict[str, int] = {}
    by_kind: Dict[str, Dict[str, int]] = {}
    missing = 0
    for d in report.doc_scores:
        if d.false_diagnosis is None:
            missing += 1
            continue
        for k, v in d.false_diagnosis.items():
            cats[k] = cats.get(k, 0) + v
        for kind, per in (d.false_diagnosis_by_kind or {}).items():
            tgt = by_kind.setdefault(kind, {})
            for k, v in per.items():
                tgt[k] = tgt.get(k, 0) + v
    return {"categories": cats, "by_kind": by_kind,
            "total": sum(cats.values()), "not_measured_docs": missing}


def _note_counts(report: RunReport) -> Tuple[Dict[str, int], int]:
    """Aggregate the tags scoring left on matched pairs.

    Reads ONLY the `cause:` and `misplaced` tokens — a fixed vocabulary written
    by score._cause. It never touches `field_errors`, which spells out client
    values, so the digest stays safe to commit and to show an agent."""
    causes: Dict[str, int] = {}
    misplaced = 0
    for d in report.doc_scores:
        for p in d.pairs:
            for note in p.notes:
                if note.startswith("cause:"):
                    key = note.split(":", 1)[1]
                    causes[key] = causes.get(key, 0) + 1
                elif note == "misplaced":
                    misplaced += 1
    return causes, misplaced


# The field names score._compare_fields can report, in digest order. A closed
# vocabulary is what makes reading the left-hand side of a field_errors entry
# safe: anything else is bucketed as "other" instead of forwarded.
_FIELD_NAMES = ("char_type", "nominal", "upper_tol", "lower_tol")


def _field_failure_counts(report: RunReport) -> Tuple[Dict[str, int],
                                                      Dict[str, int]]:
    """Which FIELD each matched-but-wrong row got wrong, and in what combination.

    field_acc collapses a four-way conjunction — _compare_fields requires
    char_type, nominal, upper_tol and lower_tol to agree — so "196 wrong rows"
    says nothing about which of the four moved. A tolerance the reader dropped
    and a nominal it hallucinated need different prompt text, and nothing in the
    digest distinguished them.

    Reads ONLY the field NAME: the text left of the first ":" in each entry,
    which score._compare_fields writes from the tuple above. The value text to
    the right is never touched, so this is as values-blind as _note_counts.

    Two aggregates, because they answer different questions. The per-field
    histogram sizes each field's contribution; the signature histogram says
    whether failures co-occur, which is what separates "the reader omits
    tolerances" from "the reader misreads whole callouts".

    BOTH key spaces are namespaced (`field:<name>`, `fields:<a>+<b>`) rather
    than bare. The pre-commit hook blocks any staged .json containing
    `"upper_tol"` or `"lower_tol"` as a quoted token, because that is the shape
    of a gold record and it cannot tell a COUNT keyed by a field name from a
    VALUE stored under one. Digests are committed, so a bare key would make
    every future digest need the SINDRI_ALLOW_DATA_COMMIT bypass — weakening a
    data guard permanently to save six characters.

    The signature space needs the prefix for a reason that is easy to miss: a
    multi-field key like `char_type+nominal+upper_tol+lower_tol` is already
    safe, because the token is not quote-delimited there. It is the SINGLE-field
    signature — a row where only `upper_tol` was wrong — that emits a bare
    `"upper_tol"` key. Prefixing the whole space removes the special case
    instead of relying on nobody rediscovering it."""
    per_field: Dict[str, int] = {}
    signatures: Dict[str, int] = {}
    for d in report.doc_scores:
        for p in d.pairs:
            if not p.field_errors:
                continue
            names = _wrong_field_names(p)
            for n in names:
                per_field[f"field:{n}"] = per_field.get(f"field:{n}", 0) + 1
            key = _field_signature(names)
            signatures[key] = signatures.get(key, 0) + 1
    return per_field, signatures


def _wrong_field_names(pair) -> set:
    """The field NAMES a pair got wrong -- the text left of the first ":" --
    never the values to the right of it."""
    names = set()
    for err in pair.field_errors:
        name = err.split(":", 1)[0].strip()
        names.add(name if name in _FIELD_NAMES else "other")
    return names


def _field_signature(names: set) -> str:
    """Fixed order, so the same combination always produces the same key, and
    namespaced for the pre-commit hook -- see _field_failure_counts. Shared with
    _read_accuracy_by_kind so the two histograms can never disagree about what a
    signature is."""
    return "fields:" + "+".join(n for n in _FIELD_NAMES + ("other",)
                                if n in names)


# The closed vocabulary score._ctype_label may emit. Imported rather than
# copied: it IS score's whitelist, and a digest that accepted a wider set than
# score produces would forward whatever a future note format put there.
_CTYPE_VOCAB = frozenset(
    _PARSER_CHAR_TYPES | {"empty"}
    | {f"unmapped({p})" for p in _PARSER_CHAR_TYPES | {"none", "ambiguous"}})


def _char_type_confusion(report: RunReport) -> Tuple[Dict[str, int], int]:
    """Gold char_type -> predicted char_type, over the rows where they disagree.

    `wrong:char_type` is the largest single failure mode on this corpus — 115 of
    308 matched pairs — and `field_failure_modes` records only THAT the type is
    wrong. Which pair of types was confused is what routes the work, and the
    routes are genuinely different: `parser.py` infers Diameter from a leading
    Ø, so a gold Diameter predicted as Distance is a dropped symbol the read
    stage can fix, the reverse is an invented one, and a Position/Flatness swap
    is `parser._GDT_SYMBOLS` rather than anything the model did.

    It also settles a question policy alone could not. A synonym-map gap and a
    real perception failure produce the same `wrong:char_type` count; only this
    aggregate separates them, and the `unmapped` bucket is what says which.

    Selects rows exactly as `_field_failure_counts` does — the field name left
    of the first ":" — so the counts reconcile against `field:char_type` by
    construction rather than by coincidence. Both label sides arrive already
    canonicalised by `score._ctype_label`; anything outside that vocabulary is
    bucketed `other` rather than forwarded, for the same reason an unknown field
    name becomes `field:other`: a values-blind file must not inherit an upstream
    format change. `not_measured` counts char_type-wrong rows from reports that
    predate the note, for the same reason `field_failure_modes_not_measured`
    exists — a silent `{}` would read as "no confusions" for a run with 115."""
    out: Dict[str, int] = {}
    not_measured = 0
    for d in report.doc_scores:
        for p in d.pairs:
            if not any(e.split(":", 1)[0].strip() == "char_type"
                       for e in p.field_errors):
                continue
            key = _ctype_key(p)
            if key is None:
                not_measured += 1
                continue
            out[key] = out.get(key, 0) + 1
    return out, not_measured


def _ctype_key(pair) -> Optional[str]:
    """`chartype:<gold>-><pred>` from the pair's `ctype:` note, or None for a
    report that predates the note. Both sides are closed-vocabulary labels
    (score._ctype_label); anything else becomes `other`, never forwarded."""
    note = next((n.split(":", 1)[1] for n in pair.notes
                 if n.startswith("ctype:")), None)
    if note is None:
        return None
    gold, _, pred = note.partition("->")
    return (f"chartype:{gold if gold in _CTYPE_VOCAB else 'other'}"
            f"->{pred if pred in _CTYPE_VOCAB else 'other'}")


def scorer_side(pair) -> str:
    """How the scorer reads gold's label: a characteristic name, `none` (no
    type word it knows), `ambiguous`, `empty`, or `not_measured`. Closed
    vocabulary only -- taken from the `ctype:` note, never from the label."""
    key = _ctype_key(pair)
    if key is None:
        return "not_measured"
    gold = key[len("chartype:"):].partition("->")[0]
    if gold.startswith("unmapped(") and gold.endswith(")"):
        return gold[len("unmapped("):-1]
    return gold


def is_char_type_only(pair) -> bool:
    """Wrong in char_type and in NOTHING else: the only rows a char_type fix
    can make fully correct. Public because app.eval.review selects its operator
    worksheet with it -- the worksheet and this digest must name the same rows,
    or the operator reviews a different set from the one the counts describe."""
    return (not pair.fields_correct
            and _wrong_field_names(pair) == {"char_type"})


# The three ways score._failure_modes can describe a wrong field.
_FAILURE_MODES = ("missing", "wrong", "spurious")


def _failure_mode_counts(report: RunReport) -> Tuple[Dict[str, int], int]:
    """`<mode>:<field>` histogram over matched-but-wrong rows, plus the number
    of wrong rows that carry no mode tag at all.

    The second number is not decoration. A report scored before
    score._failure_modes existed carries no tags, and an empty histogram would
    read as "no field failed" — the same confident wrong answer that
    DocScore.frame_origin_frac's None default exists to prevent, which fooled
    this author once already. A non-zero not_measured means: re-score before
    believing this block.

    These keys need no `field:` prefix — the pre-commit guard screens for a
    quote-delimited `"upper_tol"`, and `"missing:upper_tol"` is not that."""
    counts: Dict[str, int] = {}
    not_measured = 0
    for d in report.doc_scores:
        for p in d.pairs:
            if not p.field_errors:
                continue
            tags = [n for n in p.notes
                    if n.split(":", 1)[0] in _FAILURE_MODES]
            if not tags:
                not_measured += 1
                continue
            for t in tags:
                counts[t] = counts.get(t, 0) + 1
    return counts, not_measured


def _dropped_tolerances(report: RunReport, anonymizer) -> Dict:
    """Rows where the pipeline produced no tolerance, and how many DISTINCT gold
    tolerance pairs those rows use — per document.

    This is the winnability test for the biggest failure bucket. `missing:` on a
    tolerance has two opposite explanations and the same count:

      few distinct values  -> a general tolerance (ISO 2768, title block) that is
                              not printed beside the callout at all, so NO reader
                              working from a callout crop can produce it. Those
                              rows are unwinnable by any prompt or detector, and
                              field accuracy has a ceiling well below 1.0.
      many distinct values -> the tolerances really are printed per callout and
                              the pipeline produced nothing for them, i.e. the
                              box clipped them off. That IS fixable.

    Per document, never pooled: a general tolerance is one value repeated within
    ONE drawing, so pooling 20 drawings' separate defaults would report 20
    "distinct" values and destroy exactly the signal this measures.

    Cardinalities only. A count of distinct tolerances says nothing about what
    any of them is."""
    measured = [d for d in report.doc_scores
                if d.dropped_tol_rows is not None
                and d.dropped_tol_distinct is not None]
    return {
        "rows": sum(d.dropped_tol_rows for d in measured),
        # Non-zero means re-score before believing this block.
        "not_measured": len(report.doc_scores) - len(measured),
        "docs": [{"doc": anonymizer(d.doc_id), "rows": d.dropped_tol_rows,
                  "distinct": d.dropped_tol_distinct}
                 for d in sorted(measured, key=lambda d: -d.dropped_tol_rows)
                 if d.dropped_tol_rows],
    }


def _confidence_by_taxonomy(report: RunReport) -> Tuple[Dict[str, Dict[str, int]],
                                                        int]:
    """Read-confidence band × taxonomy over matched pairs, plus the pairs with
    no band recorded.

    This is the price list for a review-flag threshold move: rows below a
    candidate threshold become flagged (w=1), and whether that is a win depends
    entirely on how many of them were wrong (w=5 if they escape). It also sizes
    the confound in every prompt arm — a prompt edit changes token confidences,
    so some of an arm's cost delta is threshold churn rather than reading.

    Bands are the fixed labels score._conf_bucket writes; not_measured counts
    pairs from reports that predate the tag, for the same reason
    field_failure_modes_not_measured exists."""
    out: Dict[str, Dict[str, int]] = {}
    not_measured = 0
    for d in report.doc_scores:
        for p in d.pairs:
            band = next((n.split(":", 1)[1] for n in p.notes
                         if n.startswith("conf:")), None)
            if band is None:
                not_measured += 1
                continue
            row = out.setdefault(band, {})
            key = p.taxonomy or "unset"
            row[key] = row.get(key, 0) + 1
    return out, not_measured


def _cause_crosstab(report: RunReport) -> Dict[str, Dict[str, int]]:
    """cause × misplaced × silent-or-flagged, for every matched-but-wrong row.

    `misread` is routinely read as "perception failure", but a pair matched
    further from its balloon than misplaced_frac may have read a DIFFERENT
    callout perfectly. Those are pairing failures, and no prompt edit can move
    them — so the share of misread that is misplaced is the number that decides
    whether a read-prompt arm is worth a card at all. Both tags were already on
    every pair (score_doc writes them); only the join was missing.

    Reads the same fixed note vocabulary as _note_counts, plus the taxonomy
    string, so it carries no client text."""
    out: Dict[str, Dict[str, int]] = {}
    for d in report.doc_scores:
        for p in d.pairs:
            cause = next((n.split(":", 1)[1] for n in p.notes
                          if n.startswith("cause:")), None)
            if cause is None:
                continue
            row = out.setdefault(cause, {"total": 0, "misplaced": 0,
                                         "on_target": 0, "escaped": 0,
                                         "flagged": 0})
            row["total"] += 1
            row["misplaced" if "misplaced" in p.notes else "on_target"] += 1
            row["escaped" if p.taxonomy == "escaped_error" else "flagged"] += 1
    return out


def _clamp_split(report: RunReport, anonymizer,
                 limit: int = CLAMP_LIST_MAX) -> Tuple[List, Dict]:
    """Clamped documents, and clamped-vs-unclamped macro means.

    render.py reduces dpi on sheets that would exceed the 80 MP budget, so those
    documents are extracted at up to a third of the requested resolution. Before
    anyone reads a low recall as a statement about the model, this says whether
    the misses concentrate there. Ids come from the local salt, so they join to
    worst_docs — unlike the predict log's, which are minted per container.

    THREE buckets, not two. effective_dpi is 0.0 in any DocScore written before
    the field existed, and folding those into "unclamped" would report "nothing
    was clamped" for a run where four documents were — a confident wrong answer
    from a view whose entire job is interpretability. Unknown gets its own
    bucket, so `unknown_dpi.n > 0` reads as "re-score before believing this"."""
    requested = report.config.dpi
    known = [d for d in report.doc_scores if d.effective_dpi > 0.0]
    unknown = [d for d in report.doc_scores if d.effective_dpi <= 0.0]
    clamped = sorted((d for d in known if d.effective_dpi < requested - 0.5),
                     key=lambda d: d.effective_dpi)
    clamped_ids = {d.doc_id for d in clamped}
    rest = [d for d in known if d.doc_id not in clamped_ids]

    def block(docs):
        n = len(docs)
        return {
            "n": n,
            # MACRO: unweighted mean over documents. The headline micro_recall
            # pools rows across the run, so the two are different statistics —
            # the name says so, because an unlabelled "mean_recall" next to a
            # micro headline is exactly the mis-read this plan exists to prevent.
            "macro_mean_recall": (round(sum(d.recall for d in docs) / n, 4)
                                  if n else None),
            "mean_review_cost": (round(sum(d.review_cost for d in docs) / n, 2)
                                 if n else None),
            # A SUM, not a mean: it answers "how much of the undetected-miss
            # mass sits in this bucket?", which is what decides between tiled
            # rendering for oversized sheets and detector tile-size work.
            "missed_isolated": sum(d.missed_isolated for d in docs),
        }

    listed = [{"doc": anonymizer(d.doc_id),
               "effective_dpi": round(d.effective_dpi),
               "recall": round(d.recall, 4),
               "review_cost": d.review_cost,
               # Per sheet, because the fix is per sheet: a page that merely
               # overshot the budget can be un-clamped by raising it, while a
               # 598 MP sheet needs true tiling. Averaging the two hides that.
               "missed_isolated": d.missed_isolated} for d in clamped[:limit]]
    return listed, {"clamped": block(clamped), "unclamped": block(rest),
                    "unknown_dpi": block(unknown)}


def _kind_totals(report: RunReport) -> Tuple[Dict[str, int], Dict[str, int],
                                             Dict[str, int]]:
    """Predictions, unmatched predictions, and MATCHED predictions by detector
    kind, summed over the run. Kind names are a fixed detector vocabulary, never
    client text.

    The three reconcile per kind: preds[k] == matched[k] + false[k], because a
    prediction either paired with in-scope gold or it did not. That identity is
    what turns "N false detections are out-of-scope kinds" from a quoted number
    into a checked one."""
    preds: Dict[str, int] = {}
    false: Dict[str, int] = {}
    matched: Dict[str, int] = {}
    for d in report.doc_scores:
        for k, v in d.pred_kinds.items():
            preds[k] = preds.get(k, 0) + v
        for k, v in d.false_kinds.items():
            false[k] = false.get(k, 0) + v
        for k, v in d.matched_kinds.items():
            matched[k] = matched.get(k, 0) + v
    return preds, false, matched


# 1% of the page diagonal. NOT an epsilon on float noise: PDF rects round-trip
# with deviations around 1e-5 of the diagonal (a few thousandths of a point),
# which is physically nothing. A 1e-6 threshold put 19 of 20 documents in the
# "mismatched" bucket and left n=1 in the comparison group, making the contrast
# meaningless. 0.01 of the diagonal is the smallest difference that could move a
# callout appreciably against a 0.10 match gate.
FRAME_MISMATCH_EPS = 0.01


def _frame_mismatch(report: RunReport, anonymizer) -> Dict:
    """Documents whose gold and dump page frames disagree.

    score_doc converts predictions to points with dump.page_rect but scales the
    match gate by gold.page_rect's diagonal, and nothing validates the two. Gold
    geometry is CV-recovered from the ballooned drawing while predictions come
    from the clean original, so the two files can disagree. Only an ORIGIN
    disagreement actually translates predictions -- to_points ignores width and
    height -- so a large frac here is a lead to confirm, not a proven fault."""
    def worst(d):
        return max(d.frame_origin_frac, d.frame_extent_frac)

    # THREE groups, for the same reason the dpi split has three: a report written
    # before these fields existed measured nothing, and calling that "agrees"
    # reports a clean bill of health for a run with 14 mismatched documents.
    measured = [d for d in report.doc_scores
                if d.frame_origin_frac is not None
                and d.frame_extent_frac is not None]
    unmeasured = [d for d in report.doc_scores if d not in measured]
    bad = sorted((d for d in measured if worst(d) > FRAME_MISMATCH_EPS),
                 key=lambda d: -worst(d))
    ok = [d for d in measured if worst(d) <= FRAME_MISMATCH_EPS]

    def micro_recall(docs):
        """MICRO, pooling rows -- deliberately not the macro mean used elsewhere.
        A document with a single gold row scored recall 1.0 while carrying the
        second-largest extent mismatch, and under a macro mean that one row
        outweighed a 67-row sheet. Pooling rows stops one-row documents from
        dominating the very comparison they cannot inform."""
        g = sum(d.n_gold for d in docs)
        m = sum(d.n_gold - d.counts.get("missed", 0) for d in docs)
        return round(m / g, 4) if g else None

    return {
        "n_docs_affected": len(bad),
        "n_docs_frames_agree": len(ok),
        # Non-zero means re-score before believing this block.
        "n_docs_not_measured": len(unmeasured),
        "max_frac": max((worst(d) for d in bad), default=0.0),
        # The comparison that says whether this matters: recall on the documents
        # whose frames agree vs the ones where they do not.
        "micro_recall_frames_agree": micro_recall(ok),
        "micro_recall_frames_differ": micro_recall(bad),
        # recall alongside each doc, because a frame fault shows up as recall ~0
        # with predictions still present -- the pairing is the evidence.
        "docs": [{"doc": anonymizer(d.doc_id),
                  "origin": d.frame_origin_frac, "extent": d.frame_extent_frac,
                  "recall": round(d.recall, 4)} for d in bad],
    }


def auto_accept_precision(taxonomy: Dict[str, int]) -> Optional[float]:
    """correct / (correct + escaped_error): precision of the unflagged matched
    rows. None when nothing is unflagged -- an empty set has no precision, and
    any number would lie (1.0 rewards flag-everything, 0.0 is invented)."""
    correct = taxonomy.get("correct", 0)
    n_auto = correct + taxonomy.get("escaped_error", 0)
    return round(correct / n_auto, 4) if n_auto else None


def _auto_accept(report: RunReport) -> Dict:
    """Precision and rate of the rows a reviewer is told NOT to check.

    flag=1 against escaped=5 makes review cost fall whenever more rows are
    flagged, down to flagging everything (223 vs 406 on dev, 2026-09-25) --
    which automates nothing. The product's value is the unflagged set, so a
    policy change must make it more trustworthy, not merely smaller. None when
    nothing is unflagged: an empty set has no precision, and 1.0 would reward
    flag-everything with a perfect score."""
    t = report.taxonomy
    correct, escaped = t.get("correct", 0), t.get("escaped_error", 0)
    n_auto = correct + escaped
    n_gold = sum(d.n_gold for d in report.doc_scores)
    # Delivered precision adds the phantoms that ship unflagged. Measured only
    # when EVERY document carries the count: a partial sum would read as fewer
    # phantoms than there are, i.e. as better precision than was achieved.
    not_measured = sum(1 for d in report.doc_scores if d.false_unflagged is None)
    false_unflagged = (None if not_measured else
                       sum(d.false_unflagged for d in report.doc_scores))
    n_delivered = None if false_unflagged is None else n_auto + false_unflagged
    return {"n_auto": n_auto, "correct": correct, "escaped": escaped,
            "precision": auto_accept_precision(t),
            "rate": round(correct / n_gold, 4) if n_gold else None,
            "false_unflagged": false_unflagged,
            "false_unflagged_not_measured": not_measured,
            "n_delivered": n_delivered,
            "delivered_precision": (round(correct / n_delivered, 4)
                                    if n_delivered else None)}


def per_doc_rows(report: RunReport, anonymizer) -> List[Dict]:
    """One row per drawing -- hashed id and counts only, no client values.

    For picking which drawings to show the client: `worst_docs` ranks by cost
    alone, which cannot tell a clean drawing from a small one."""
    rows = []
    for d in report.doc_scores:
        c = d.counts
        correct = c.get("correct", 0) + c.get("flagged_correct", 0)
        rows.append({
            "doc": anonymizer(d.doc_id),
            "n_gold": d.n_gold, "n_pred": d.n_pred,
            "review_cost": d.review_cost,
            "effective_dpi": d.effective_dpi,
            "recall": round(correct / d.n_gold, 3) if d.n_gold else None,
            "precision": round(correct / d.n_pred, 3) if d.n_pred else None,
            "counts": dict(c),
        })
    return sorted(rows, key=lambda r: r["doc"])


def summarize(report: RunReport, anonymizer, top: int = 10) -> Dict:
    """Privacy-safe digest of a run: aggregate metrics only, doc ids hashed.

    A RunReport embeds client values — `DocScore.pairs[].field_errors` spells out
    gold vs predicted (e.g. "nominal: '6,5'!='5,5'"). This function is the only
    sanctioned way to look at a run: it reads none of that, so the result can be
    shown to an AI agent, committed, or pasted into a ticket."""
    causes, misplaced = _note_counts(report)
    field_failures, field_signatures = _field_failure_counts(report)
    failure_modes, modes_not_measured = _failure_mode_counts(report)
    conf_taxonomy, conf_not_measured = _confidence_by_taxonomy(report)
    ctype_confusion, ctype_not_measured = _char_type_confusion(report)
    clamped_docs, clamp_split = _clamp_split(report, anonymizer)
    pred_kinds, false_kinds, matched_kinds = _kind_totals(report)
    detect_totals, detect_unmeasured = _detect_totals(report)
    worst = sorted(report.doc_scores, key=lambda d: (-d.review_cost, d.doc_id))
    return {
        "run": report.run_name,
        "split": report.split_used,
        "splits_hash": report.splits_hash,
        "n_docs": len(report.doc_scores),
        "n_gold": sum(d.n_gold for d in report.doc_scores),
        "n_pred": sum(d.n_pred for d in report.doc_scores),
        "mean_review_cost": report.mean_review_cost,
        "micro_recall": report.micro_recall,
        "micro_precision": report.micro_precision,
        "escaped_rate": report.escaped_rate,
        "taxonomy": dict(report.taxonomy),
        # Precision of the unflagged rows -- the guard against flag-everything,
        # which review cost alone rewards. See _auto_accept.
        "auto_accept": _auto_accept(report),
        # Non-null = DERIVED by `score --reapply-policy` from older dumps, not
        # measured by a predict run. Carried so a committed digest cannot pass
        # a derived number off as a measured one.
        "reapplied_policy": report.reapplied_policy,
        # Handoff §6 routing: misparse -> parser hardening (Rung 1),
        # misread -> prompts (Rung 2) then LoRA (Rung 3).
        "error_causes": causes,
        # The same rows, split by whether the pair is even on the right callout.
        # misplaced+on_target == total == escaped+flagged for every cause, and
        # the totals reproduce error_causes above.
        "error_cause_crosstab": _cause_crosstab(report),
        # Matched, but further from its gold balloon than misplaced_frac — a
        # geometry-quality signal that is not an error in its own right.
        "misplaced_matches": misplaced,
        # Which FIELD the matched-but-wrong rows got wrong. field_acc is a
        # four-way conjunction, so without this a read-prompt arm cannot be
        # aimed. Signatures sum to escaped_error + flagged_error.
        "field_failures": field_failures,
        "field_failure_signatures": field_signatures,
        # HOW each wrong field failed: omitted, disagreeing, or invented. Sums
        # to the same total as field_failures. not_measured > 0 means the report
        # predates the tags — re-score, do not read the histogram as complete.
        "field_failure_modes": failure_modes,
        "field_failure_modes_not_measured": modes_not_measured,
        # WHICH two types each char_type-wrong row confused. The largest single
        # failure mode here, and the only aggregate that can tell a synonym-map
        # gap ('unmapped') from a real perception failure (Diameter->Distance).
        # Sums to field_failures['field:char_type'] by construction.
        "char_type_confusion": ctype_confusion,
        "char_type_confusion_not_measured": ctype_not_measured,
        # The price list for a review-flag threshold move, and the size of the
        # threshold-churn confound in any prompt arm. Covers every matched pair.
        "confidence_by_taxonomy": conf_taxonomy,
        "confidence_not_measured": conf_not_measured,
        # Is the dropped-tolerance bucket winnable? rows vs distinct per
        # document: few distinct means a general tolerance no reader can see,
        # many means a box clipping a printed one off.
        "dropped_tolerances": _dropped_tolerances(report, anonymizer),
        "clamped_docs": clamped_docs,
        "clamped_vs_unclamped": clamp_split,
        # Gold is filtered to match_params.score_kinds; predictions are not. A
        # non-dimension kind here is a detection the metric cannot credit.
        "pred_kinds": pred_kinds,
        "false_detections_by_kind": false_kinds,
        # Kinds that DID match in-scope gold. A non-"dimension" entry here is a
        # match that filtering predictions to score_kinds would destroy, turning
        # a w=2 false detection into a w=10 miss — so this is the number that
        # says whether that filter helps or hurts.
        "matched_by_pred_kind": matched_kinds,
        # Which Rung 1 knob the misses actually point at. contended means a
        # detection was inside the match gate but the matcher spent it on a
        # neighbour (merge_adjacent/dedupe collapsed siblings); isolated means
        # nothing was detected there (tile size, overlap, confidence);
        # unlocated means the gold row has no balloon position, so no detection
        # change can reach it. They sum to taxonomy.missed.
        "frame_mismatch": _frame_mismatch(report, anonymizer),
        "missed_diagnosis": {
            "contended": sum(d.missed_contended for d in report.doc_scores),
            "isolated": sum(d.missed_isolated for d in report.doc_scores),
            "unlocated": sum(d.missed_unlocated for d in report.doc_scores),
        },
        # Sibling of missed_diagnosis: why each false detection is false.
        "false_diagnosis": _false_diagnosis_totals(report),
        # SIBLING to missed_diagnosis, never inside it: those three buckets
        # partition `missed` and the digest's whole credibility rests on that
        # identity holding. Coverage is a different question about the same
        # rows -- how many scored gold rows had no position at all, and how many
        # of those the value-matching path paired anyway.
        "gold_coverage": _unlocated_coverage(report),
        # Read accuracy against the SIZE of the crop -- the only thing that
        # can justify, or refute, a crop-resolution arm.
        "read_accuracy_by_crop_height": _read_accuracy_by_crop_height(report),
        # Per KIND, with the payable part: a kind whose errors are all
        # flagged costs the same fixed or not.
        "read_accuracy_by_kind": _read_accuracy_by_kind(report),
        # How many detect tiles lost items to the generation cap (salvaged) or
        # everything (failed). detect_not_measured > 0 means those documents'
        # dumps predate the telemetry; the totals then cover the rest only.
        "detect_stats": detect_totals,
        "detect_not_measured": detect_unmeasured,
        "config": report.config.model_dump(),
        "weights": report.weights.model_dump(),
        "match_params": report.match_params.model_dump(),
        "worst_docs": [{"doc": anonymizer(d.doc_id),
                        "review_cost": d.review_cost} for d in worst[:top]],
    }


def recompute_cost(counts: Dict[str, int], weights: ReviewCostWeights) -> float:
    """Review cost for any weight vector, straight from the taxonomy counts.

    Scoring already recorded what happened; only the price tag changes. This is
    what lets the client's real weights arrive late without re-running anything
    — and lets a verdict be checked against every plausible weighting."""
    flagged = counts.get("flagged_correct", 0) + counts.get("flagged_error", 0)
    return (weights.miss * counts.get("missed", 0)
            + weights.escaped * counts.get("escaped_error", 0)
            + weights.false * counts.get("false_detection", 0)
            + weights.flag * flagged)


# Plausible reviewer economics, spanning the range the client's real numbers
# could land in: a miss always costs most, a flag always least, but how much
# more varies. If a verdict holds across all of these, the exact numbers do not
# change the decision.
WEIGHT_GRID = (
    ReviewCostWeights(miss=10, escaped=5, false=2, flag=1),    # documented default
    ReviewCostWeights(miss=20, escaped=8, false=2, flag=1),    # misses dominate
    ReviewCostWeights(miss=5, escaped=4, false=2, flag=1),     # flatter
    ReviewCostWeights(miss=10, escaped=5, false=4, flag=2),    # phantoms costly
    ReviewCostWeights(miss=8, escaped=8, false=1, flag=1),     # silent errors as bad
    ReviewCostWeights(miss=3, escaped=2, false=1, flag=1),     # nearly flat
)


def _weight_sensitivity(a: RunReport, b: RunReport) -> Dict:
    """How often B beats A across the plausible weightings."""
    wins, deltas = 0, []
    for weights in WEIGHT_GRID:
        cost_a = sum(recompute_cost(d.counts, weights) for d in a.doc_scores)
        cost_b = sum(recompute_cost(d.counts, weights) for d in b.doc_scores)
        n = max(1, len(a.doc_scores))
        deltas.append(round((cost_b - cost_a) / n, 4))
        if cost_b < cost_a:
            wins += 1
    fraction = wins / len(WEIGHT_GRID)
    return {
        "n_weight_vectors": len(WEIGHT_GRID),
        "b_better_fraction": fraction,
        "mean_delta_per_weighting": deltas,
        # A verdict that flips with the weights needs the client's real numbers;
        # one that holds everywhere does not.
        "robust": fraction in (0.0, 1.0),
    }


def _check_comparable(a: RunReport, b: RunReport, anonymizer=None) -> None:
    """Raises on any incomparability. Messages must not name a real document:
    this is an exception path, so it reaches a terminal and a log without passing
    through the digest that normally does the hashing. Without an anonymizer it
    identifies the document by position instead of by id -- never by part
    number."""
    def where(doc_id, i):
        return anonymizer(doc_id) if anonymizer else f"document #{i} (of {len(a.doc_scores)})"

    ids_a = [d.doc_id for d in a.doc_scores]
    ids_b = [d.doc_id for d in b.doc_scores]
    if ids_a != ids_b:
        raise ValueError(f"doc set differs: {len(ids_a)} vs {len(ids_b)} docs "
                         f"(runs are only comparable on the identical corpus)")
    for i, (da, db) in enumerate(zip(a.doc_scores, b.doc_scores), 1):
        if da.gold_hash != db.gold_hash:
            raise ValueError(f"gold differs for {where(da.doc_id, i)}: scored "
                             f"against different gold data — re-score both runs")
    if a.weights != b.weights:
        raise ValueError("weights differ between runs — re-score with one set")
    if a.match_params != b.match_params:
        raise ValueError("match params differ between runs — re-score with one set")
    if a.splits_hash and b.splits_hash and a.splits_hash != b.splits_hash:
        raise ValueError("splits differ between runs")


def compare_runs(a: RunReport, b: RunReport, seed: int = 13,
                 n_boot: int = N_BOOTSTRAP, anonymizer=None) -> Dict:
    """Paired comparison: delta = b - a per document (negative = b better).
    Returns headline deltas, a bootstrap CI on the mean delta, and regression
    warnings. Deterministic for fixed seed.

    The bootstrap CI is uninformative for very small doc sets (n < ~10): with
    n=1 any nonzero delta is reported significant."""
    _check_comparable(a, b, anonymizer)
    deltas = [db.review_cost - da.review_cost
              for da, db in zip(a.doc_scores, b.doc_scores)]
    n = len(deltas)
    mean_delta = sum(deltas) / n if n else 0.0

    rng = random.Random(seed)
    boot_means = sorted(
        sum(deltas[rng.randrange(n)] for _ in range(n)) / n
        for _ in range(n_boot)) if n else [0.0]
    ci95 = (boot_means[int(0.025 * len(boot_means))],
            boot_means[int(0.975 * len(boot_means)) - 1])
    significant = bool(deltas) and (ci95[1] < 0.0 or ci95[0] > 0.0)

    warnings = []
    improved = mean_delta < 0
    if improved and b.micro_recall < a.micro_recall - 0.005:
        warnings.append(
            f"review-cost improved but recall dropped "
            f"{a.micro_recall:.3f} -> {b.micro_recall:.3f} — likely a net "
            f"review-time LOSS on missed callouts (handoff §6 regression guard)")
    if improved and b.escaped_rate > a.escaped_rate + 0.005:
        warnings.append(
            f"review-cost improved but escaped-error rate rose "
            f"{a.escaped_rate:.3f} -> {b.escaped_rate:.3f} — silent errors up")
    # RunConfig is deliberately NOT part of _check_comparable: refusing here
    # would block the Rung-3 experiment, which IS a cross-base comparison (an
    # AWQ baseline against the same weights loaded as 4-bit NF4). But it must not
    # be silent either — a base change is larger than any knob measured on this
    # corpus, and attributing it to an arm's treatment is the exact mistake this
    # warning exists to prevent. It fires regardless of direction: a base swap
    # invalidates the reading whether the cost went up or down.
    if a.config.model_id != b.config.model_id:
        warnings.append(
            f"base model differs: {a.config.model_id!r} -> {b.config.model_id!r}. "
            f"This delta includes the base-model change, not only the treatment. "
            f"State both models wherever this result is quoted.")
    # The same defect one field over. A hybrid run keeps the READ model in
    # model_id and changes only the detector, so the warning above stays silent
    # on exactly the comparison where the detector IS the treatment -- as it did
    # on r3-hybrid vs r3-awqcontrol, a +40.00 delta whose entire cause was the
    # boxes. Absence of the key means one checkpoint served everything, which is
    # every dump before 2026-09-11, so two single-model runs stay quiet.
    det_a = (a.config.extra or {}).get("detect_model")
    det_b = (b.config.extra or {}).get("detect_model")
    if det_a != det_b:
        warnings.append(
            f"detect model differs: {det_a or a.config.model_id!r} -> "
            f"{det_b or b.config.model_id!r}. Detection is a different stage "
            f"from reading and this delta includes the change of detector. "
            f"State which model localised wherever this result is quoted.")

    # A third instance of the same defect: the ACTIVE flag/drop rules
    # (review.active_review_policy, RunConfig.extra) are a post-read stage
    # just like the detector is a pre-read one. r3-* dumps predate them
    # entirely; r4-* dumps carry them. Comparing across that boundary would
    # attribute the policy's own -13 to -15 (dev/test, when the kept set was
    # first added) to whatever else the arm under test changed.
    pol_a = ((a.config.extra or {}).get("flag_rules"),
            (a.config.extra or {}).get("drop_rules"))
    pol_b = ((b.config.extra or {}).get("flag_rules"),
            (b.config.extra or {}).get("drop_rules"))
    if pol_a != pol_b:
        warnings.append(
            f"review policy differs: flag_rules/drop_rules {pol_a} -> "
            f"{pol_b}. This delta includes the policy change, not only the "
            f"treatment (-13 to -15 on dev/test when the kept set was "
            f"added). State which policy each side ran wherever this result "
            f"is quoted.")
    # The value conventions (app/pipeline/conventions.py) are one more post-read
    # stage. A dump without the key was parsed by BASELINE; a --reapply-policy
    # report names the conventions it was re-parsed under, since its dump
    # config is stale.
    def _conventions(r):
        rp = r.reapplied_policy or {}
        if "conventions" in rp:
            return list(rp["conventions"])
        return list((r.config.extra or {}).get("conventions",
                                               _conv.BASELINE))
    conv_a, conv_b = _conventions(a), _conventions(b)
    if conv_a != conv_b:
        warnings.append(
            f"value conventions differ: {conv_a} -> {conv_b}. The nominal / "
            f"O-TOL / U-TOL column rules changed between the two sides, so "
            f"this delta includes the parser change, not only the treatment. "
            f"State which conventions each side ran wherever this result is "
            f"quoted.")
    # Drop stage 4 (B3b) is one more post-read stage, recorded on its own key
    # (it is not in drop_rules), so the policy warning above cannot see it. A
    # derived report applied it only where dumps store their tables: with any
    # scored document unmeasured it is "partial", neither on nor off. A
    # missing key and None both mean off (every run before B3b).
    def _table_drop(r):
        rp = r.reapplied_policy
        if rp is not None and "table_drop" in rp:
            if rp.get("table_drop") and (rp.get("table_drop_not_measured") or 0) > 0:
                return "partial"
            return rp.get("table_drop") or None
        return (r.config.extra or {}).get("table_drop") or None
    td_a, td_b = _table_drop(a), _table_drop(b)
    if td_a != td_b:
        warnings.append(
            f"table drop differs: {td_a} -> {td_b}. Drop stage 4 (rows inside "
            f"ruled tables to the tray) ran on one side only, or only on the "
            f"dumps that store their tables (partial), so this delta includes "
            f"it. State which side ran it wherever this result is quoted.")
    # reapplied_policy marks a report as DERIVED (score --reapply-policy
    # re-parsed and re-flagged a stored dump offline) rather than measured by
    # a predict run. Comparing a derived report against a measured one blends
    # the two without saying so.
    reapplied_a = a.reapplied_policy is not None
    reapplied_b = b.reapplied_policy is not None
    if reapplied_a != reapplied_b:
        warnings.append(
            f"reapplied_policy differs: {a.run_name}={reapplied_a}, "
            f"{b.run_name}={reapplied_b} — one side is DERIVED "
            f"(score --reapply-policy re-parsed and re-flagged stored dumps "
            f"offline) and the other was measured by a predict run. State "
            f"which side is derived wherever this result is quoted.")

    return {
        "schema_version": SCHEMA_VERSION,
        "run_a": a.run_name, "run_b": b.run_name, "n_docs": n,
        "mean_delta": round(mean_delta, 4),
        "ci95": [round(ci95[0], 4), round(ci95[1], 4)],
        "significant": significant,
        "per_doc_deltas": {da.doc_id: round(d, 4)
                           for da, d in zip(a.doc_scores, deltas)},
        "headline": {
            a.run_name: {"mean_review_cost": a.mean_review_cost,
                         "recall": a.micro_recall,
                         "escaped_rate": a.escaped_rate},
            b.run_name: {"mean_review_cost": b.mean_review_cost,
                         "recall": b.micro_recall,
                         "escaped_rate": b.escaped_rate},
        },
        "weight_sensitivity": _weight_sensitivity(a, b),
        "warnings": warnings,
    }
