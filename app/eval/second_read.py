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

from app.eval.normalize import char_type_equal, values_equal
from app.eval.reparse import (_HINTS, _dump_conventions, _matches_gold,
                              _same_parse)
# The read must be the pipeline's own: these are the functions extract.py read
# with, imported rather than copied so the check cannot drift from them.
from app.pipeline.extract import (_BASELINE_CROP_KNOBS, _best_read, _clamp,
                                  _is_vertical, _prep_crop, _safe_read,
                                  crop_pad_for, resolve_crop_clean,
                                  resolve_crop_knobs)
from app.pipeline.ocr.base import OcrResult
# Module scope is safe: paddle_backend imports paddleocr only on the first read.
from app.pipeline.ocr.paddle_backend import _reading_order
from app.pipeline.parser import parse_value
from app.pipeline.render import render_page
from app.pipeline.rotation_read import read_best_rotation

# A render at the dump's scale reproduces it to float precision (export_share.py).
_SCALE_TOL = 1e-6
_PAGE_TOL = 1e-3        # points
# boxes.detect_boxes' frame strip; pinned against detect_boxes itself in the tests.
_CV_INSET = 4
_CV_SUBTYPES = ("gdt", "theoretical", "note_ref")
# Arm A2: `pipeline` is arm A's read, the rest read like the scan tool.
VARIANTS = ("pipeline", "tight", "twopass", "lineselect")
_TIGHT_PAD = 3          # px: "hardly any padding" (operator); also the pass-2 margin


@dataclass
class SecondRead:
    """One row's second read: text already normalised, wall seconds, and
    whether the reader raised (extract._safe_read turns a raise into an empty
    read, so without this a broken reader looks like one that saw nothing)."""
    text: str = ""
    seconds: float = 0.0
    error: bool = False
    # A box with no area once clamped is never read; it is its own count, not an
    # "empty read", or a geometry fault would pass for a reader that saw nothing.
    degenerate: bool = False
    # Earlier scored rows that shared this row's `pos` (kept: the last one).
    duplicates: int = 0
    # A VLM row whose box is vertical (extract._is_vertical). A2's pass 1 runs
    # with textline orientation off, so its results are reported split by this.
    vertical: bool = False


_TAXA = ("flagged_correct", "flagged_error", "correct", "escaped_error")


def _bump(out, key, n=1):
    out[key] = out.get(key, 0) + n


def _parse_second(text, kind, names, parse_mode):
    """Arm A parses like the pipeline; A2 like the scan tool, minus its display
    rule: a count is split off (else "4x Ø5" parses as nominal 4) and a GD&T
    symbol picks the gdt path when the detector kind gives no hint."""
    if parse_mode == "pipeline":
        return parse_value(text, hint=_HINTS.get(kind or "", ""), conventions=names)
    from app.pipeline.scan_text import scan_hint, split_count
    body, _count = split_count(text)
    hint = _HINTS.get(kind or "", "") or scan_hint(body)
    return parse_value(body, hint=hint, conventions=names)


_VALUE_FIELDS = ("nominal", "upper_tol", "lower_tol")


def _field_right(c, gold, f):
    """One field's verdict, exactly as reparse._matches_gold judges it."""
    if f == "char_type":
        return char_type_equal(c.char_type, gold.char_type)
    return values_equal(getattr(c, f), getattr(gold, f))


def second_read_report(dumps: Dict, golds: Dict, scores: List, reads: Dict,
                       statuses: Dict, conventions_for: Callable = _dump_conventions,
                       backend: str = "", normalizer: str = "",
                       rasteriser: str = "", parse_mode: str = "pipeline",
                       variant: str = "pipeline") -> Dict:
    out = {"backend": backend, "normalizer": normalizer, "rasteriser": rasteriser,
           "variant": variant, "parse_mode": parse_mode,
           "gate:n_pairs": 0, "gate:identical": 0, "gate:paddle_error": 0,
           "gate:not_read": 0, "gate:scale_mismatch": 0, "gate:no_drawing": 0,
           "gate:page_mismatch": 0, "gate:degenerate": 0, "gate:duplicate_pos": 0,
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
        if score.false_unflagged is None:
            # A report scored before the field existed has no value to sum; a
            # silent 0 would make the reconciliation lie rather than fail.
            raise ValueError("stale score without false_unflagged: "
                             "re-score before --second-read-check")
        dump, gold = dumps[score.doc_id], golds[score.doc_id]
        # A doc with no read must not dilute the guards: its rows are in no
        # base, so the after-counts compare like with like.
        status = statuses.get(score.doc_id)
        if status in ("scale_mismatch", "page_mismatch", "no_drawing"):
            _bump(out, f"gate:{status}")
            continue
        counted += 1
        out["tray:rows"] += len(dump.result.suggestions)
        doc_reads = reads.get(score.doc_id, {})
        names = conventions_for(dump)
        # Last wins on a shared pos, like score.py's pred_by_pos (which also
        # skips rows without a target_region): pair.fields_correct describes
        # that row, and read_rows reads it.
        preds = {c.pos: c for c in dump.result.characteristics
                 if c.target_region is not None}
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
            if r.degenerate:
                _bump(out, "gate:degenerate")
            out["gate:duplicate_pos"] += r.duplicates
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
            if r.degenerate:
                continue
            empty = not r.text.strip()
            second = _parse_second(r.text, p.kind, names, parse_mode)
            second_right = (not empty) and _matches_gold(second, g)
            differs = (not empty) and not _same_parse(second, p)
            was_right = pair.fields_correct
            kind = p.kind or "unknown"
            if empty:
                _bump(out, "pairs:paddle_empty")
            # Per field, so a variant's gain or loss shows WHICH field moved.
            # Char type is judged only where gold has one, as _matches_gold does.
            for f in (*_VALUE_FIELDS, "char_type"):
                if f == "char_type" and not g.char_type:
                    _bump(out, "field:char_type:gold_none")
                    continue
                if _field_right(p, g, f):
                    _bump(out, f"field:{f}:vlm_right")
                if empty:
                    _bump(out, f"field:{f}:paddle_empty")
                elif _field_right(second, g, f):
                    _bump(out, f"field:{f}:paddle_right")
            # Vertical boxes ran pass 1 with orientation off (registration), so
            # the same counters are repeated under their own prefix.
            orient = "orient:" + ("vertical" if r.vertical else "horizontal") + ":"
            _bump(out, orient + "pairs")
            if was_right:
                _bump(out, orient + "vlm_right")
            if second_right:
                _bump(out, orient + "paddle_right")
            _bump(out, f"{pair.taxonomy}:vlm_{'R' if was_right else 'W'}"
                       f"_paddle_{'R' if second_right else 'W'}")
            if pair.flagged:
                def hit(key):
                    _bump(out, key); _bump(out, f"kind:{kind}:{key}")
                    if key.startswith(("use1:", "use3:")):
                        _bump(out, orient + key)
                # Use 1's registered rule: the PARSED value must differ and be
                # non-empty. Junk text that parses to no nominal would never be
                # applied by the product, so it is no break (Use 2/3 keep the
                # raw semantics: an unparseable read is a disagreement).
                applicable = differs and bool(second.nominal)
                if applicable and not was_right and second_right:
                    hit("use1:fix")
                if applicable and was_right and not second_right:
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
                    _bump(out, orient + key)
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
            if r.degenerate:
                continue
            empty = not r.text.strip()
            agrees = (not empty) and _same_parse(
                _parse_second(r.text, p.kind, names, parse_mode), p)
            _bump(out, "false_detection:" + ("flagged" if flagged else "unflagged")
                  + ":" + ("empty" if empty else "agree" if agrees else "differs"))
            if not flagged and not agrees:
                _bump(out, "use3:phantoms_flagged")
                _bump(out, f"kind:{p.kind or 'unknown'}:use3:phantoms_flagged")
                # Same split as the pair counters, so the orientation columns
                # sum to the unsplit total for every use3 counter.
                _bump(out, "orient:" + ("vertical" if r.vertical else "horizontal")
                      + ":use3:phantoms_flagged")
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
    # Absent = off, which is what every dump without the key was read with.
    if "crop_clean" in extra:
        env["SINDRI_CROP_CLEAN"] = extra["crop_clean"]
    return env


class _Counting:
    """extract._safe_read swallows a reader's exception into an empty read; this
    counts it first, so a broken Paddle cannot pass for one that saw nothing."""
    def __init__(self, reader, normalize=lambda t: t):
        self.reader, self.normalize, self.errors = reader, normalize, 0

    def read_region(self, image):
        try:
            res = self.reader.read_region(image)
        except Exception:
            self.errors += 1
            raise
        # Normalised HERE, before extract._best_read scores the two rotations,
        # so the rotation is picked on the text the report will parse.
        return OcrResult(text=self.normalize(res.text or ""), confidence=res.confidence)

    def detect_lines(self, image):
        """Counted and normalised like read_region, so lineselect's text is
        the same kind of text the report parses for every other variant."""
        try:
            lines = self.reader.detect_lines(image)
        except Exception:
            self.errors += 1
            raise
        return [(box, self.normalize(text or ""), score) for box, text, score in lines]


def rasteriser_version() -> str:
    """The PDF rasteriser the crops were cut with. The crops are exact only up to
    this version (the dump was rendered by the GPU container's), so it is recorded
    in the digest for a later disagreement to be traceable."""
    import fitz
    return f"PyMuPDF {fitz.VersionBind}"


def cv_read_box(box):
    """The crop box extract.py read a CV-detected (boxed) callout on: the stored
    outer box inset by boxes.detect_boxes' 4 px, or the box itself when the inset
    leaves no area. The stored target_region of a CV row is clamp(outer), and
    CV rows skip ink-tightening, so this inverts the pipeline exactly."""
    x0, y0, x1, y1 = box
    inner = (x0 + _CV_INSET, y0 + _CV_INSET, x1 - _CV_INSET, y1 - _CV_INSET)
    return box if inner[2] <= inner[0] or inner[3] <= inner[1] else inner


def _keep_lines(lines, box_in_window):
    """Lines whose centre lies inside the unpadded detector box; if none, the one
    nearest its centre (stacked tolerances stay together, a stray neighbour goes)."""
    bx0, by0, bx1, by1 = box_in_window

    def centre(b):
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    inside = [l for l in lines
              if bx0 <= centre(l[0])[0] <= bx1 and by0 <= centre(l[0])[1] <= by1]
    if inside or not lines:
        return inside
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    return [min(lines, key=lambda l: (centre(l[0])[0] - cx) ** 2
                                     + (centre(l[0])[1] - cy) ** 2)]


def _read_variant(variant, counting, page, box, w, h, env):
    """A VLM row's text under an A2 variant. The crops are clamped and never
    upscaled: the window must map straight back to page pixels (pinned in the
    registration before any measurement), and the scan tool does not upscale.
    Reader raises inside read_best_rotation are swallowed there and counted by
    `counting`; a raising detect_lines is counted and becomes an empty read."""
    x0, y0, x1, y1 = box
    if variant == "tight":
        crop = page.crop(_clamp((x0 - _TIGHT_PAD, y0 - _TIGHT_PAD,
                                 x1 + _TIGHT_PAD, y1 + _TIGHT_PAD), w, h))
        return read_best_rotation(counting, crop).text
    pad = crop_pad_for(y1 - y0, env=env)
    wx0, wy0, wx1, wy1 = _clamp((x0 - pad, y0 - pad, x1 + pad, y1 + pad), w, h)
    try:
        lines = counting.detect_lines(page.crop((wx0, wy0, wx1, wy1)))
    except Exception:
        # Counted by _Counting; the row reads as empty and the document goes on,
        # as a raising read_region does in every other variant.
        return ""
    kept = _keep_lines(lines, (x0 - wx0, y0 - wy0, x1 - wx0, y1 - wy0))
    if not kept:
        return ""
    if variant == "lineselect":
        # Pass 1's own text: tells whether the second read adds anything.
        return " ".join(t for t, _ in _reading_order([l[0] for l in kept],
                                                     [l[1] for l in kept],
                                                     [l[2] for l in kept]))
    ux0 = min(l[0][0] for l in kept) + wx0
    uy0 = min(l[0][1] for l in kept) + wy0
    ux1 = max(l[0][2] for l in kept) + wx0
    uy1 = max(l[0][3] for l in kept) + wy0
    union = _clamp((ux0 - _TIGHT_PAD, uy0 - _TIGHT_PAD,
                    ux1 + _TIGHT_PAD, uy1 + _TIGHT_PAD), w, h)
    if union[2] <= union[0] or union[3] <= union[1]:
        # A line reported off the page clamps to nothing; reading that would
        # raise outside any reader and abort the document, so it reads empty.
        return ""
    return read_best_rotation(counting, page.crop(union)).text


def read_rows(dump, pdf_path, reader, normalize=lambda t: t, variant="pipeline"):
    """({pos: SecondRead}, status) for every scored row (characteristics with a
    target_region; tray rows are never scored). status 'scale_mismatch' when the
    page no longer renders at the dump's scale, 'page_mismatch' when it renders
    at the right scale but a different page rect (both read nothing), else 'ok'.
    A shared pos reads its LAST row, like the scorer's pred_by_pos.

    `variant` (arm A2): `pipeline` is arm A's read, the crop extract.py read;
    `tight`, `twopass` and `lineselect` read VLM rows like the scan tool (the
    registration's "Arm A2"). CV rows keep arm A's inner-box read in every
    variant: their box is already tight."""
    if variant not in VARIANTS:
        raise ValueError("unknown second-read variant")
    scale = dump.result.render_scale or dump.scale
    with tempfile.TemporaryDirectory() as tmp:
        render = render_page(pdf_path, dpi=scale * 72.0, out_dir=Path(tmp))
        if abs(render.scale - scale) > _SCALE_TOL * scale:
            return {}, "scale_mismatch"
        # Same scale on a different page (another sheet, another drawing) would
        # still put every stored pixel box in the wrong place.
        if any(abs(a - b) > _PAGE_TOL for a, b in zip(render.page_rect, dump.page_rect)):
            return {}, "page_mismatch"
        with Image.open(render.png_path) as im:
            page = im.convert("RGB")
    env = crop_env(dump.config.extra)
    _, min_h, max_upscale = resolve_crop_knobs(env)
    clean = resolve_crop_clean(env)
    counting = _Counting(reader, normalize)
    out = {}
    # The scorer's pred_by_pos keeps the LAST row of a shared pos, so that is the
    # row whose read the pairs' fields_correct describes; earlier ones only count.
    last, dups = {}, {}
    for c in dump.result.characteristics:
        if c.target_region is None:
            continue
        if c.pos in last:
            dups[c.pos] = dups.get(c.pos, 0) + 1
        last[c.pos] = c
    for c in last.values():
        box = _clamp(c.target_region, render.width, render.height)
        if box[2] <= box[0] or box[3] <= box[1]:
            out[c.pos] = SecondRead(degenerate=True, duplicates=dups.get(c.pos, 0))
            continue
        # Boxed callouts (CV detections; VLM ones never carry a subtype) were read
        # on the frame-stripped inner box with no pad, and gdt frames upright only.
        cv = c.subtype in _CV_SUBTYPES
        before = counting.errors
        if not cv and variant != "pipeline":
            t0 = time.perf_counter()
            text = _read_variant(variant, counting, page, box,
                                 render.width, render.height, env)
            # twopass times both passes; lineselect pass 1 only (it has no other).
            out[c.pos] = SecondRead(text=text or "", seconds=time.perf_counter() - t0,
                                    error=counting.errors > before,
                                    duplicates=dups.get(c.pos, 0),
                                    vertical=_is_vertical(box))
            continue
        read_box = cv_read_box(box) if cv else box
        crop = _prep_crop(page, read_box, render.width, render.height,
                          pad=0 if cv else crop_pad_for(read_box[3] - read_box[1], env=env),
                          min_h=min_h, max_upscale=max_upscale, clean=clean)
        t0 = time.perf_counter()
        if c.subtype == "gdt":
            text, _ = _safe_read(counting.read_region, crop)
        else:
            text, _, _ = _best_read(counting, crop, _is_vertical(read_box))
        out[c.pos] = SecondRead(text=text or "", seconds=time.perf_counter() - t0,
                                error=counting.errors > before,
                                duplicates=dups.get(c.pos, 0),
                                vertical=(not cv) and _is_vertical(read_box))
    return out, "ok"
