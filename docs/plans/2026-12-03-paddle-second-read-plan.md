# Paddle Second-Read Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `score --second-read-check --second-read-out <digest.json>` re-reads every scored row's crop with a second OCR reader (Paddle via `OCR_BACKEND=paddle`) and reports, counts only, what the three registered uses would do (registration: `docs/plans/2026-12-03-paddle-second-read-registration.md`).

**Architecture:** New `app/eval/second_read.py` with two parts: `read_rows` (I/O: render the dump's page at its own scale, rebuild each row's crop with the dump's own crop knobs and `extract._best_read`'s rotation search, read with an injected reader, count exceptions and time) and `second_read_report` (pure: gold pairs held fixed from `score_doc`, the three uses' counts, the gates). `runner._cmd_score` wires it like `--policy-check`. Tests use in-memory dumps/gold and stub readers, so nothing here needs Paddle installed.

**Tech Stack:** Python, pydantic models in `app/eval/models.py` / `app/models.py`, pytest, PIL, PyMuPDF via `render_page`.

**Known constraint:** the PaddleOCR backend (`app/pipeline/ocr/paddle_backend.py`) and `app/pipeline/scan_text.py` are uncommitted work of another session. Nothing here imports them at module level: the runner gets the reader from `get_backend()` and imports `normalize_scan_text` lazily, falling back to identity (recorded in the digest) when it is absent.

---

### Task 0: Commit the registration and this plan

- [ ] `git add docs/plans/2026-12-03-paddle-second-read-registration.md docs/plans/2026-12-03-paddle-second-read-plan.md`
- [ ] `git commit -m "Register the Paddle second-read check (arm A) and plan it"` with a why-body and trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

### Task 1: The pure report (`second_read_report`)

**Files:**
- Create: `app/eval/second_read.py`
- Test: `tests/eval/test_second_read.py`

Facts the code relies on (verified): `score_doc(dump, gold, weights, params) -> DocScore` (`app/eval/score.py:212`); `DocScore.pairs: List[MatchedPair]` with `pred_pos`, `gold_balloon`, `fields_correct`, `flagged`, `taxonomy` (one of `flagged_correct|flagged_error|correct|escaped_error`); `DocScore.false_positions: List[int]` (unmatched prediction `pos`); `DocScore.counts` keys `correct, flagged_correct, flagged_error, escaped_error, missed, false_detection`. `reparse._HINTS`, `reparse._matches_gold(c, gold)`, `reparse._same_parse(a, b)`, `reparse._dump_conventions(dump)` exist (`app/eval/reparse.py:38-75`). `parse_value(raw, hint="", conventions=None)` (`app/pipeline/parser.py:61`).

- [ ] **Step 1: Write the failing tests** (`tests/eval/test_second_read.py`)

```python
"""score --second-read-check, the pure half: what a second reader's text
would do to the three registered uses, gold pairs held fixed
(docs/plans/2026-12-03-paddle-second-read-registration.md)."""
import json

from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                             PredictionDump, ReviewCostWeights, RunConfig)
from app.eval.score import score_doc
from app.eval.second_read import SecondRead, second_read_report
from app.models import Characteristic, ExtractionResult

SCALE = 300 / 72.0
RECT = (0.0, 0.0, 1191.0, 842.0)


def _pt_box(x, y):
    return (SCALE * (x - 15), SCALE * (y - 5), SCALE * (x + 15), SCALE * (y + 5))


def _row(pos, x, y, raw, nominal, flagged, **kw):
    return Characteristic(pos=pos, target_region=_pt_box(x, y), raw_text=raw,
                          nominal=nominal, char_type=kw.pop("char_type", "Distance"),
                          needs_review=flagged, kind="dimension", **kw)


def _case(rows, golds, reads):
    gold = GoldDoc(doc_id="D", pdf="d.pdf", excel="d.xlsx", page_rect=RECT,
                   characteristics=[GoldCharacteristic(balloon=i + 1, position_pt=xy,
                                                       char_type="Distance", nominal=n)
                                    for i, (xy, n) in enumerate(golds)])
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=rows))
    score = score_doc(dump, gold, ReviewCostWeights(), MatchParams())
    return score, second_read_report({"D": dump}, {"D": gold}, [score],
                                     {"D": reads}, {"D": "ok"})


def test_use1_counts_a_fix_on_a_flagged_misread():
    """Flagged row the VLM misread (12 for 21); Paddle reads 21: a fix."""
    score, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                     {1: SecondRead(text="21")})
    assert r["use1:fix"] == 1 and r["use1:break"] == 0


def test_use1_counts_a_break_and_ignores_unflagged_rows():
    rows = [_row(1, 100, 100, "21", "21", True), _row(2, 300, 300, "33", "33", False)]
    score, r = _case(rows, [((100, 100), "21"), ((300, 300), "33")],
                     {1: SecondRead(text="12"), 2: SecondRead(text="99")})
    assert r["use1:fix"] == 0 and r["use1:break"] == 1


def test_use1_skips_an_empty_or_identical_second_read():
    score, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                     {1: SecondRead(text="")})
    assert r["use1:fix"] == r["use1:break"] == 0
    assert r["pairs:paddle_empty"] == 1


def test_use3_flags_disagreeing_unflagged_rows_and_reprices_the_guards():
    """Unflagged: one correct row Paddle agrees with, one correct row it
    contradicts (cost), one escaped error it contradicts (caught), and one
    unflagged phantom it reads as empty (leaves the delivered set)."""
    rows = [_row(1, 100, 100, "21", "21", False), _row(2, 300, 300, "33", "33", False),
            _row(3, 500, 500, "12", "12", False), _row(4, 900, 700, "7", "7", False)]
    golds = [((100, 100), "21"), ((300, 300), "33"), ((500, 500), "45")]
    reads = {1: SecondRead(text="21"), 2: SecondRead(text="38"),
             3: SecondRead(text="45"), 4: SecondRead(text="")}
    score, r = _case(rows, golds, reads)
    assert r["use3:caught_escaped"] == 1
    assert r["use3:cost_correct"] == 1
    assert r["use3:phantoms_flagged"] == 1
    base, after = r["use3:base"], r["use3:after"]
    assert base == {"correct": 2, "escaped": 1, "false_unflagged": 1, "n_gold": 3}
    assert after == {"correct": 1, "escaped": 0, "false_unflagged": 0, "n_gold": 3}


def test_use2_reports_one_click_fixes_and_noise():
    rows = [_row(1, 100, 100, "12", "12", True), _row(2, 300, 300, "33", "33", True)]
    score, r = _case(rows, [((100, 100), "21"), ((300, 300), "33")],
                     {1: SecondRead(text="21"), 2: SecondRead(text="38")})
    assert r["use2:flagged_wrong_paddle_right"] == 1
    assert r["use2:flagged_right_paddle_disagrees"] == 1


def test_gate_parse_identity_errors_and_unread_rows():
    score, r = _case([_row(1, 100, 100, "21", "21", True)], [((100, 100), "21")],
                     {1: SecondRead(text="21", error=True, seconds=0.5)})
    assert r["gate:n_pairs"] == 1 and r["gate:identical"] == 1
    assert r["gate:paddle_error"] == 1 and r["gate:not_read"] == 0
    assert r["gate:scale_mismatch"] == 0


def test_kind_breakdown_and_timing():
    score, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                     {1: SecondRead(text="21", seconds=0.25)})
    assert r["kind:dimension:use1:fix"] == 1
    assert r["timing"]["n_reads"] == 1 and r["timing"]["median_s"] == 0.25


def test_report_is_values_blind():
    """Counts only: no read or gold value may appear in the digest, and no key
    may be a bare field name the pre-commit hook treats as a stored value."""
    score, r = _case([_row(1, 100, 100, "12.345", "12.345", True)], [((100, 100), "98.765")],
                     {1: SecondRead(text="56.789")})
    blob = json.dumps(r)
    for v in ("12.345", "98.765", "56.789"):
        assert v not in blob
    assert '"upper_tol"' not in blob and '"lower_tol"' not in blob
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest -q tests/eval/test_second_read.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'app.eval.second_read'`.

- [ ] **Step 3: Write the pure half of `app/eval/second_read.py`**

```python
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
           "gate:not_read": 0, "gate:scale_mismatch": 0,
           "use1:fix": 0, "use1:break": 0,
           "use2:flagged_wrong_paddle_right": 0, "use2:flagged_right_paddle_disagrees": 0,
           "use3:caught_escaped": 0, "use3:cost_correct": 0, "use3:phantoms_flagged": 0,
           "pairs:paddle_empty": 0}
    base = {"correct": 0, "escaped": 0, "false_unflagged": 0, "n_gold": 0}
    seconds = []
    for score in scores:
        dump, gold = dumps[score.doc_id], golds[score.doc_id]
        if statuses.get(score.doc_id) == "scale_mismatch":
            _bump(out, "gate:scale_mismatch")
            continue
        doc_reads = reads.get(score.doc_id, {})
        names = conventions_for(dump)
        preds = {c.pos: c for c in dump.result.characteristics}
        gold_by_num = {g.balloon: g for g in gold.characteristics}
        counts = score.counts
        base["correct"] += counts.get("correct", 0)
        base["escaped"] += counts.get("escaped_error", 0)
        base["n_gold"] += sum(counts.get(k, 0) for k in (*_TAXA, "missed"))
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
                if differs and not was_right and second_right:
                    _bump(out, "use1:fix"); _bump(out, f"kind:{kind}:use1:fix")
                if differs and was_right and not second_right:
                    _bump(out, "use1:break"); _bump(out, f"kind:{kind}:use1:break")
                if not was_right and second_right:
                    _bump(out, "use2:flagged_wrong_paddle_right")
                if was_right and (empty or differs):
                    _bump(out, "use2:flagged_right_paddle_disagrees")
            elif empty or differs:
                if pair.taxonomy == "escaped_error":
                    _bump(out, "use3:caught_escaped")
                elif pair.taxonomy == "correct":
                    _bump(out, "use3:cost_correct")
        for pos in score.false_positions:
            p = preds.get(pos)
            if p is None or p.needs_review:
                continue
            base["false_unflagged"] += 1
            r = doc_reads.get(pos)
            if r is None:
                continue
            second = parse_value(r.text, hint=_HINTS.get(p.kind or "", ""),
                                 conventions=names)
            if not r.text.strip() or not _same_parse(second, p):
                _bump(out, "use3:phantoms_flagged")
    after = {"correct": base["correct"] - out["use3:cost_correct"],
             "escaped": base["escaped"] - out["use3:caught_escaped"],
             "false_unflagged": base["false_unflagged"] - out["use3:phantoms_flagged"],
             "n_gold": base["n_gold"]}
    out["use3:base"], out["use3:after"] = base, after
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
```

Note: `MatchedPair.flagged` must be checked to exist with that name; if the model calls it differently (read `app/eval/models.py:144-171`), use the real name, and keep the test semantics.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest -q tests/eval/test_second_read.py`
Expected: PASS (8 tests). If `test_use3...` fails on the `base` dict because `score_doc` pairs a phantom with gold by value, move the phantom further away; do not weaken the assertion on the guard arithmetic.

- [ ] **Step 5: Commit** (`app/eval/second_read.py`, `tests/eval/test_second_read.py`; subject "Add the second-read check's pure report").

### Task 2: Rebuilding the crops and reading them (`read_rows`)

**Files:**
- Modify: `app/eval/second_read.py` (append)
- Test: `tests/eval/test_second_read_rows.py`

Facts (verified): `render_page(pdf_path, dpi, out_dir) -> RenderResult(png_path, width, height, scale, page_rect)` (`app/pipeline/render.py:66`, renders sheet 1); in `app/pipeline/extract.py`: `_clamp(box, w, h)`, `_prep_crop(image, box, w, h, pad, min_h=None, max_upscale=None)`, `_is_vertical(box)`, `_best_read(backend, crop, vertical) -> (text, conf, ambiguous)` (calls `backend.read_region` through `_safe_read`, which swallows exceptions), `crop_pad_for(height_px, env=None)`, `resolve_crop_knobs(env=None) -> (pad, min_h, max_upscale)`, `_BASELINE_CROP_KNOBS = (6, 40, 3.0)`; env keys `SINDRI_CROP_PAD`, `SINDRI_CROP_MIN_H`, `SINDRI_CROP_MAX_UPSCALE`, `SINDRI_CROP_PAD_TALL`, `SINDRI_CROP_TALL_H`; `RunConfig.extra` records `crop_pad`, `crop_min_h`, `crop_max_upscale` (all or none) and optionally `crop_pad_tall`, `crop_tall_h`. Sample drawing: `tests/fixtures/sample.pdf` (conftest fixture `sample_pdf`).

- [ ] **Step 1: Write the failing tests** (`tests/eval/test_second_read_rows.py`)

```python
"""read_rows: every scored row's crop rebuilt the way extract.py read it, with
the DUMP's crop knobs (a pad-6 dump must not be re-read at today's 24)."""
from app.eval.models import PredictionDump, RunConfig
from app.eval.second_read import crop_env, read_rows
from app.models import Characteristic, ExtractionResult
from app.pipeline.ocr.base import OcrResult

SCALE = 150 / 72.0


class Recorder:
    def __init__(self, text="21", fail=False):
        self.sizes, self.text, self.fail = [], text, fail

    def read_region(self, image):
        self.sizes.append(image.size)
        if self.fail:
            raise RuntimeError("boom")
        return OcrResult(text=self.text, confidence=0.9)


def _dump(rows, extra=None, scale=SCALE):
    return PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=150,
                                                       extra=extra or {}),
                          scale=scale, page_rect=(0, 0, 842, 595),
                          result=ExtractionResult(characteristics=rows, render_scale=scale))


def test_crop_env_uses_the_frozen_baseline_when_the_dump_recorded_nothing():
    assert crop_env({}) == {"SINDRI_CROP_PAD": 6, "SINDRI_CROP_MIN_H": 40,
                            "SINDRI_CROP_MAX_UPSCALE": 3.0}
    env = crop_env({"crop_pad": 24, "crop_min_h": 40, "crop_max_upscale": 3.0,
                    "crop_pad_tall": 48, "crop_tall_h": 120})
    assert env["SINDRI_CROP_PAD"] == 24 and env["SINDRI_CROP_PAD_TALL"] == 48


def test_reads_each_scored_row_with_the_dumps_pad(sample_pdf):
    box = (200.0, 200.0, 300.0, 240.0)       # 100 x 40 px, horizontal
    rows = [Characteristic(pos=1, target_region=box, kind="dimension"),
            Characteristic(pos=2, target_region=None, kind="dimension")]
    rec = Recorder()
    reads, status = read_rows(_dump(rows, extra={}), sample_pdf, rec)
    assert status == "ok" and set(reads) == {1}
    assert reads[1].text == "21" and not reads[1].error
    assert rec.sizes == [(100 + 2 * 6, 40 + 2 * 6)]     # baseline pad 6, not 24


def test_a_vertical_box_is_read_at_both_rotations(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 240.0, 320.0), kind="dimension")]
    rec = Recorder()
    read_rows(_dump(rows, extra={"crop_pad": 24, "crop_min_h": 40, "crop_max_upscale": 3.0}),
              sample_pdf, rec)
    assert len(rec.sizes) == 2


def test_a_raising_reader_is_counted_not_hidden(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    reads, _ = read_rows(_dump(rows), sample_pdf, Recorder(fail=True))
    assert reads[1].error and reads[1].text == ""


def test_a_scale_mismatch_skips_the_document(sample_pdf):
    """The stored boxes are pixels at the dump's scale; a page that no longer
    renders at that scale would compare boxes in the wrong frame."""
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    d = _dump(rows)
    d.result.render_scale = None
    d.scale = 1e9          # an impossible scale: render_page clamps it to its pixel budget
    reads, status = read_rows(d, sample_pdf, Recorder())
    assert status == "scale_mismatch" and reads == {}


def test_normalizer_is_applied(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    reads, _ = read_rows(_dump(rows), sample_pdf, Recorder(text="∅5"),
                         normalize=lambda t: t.replace("∅", "Ø"))
    assert reads[1].text == "Ø5"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest -q tests/eval/test_second_read_rows.py`
Expected: FAIL, `ImportError: cannot import name 'crop_env'`.

- [ ] **Step 3: Append to `app/eval/second_read.py`**

```python
import tempfile
import time
from pathlib import Path

from PIL import Image

# The read must be the pipeline's own: these are the functions extract.py read
# with, imported rather than copied so the check cannot drift from them.
from app.pipeline.extract import (_BASELINE_CROP_KNOBS, _best_read, _clamp,
                                  _is_vertical, _prep_crop, crop_pad_for,
                                  resolve_crop_knobs)
from app.pipeline.render import render_page

# A render at the dump's scale reproduces it to float precision (export_share.py).
_SCALE_TOL = 1e-6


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
```

If `render_page` does not clamp an absurd scale to a different value (so the mismatch test does not trigger), read `app/pipeline/render.py` and choose a dump scale the budget clamps; do not remove the test.

- [ ] **Step 4: Run both test files**

Run: `.venv/bin/python -m pytest -q tests/eval/test_second_read.py tests/eval/test_second_read_rows.py`
Expected: PASS (14 tests).

- [ ] **Step 5: Commit** (subject "Rebuild each row's read crop for the second-read check").

### Task 3: Wire `score --second-read-check` / `--second-read-out`

**Files:**
- Modify: `app/eval/runner.py` (score subparser near `--class-check` ~1531; tables `_NOT_WITH_REVIEWER_GRADE` 694-706, `_SCORE_DIGEST_FLAGS` 722-726, `_SCORE_DIGEST_NEEDS` 728-732; `_cmd_score` after the class-check dispatch ~1221; the `--pdfs` up-front refusal near the review-deck check 977-981)
- Test: `tests/eval/test_runner_second_read.py`; update `tests/eval/test_runner_output_exploits.py` (FLAGS list 205-243 and docstring inventory 28-44), `tests/eval/test_runner_output_hardening.py` (`CLASS_A` 86-111, the pair list in `test_a_digest_flag_without_its_check_is_refused` 519-521), `tests/eval/test_runner_reviewer_grade.py` (refusal parametrize list 243-253)

- [ ] **Step 1: Write the failing runner tests** (`tests/eval/test_runner_second_read.py`), following `tests/eval/test_runner_policy_check.py`'s `_write` / `_score` helpers (read that file first and reuse its patterns):
  - `test_second_read_check_writes_a_counts_only_digest`: build run + gold for doc "D" with one flagged dimension row whose box lies on the sample page, copy `tests/fixtures/sample.pdf` to `<tmp>/pdfs/D` + `.pdf` (build the name by concatenation, as other tests do), run `score ... --pdfs <dir> --second-read-check --second-read-out <tmp>/sr.json` with env `OCR_BACKEND` unset (Tesseract), assert exit 0, the digest's leading `"kind"` is `second-read-check-digest`, `backend == "TesseractBackend"`, and the keys `gate:n_pairs`, `use1:fix`, `use3:guards` exist.
  - `test_the_report_is_unchanged_by_the_check`: the `--out` report bytes with and without `--second-read-check` are identical (the check is read-only, like `--policy-check`).
  - `test_second_read_check_needs_pdfs`: without `--pdfs` it exits 1 with a fixed sentence containing `--second-read-check needs --pdfs`, before loading anything.
  - `test_a_paddle_fallback_is_refused`: monkeypatch `app.pipeline.ocr.get_vlm_fallback_reason` (as imported by the runner helper) to return a string; exit 1 with a fixed sentence containing `fell back`, and no digest written.
- [ ] **Step 2: Run them; expect FAIL (`unrecognized arguments: --second-read-check`).**
- [ ] **Step 3: Implement in `app/eval/runner.py`:**

```python
# score subparser, next to --class-check / --class-out:
    p.add_argument("--second-read-check", action="store_true",
                   help="DIAGNOSTIC: re-read every scored row's crop with the "
                        "OCR_BACKEND reader (arm A: PaddleOCR) and count what the "
                        "three registered uses would do; needs --pdfs; counts only")
    p.add_argument("--second-read-out", default=None,
                   help="write the --second-read-check JSON here (counts only)")
```

Tables: add `("second_read_check", False), ("second_read_out", None)` to `_NOT_WITH_REVIEWER_GRADE`; `("second_read_out", "second-read-check-digest")` to `_SCORE_DIGEST_FLAGS`; `("--second-read-out", "second_read_check", "--second-read-check")` to `_SCORE_DIGEST_NEEDS` at the same index.

Up-front refusal (with the other pre-load checks, before gold/dumps load):

```python
    if getattr(args, "second_read_check", False) and not getattr(args, "pdfs", None):
        print("ERROR: --second-read-check needs --pdfs: it re-reads the drawings.",
              file=sys.stderr)
        return 1
```

Dispatch after the class-check block:

```python
    if getattr(args, "second_read_check", False):
        from app.eval.second_read import read_rows, second_read_report
        from app.eval.reparse import _dump_conventions
        from app.pipeline import conventions as conv
        from app.pipeline.ocr import get_backend, get_vlm_fallback_reason
        reader = get_backend()
        if get_vlm_fallback_reason():
            # A Paddle that failed to load silently becomes Tesseract; measuring
            # that under arm A's name would report Tesseract as Paddle.
            print("ERROR: the OCR backend fell back to another reader; refusing "
                  "to measure it as the requested one.", file=sys.stderr)
            return 1
        try:
            from app.pipeline.scan_text import normalize_scan_text as normalize
            norm_name = "scan_text.normalize_scan_text"
        except ImportError:
            normalize, norm_name = (lambda t: t), "identity"
        drawings = {pth.stem: pth for pth in Path(args.pdfs).glob(_PDF_GLOB)}
        reads, statuses = {}, {}
        for d in doc_ids:
            if d in drawings:
                reads[d], statuses[d] = read_rows(dumps[d], drawings[d], reader, normalize)
            else:
                statuses[d] = "no_drawing"
        conventions_for = ((lambda _d: conv.ACTIVE)
                           if getattr(args, "reapply_policy", False) else _dump_conventions)
        sr = second_read_report(dumps, gold, scores, reads, statuses,
                                conventions_for=conventions_for,
                                backend=type(reader).__name__, normalizer=norm_name)
        if "second_read_out" in digest_targets:
            write_json_digest(digest_targets["second_read_out"],
                              "second-read-check-digest", sr)
        print(f"second-read: pairs={sr['gate:n_pairs']} identical={sr['gate:identical']} "
              f"errors={sr['gate:paddle_error']} use1 fix={sr['use1:fix']} "
              f"break={sr['use1:break']} use3 caught={sr['use3:caught_escaped']} "
              f"cost={sr['use3:cost_correct']}")
```

(`get_vlm_fallback_reason` and `get_backend` are exported by `app/pipeline/ocr/__init__.py`; confirm the exact export name before use. `_PDF_GLOB`, `write_json_digest`, `Path`, `sys` are already in runner.py's scope.)

- [ ] **Step 4: Update the output-hardening tests** so the completeness checks pass:
  - `tests/eval/test_runner_output_hardening.py` `CLASS_A`: add `"second-read-out": (lambda t, r, o: _score_argv(t, r, "policy", "--pdfs", str(_pdfs_dir(t)), "--second-read-check", "--second-read-out", str(o)), "second-read-check-digest")`, with a small helper `_pdfs_dir(tmp_path)` that creates `<tmp>/pdfs/D` + `.pdf` copied from `tests/fixtures/sample.pdf` (reuse the input builder `_score_inputs(tmp_path, "policy")`; check its doc id is "D" and adapt).
  - add `("--second-read-out", "--second-read-check")` to the pair list in `test_a_digest_flag_without_its_check_is_refused`.
  - `tests/eval/test_runner_output_exploits.py`: add `Flag("score--second-read-out", "score", "--second-read-out", "A", _a("second-read-out"), suffix=".json", bad_suffix=".txt")` to `FLAGS` and a line to the docstring inventory.
  - `tests/eval/test_runner_reviewer_grade.py`: add `["--second-read-check"]` to the refusal parametrize list.
- [ ] **Step 5: Run** `.venv/bin/python -m pytest -q tests/eval/test_runner_second_read.py tests/eval/test_runner_output_exploits.py tests/eval/test_runner_output_hardening.py tests/eval/test_runner_reviewer_grade.py tests/eval/test_second_read.py tests/eval/test_second_read_rows.py` — expect PASS.
- [ ] **Step 6: Commit** (subject "Wire score --second-read-check and its counts-only digest").

### Task 4: Operator script and full suite

> **Precondition (2026-12-03, review):** arm A can only run once
> `app/pipeline/ocr/paddle_backend.py` and `app/pipeline/scan_text.py` (another
> session's work) are committed and merged into this branch's base. Without them
> `OCR_BACKEND=paddle` is refused by the runner (backend swap / missing
> normaliser), by design.

**Files:**
- Create: `feedback/paddle/second_read.sh` (git-ignored folder; NOT committed)

- [ ] **Step 1: Write the script**

```bash
#!/usr/bin/env bash
# Arm A, Paddle as a second reader (docs/plans/2026-12-03-paddle-second-read-registration.md).
# Operator runs from the repo root, with Paddle installed in the venv it uses
# (requirements-paddle.txt; check with paddle_check.py first):
#   bash feedback/paddle/second_read.sh
# Train first (selection), then dev and test. CPU only. Counts only, into
# feedback/paddle/out/. Paste the printed "second-read:" lines back.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="${SINDRI_CLIENT_ROOT:-$HOME/sindri-client-data}"
PY="${PY:-.venv/bin/python}"
OUT=feedback/paddle/out
mkdir -p "$OUT"
export OCR_BACKEND=paddle
for spec in train:r3-trainpredict dev:r6-d1 test:r5-controltest; do
  split="${spec%%:*}"; run="${spec#*:}"
  echo "== $split ($run)"
  "$PY" -m app.eval.runner score --run "$ROOT/runs/$run" --split "$split" \
    --max-pages 1 --dpi 300 --exclude-clamped \
    --splits "$ROOT/meta/splits.json" --weights docs/eval/weights.json \
    --gold "$ROOT/gold" --pdfs "$ROOT/corpus/originals" --reapply-policy \
    --name "paddle-sr-$split" --out "$ROOT/reports/paddle-sr-$split.report.json" \
    --second-read-check --second-read-out "$OUT/paddle-sr-$split.json"
done
echo "done: $OUT/"
```

- [ ] **Step 2: Full suite** `NO_PROXY=127.0.0.1,localhost .venv/bin/python -m pytest -q -p no:warnings --ignore=tests/test_vlm_verify_region.py`; only the known environment failures may remain (campaign_deck / review_server 502s, campaign_ops smoke). Report the summary line.
- [ ] **Step 3:** no commit for the script (git-ignored). Report its path.
