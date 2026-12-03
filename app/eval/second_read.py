"""`score --second-read-check`: what a SECOND reader (PaddleOCR, arm A) would do
to the three registered uses, with the gold pairs held fixed
(docs/plans/2026-12-03-paddle-second-read-registration.md).

Two halves. `read_rows` (below) is the I/O: it rebuilds each scored row's crop
the way extract.py did and reads it with an injected reader. `second_read_report`
is pure: it parses that text like the VLM's and counts, per use, what would
change. Pairs come from score_doc and are NEVER re-matched (the --reparse-check
discipline): a second reader changes values, and a re-match would credit it
with pairings instead.

Counts only; never a value. Keys avoid bare field names (the digest-key trap)."""
import statistics
from dataclasses import dataclass
from typing import Callable, Dict, List

from app.eval.reparse import (_HINTS, _dump_conventions, _matches_gold,
                              _same_parse)
from app.pipeline.parser import parse_value


@dataclass
class SecondRead:
    """One row's second read: text already normalised, wall seconds, and
    whether the reader raised (extract._safe_read turns a raise into an empty
    read, so without this a broken reader looks like one that saw nothing)."""
    text: str = ""
    seconds: float = 0.0
    error: bool = False


_TAXA = ("flagged_correct", "flagged_error", "correct", "escaped_error")


def _bump(out, key, n=1):
    out[key] = out.get(key, 0) + n


def second_read_report(dumps: Dict, golds: Dict, scores: List, reads: Dict,
                       statuses: Dict, conventions_for: Callable = _dump_conventions,
                       backend: str = "", normalizer: str = "") -> Dict:
    out = {"backend": backend, "normalizer": normalizer,
           "gate:n_pairs": 0, "gate:identical": 0, "gate:paddle_error": 0,
           "gate:not_read": 0, "gate:scale_mismatch": 0, "gate:no_drawing": 0,
           "gate:n_phantoms": 0, "gate:phantom_identical": 0, "tray:rows": 0,
           "use1:fix": 0, "use1:break": 0,
           "use2:flagged_wrong_paddle_right": 0, "use2:flagged_right_paddle_differs": 0,
           "use2:flagged_right_paddle_empty": 0,
           "use3:caught_escaped": 0, "use3:cost_correct": 0, "use3:phantoms_flagged": 0,
           "pairs:paddle_empty": 0}
    base = {"correct": 0, "escaped": 0, "false_unflagged": 0, "n_gold": 0}
    seconds = []
    # Reconciliation sums, over COUNTED docs only: base is rebuilt from the
    # score's own totals, so a doc that leaked in or out shows up as False.
    sums = {"correct": 0, "escaped": 0, "false_unflagged": 0, "n_gold": 0}
    counted = 0
    for score in scores:
        dump, gold = dumps[score.doc_id], golds[score.doc_id]
        # A doc with no read must not dilute the guards: its rows are in no
        # base, so the after-counts compare like with like.
        status = statuses.get(score.doc_id)
        if status in ("scale_mismatch", "no_drawing"):
            _bump(out, f"gate:{status}")
            continue
        counted += 1
        out["tray:rows"] += len(dump.result.suggestions)
        doc_reads = reads.get(score.doc_id, {})
        names = conventions_for(dump)
        preds = {c.pos: c for c in dump.result.characteristics}
        gold_by_num = {g.balloon: g for g in gold.characteristics}
        counts = score.counts
        base["correct"] += counts.get("correct", 0)
        base["escaped"] += counts.get("escaped_error", 0)
        base["n_gold"] += sum(counts.get(k, 0) for k in (*_TAXA, "missed"))
        sums["correct"] += counts.get("correct", 0)
        sums["escaped"] += counts.get("escaped_error", 0)
        sums["false_unflagged"] += score.false_unflagged or 0
        sums["n_gold"] += score.n_gold
        for r in doc_reads.values():
            seconds.append(r.seconds)
            if r.error:
                _bump(out, "gate:paddle_error")
        for pair in score.pairs:
            p, g = preds.get(pair.pred_pos), gold_by_num.get(pair.gold_balloon)
            if p is None or g is None:
                continue
            out["gate:n_pairs"] += 1
            names_hint = _HINTS.get(p.kind or "", "")
            vlm = parse_value(p.raw_text or "", hint=names_hint, conventions=names)
            if _same_parse(vlm, p):
                out["gate:identical"] += 1
            r = doc_reads.get(pair.pred_pos)
            if r is None:
                _bump(out, "gate:not_read")
                continue
            empty = not r.text.strip()
            second = parse_value(r.text, hint=names_hint, conventions=names)
            second_right = (not empty) and _matches_gold(second, g)
            differs = (not empty) and not _same_parse(second, p)
            was_right = pair.fields_correct
            kind = p.kind or "unknown"
            if empty:
                _bump(out, "pairs:paddle_empty")
            _bump(out, f"{pair.taxonomy}:vlm_{'R' if was_right else 'W'}"
                       f"_paddle_{'R' if second_right else 'W'}")
            if pair.flagged:
                def hit(key):
                    _bump(out, key); _bump(out, f"kind:{kind}:{key}")
                if differs and not was_right and second_right:
                    hit("use1:fix")
                if differs and was_right and not second_right:
                    hit("use1:break")
                if not was_right and second_right:
                    hit("use2:flagged_wrong_paddle_right")
                if was_right and empty:
                    hit("use2:flagged_right_paddle_empty")
                elif was_right and differs:
                    hit("use2:flagged_right_paddle_differs")
            elif empty or differs:
                key = {"escaped_error": "use3:caught_escaped",
                       "correct": "use3:cost_correct"}.get(pair.taxonomy)
                if key:
                    _bump(out, key); _bump(out, f"kind:{kind}:{key}")
        for pos in score.false_positions:
            p = preds.get(pos)
            if p is None:
                continue
            flagged = bool(p.needs_review)
            if not flagged:
                base["false_unflagged"] += 1
            hint = _HINTS.get(p.kind or "", "")
            out["gate:n_phantoms"] += 1
            if _same_parse(parse_value(p.raw_text or "", hint=hint,
                                       conventions=names), p):
                out["gate:phantom_identical"] += 1
            r = doc_reads.get(pos)
            if r is None:
                _bump(out, "gate:not_read")
                continue
            empty = not r.text.strip()
            agrees = (not empty) and _same_parse(
                parse_value(r.text, hint=hint, conventions=names), p)
            _bump(out, "false_detection:" + ("flagged" if flagged else "unflagged")
                  + ":" + ("empty" if empty else "agree" if agrees else "differs"))
            if not flagged and not agrees:
                _bump(out, "use3:phantoms_flagged")
                _bump(out, f"kind:{p.kind or 'unknown'}:use3:phantoms_flagged")
    after = {"correct": base["correct"] - out["use3:cost_correct"],
             "escaped": base["escaped"] - out["use3:caught_escaped"],
             "false_unflagged": base["false_unflagged"] - out["use3:phantoms_flagged"],
             "n_gold": base["n_gold"]}
    out["use3:base"], out["use3:after"] = base, after
    out["use3:docs_scored"], out["use3:docs_counted"] = len(scores), counted
    out["use3:base_reconciles"] = base == sums
    out["use3:guards"] = {"base": _guards(base), "after": _guards(after)}
    srt = sorted(seconds)
    out["timing"] = {"n_reads": len(srt),
                     "median_s": round(statistics.median(srt), 4) if srt else None,
                     "p95_s": round(srt[min(len(srt) - 1, int(0.95 * len(srt)))], 4)
                              if srt else None}
    return out


def _guards(t) -> Dict:
    """The project's standing auto-accept guards, from the same counts."""
    c, e, f, n = t["correct"], t["escaped"], t["false_unflagged"], t["n_gold"]
    return {"precision": round(c / (c + e), 4) if c + e else None,
            "delivered_precision": round(c / (c + e + f), 4) if c + e + f else None,
            "rate": round(c / n, 4) if n else None}
