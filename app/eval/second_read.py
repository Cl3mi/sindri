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
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List

from PIL import Image

from app.eval.reparse import (_HINTS, _dump_conventions, _matches_gold,
                              _same_parse)
# The read must be the pipeline's own: these are the functions extract.py read
# with, imported rather than copied so the check cannot drift from them.
from app.pipeline.extract import (_BASELINE_CROP_KNOBS, _best_read, _clamp,
                                  _is_vertical, _prep_crop, crop_pad_for,
                                  resolve_crop_knobs)
from app.pipeline.parser import parse_value
from app.pipeline.render import render_page

# A render at the dump's scale reproduces it to float precision (export_share.py).
_SCALE_TOL = 1e-6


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
        sums["false_unflagged"] += score.false_unflagged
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


def crop_env(extra) -> Dict:
    """The crop knobs the dump was READ with, as the env mapping extract.py's
    resolvers take. Absent keys mean the frozen baseline 6 / 40 / 3.0, NOT
    today's defaults: a pad-6 dump re-read at pad 24 would hand the second
    reader more context than the first one had."""
    extra = extra or {}
    pad, min_h, upscale = _BASELINE_CROP_KNOBS
    env = {"SINDRI_CROP_PAD": extra.get("crop_pad", pad),
           "SINDRI_CROP_MIN_H": extra.get("crop_min_h", min_h),
           "SINDRI_CROP_MAX_UPSCALE": extra.get("crop_max_upscale", upscale)}
    if "crop_pad_tall" in extra:
        env["SINDRI_CROP_PAD_TALL"] = extra["crop_pad_tall"]
    if "crop_tall_h" in extra:
        env["SINDRI_CROP_TALL_H"] = extra["crop_tall_h"]
    return env


class _Counting:
    """extract._safe_read swallows a reader's exception into an empty read; this
    counts it first, so a broken Paddle cannot pass for one that saw nothing."""
    def __init__(self, reader):
        self.reader, self.errors = reader, 0

    def read_region(self, image):
        try:
            return self.reader.read_region(image)
        except Exception:
            self.errors += 1
            raise


def read_rows(dump, pdf_path, reader, normalize=lambda t: t):
    """({pos: SecondRead}, status) for every scored row (characteristics with a
    target_region; tray rows are never scored). status 'scale_mismatch' when the
    page no longer renders at the dump's scale -- nothing is read then."""
    scale = dump.result.render_scale or dump.scale
    with tempfile.TemporaryDirectory() as tmp:
        render = render_page(pdf_path, dpi=scale * 72.0, out_dir=Path(tmp))
        if abs(render.scale - scale) > _SCALE_TOL * scale:
            return {}, "scale_mismatch"
        with Image.open(render.png_path) as im:
            page = im.convert("RGB")
    env = crop_env(dump.config.extra)
    _, min_h, max_upscale = resolve_crop_knobs(env)
    counting = _Counting(reader)
    out = {}
    for c in dump.result.characteristics:
        if c.target_region is None:
            continue
        box = _clamp(c.target_region, render.width, render.height)
        if box[2] <= box[0] or box[3] <= box[1]:
            out[c.pos] = SecondRead()
            continue
        crop = _prep_crop(page, box, render.width, render.height,
                          pad=crop_pad_for(box[3] - box[1], env=env),
                          min_h=min_h, max_upscale=max_upscale)
        before = counting.errors
        t0 = time.perf_counter()
        text, _, _ = _best_read(counting, crop, _is_vertical(box))
        out[c.pos] = SecondRead(text=normalize(text or ""),
                                seconds=time.perf_counter() - t0,
                                error=counting.errors > before)
    return out, "ok"
