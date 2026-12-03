# Paddle Arm A2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `score --second-read-check --second-read-variant {pipeline,tight,twopass,lineselect}` measures PaddleOCR read the way the scan tool reads it (spec: "Arm A2" in `docs/plans/2026-12-03-paddle-second-read-registration.md`).

**Architecture:** `PaddleBackend` gains `detect_lines(image)` (per-line boxes/texts/scores from one `predict`). `app/eval/second_read.py`'s `read_rows` takes a `variant`: `pipeline` is arm A unchanged; `tight` reads the box + 3 px with `rotation_read.read_best_rotation`; `twopass` / `lineselect` run `detect_lines` on the padded window, keep the callout's lines, then re-read a tight crop (`twopass`) or join the kept lines' text (`lineselect`). `second_read_report` gains `parse_mode` (`pipeline` | `scan`: `split_count` + kind hint or `scan_hint`), records `variant`, and adds a per-field breakdown. The runner wires the option; the operator script loops variants x splits.

**Tech Stack:** Python, PIL, pytest; fakes for the Paddle engine (no paddle needed for tests).

Conventions (repo): TDD, one task one commit, comments explain why, trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, digest keys never a bare `"upper_tol"`/`"lower_tol"` (namespace them: `field:upper_tol:...` is fine).

---

### Task 0: Pin pass 1's window in the registration (before any measurement)

- [ ] In the "Arm A2" section, variant 2 (`twopass`), replace "runs Paddle's line DETECTION on the arm-A crop (the box with the dump's own pad)" with "runs Paddle's line DETECTION on the WINDOW = the detector box padded by the dump's own pad, clamped to the page and NOT upscaled (so line coordinates map straight back to the page)". Same wording applies to `lineselect` ("pass 1 as in `twopass`").
- [ ] Commit with the plan file: subject "Plan arm A2 and pin the two-pass window".

### Task 1: `PaddleBackend.detect_lines`

**Files:** Modify `app/pipeline/ocr/paddle_backend.py`; Test `tests/test_ocr_paddle.py` (append; reuse its `_Engine` double).

- [ ] **Step 1: failing tests** (append):

```python
def test_detect_lines_returns_each_line_box_text_and_score():
    """Arm A2's two-pass read needs WHERE each line is, not only the joined text."""
    eng = _Engine(["12,5", "+0.1", ""], [0.9, 0.7, 0.5],
                  [[0, 0, 40, 20], [50, 0, 90, 20], [0, 30, 10, 39]])
    lines = PaddleBackend(engine=eng).detect_lines(_img())
    assert lines == [((0, 0, 40, 20), "12,5", 0.9), ((50, 0, 90, 20), "+0.1", 0.7)]


def test_detect_lines_maps_diameter_look_alikes_like_read_region():
    eng = _Engine(["∅5"], [0.9], [[0, 0, 40, 20]])
    assert PaddleBackend(engine=eng).detect_lines(_img())[0][1] == "Ø5"


def test_detect_lines_reraises_a_failing_predict():
    with pytest.raises(RuntimeError):
        PaddleBackend(engine=_Boom()).detect_lines(_img())
```
(`_Boom` exists in the file; check its exception type and match it.)

- [ ] **Step 2:** run `.venv/bin/python -m pytest -q tests/test_ocr_paddle.py` → the 3 new tests FAIL (no attribute `detect_lines`).
- [ ] **Step 3: implement** in `PaddleBackend` (refactor `read_region` to share the predict call; behaviour of `read_region` must not change — its existing tests guard that):

```python
    def _predict(self, image):
        """One engine call: [(box, text, score)] for every non-empty line, the
        text with the diameter look-alikes mapped. Raises like read_region."""
        if self._engine is None:
            self._engine = _build_engine()
        rgb = image.convert("RGB")
        try:
            results = self._engine.predict(np.asarray(rgb))
        except Exception as e:
            print(f"[sindri.ocr] paddle predict FAILED: {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)
            traceback.print_exc()
            raise
        page = results[0] if results else {}
        out = []
        for b, t, s in zip(page.get("rec_boxes", []), page.get("rec_texts", []),
                           page.get("rec_scores", [])):
            t = t.strip()
            if t:
                x0, y0, x1, y1 = (int(v) for v in b)
                out.append(((x0, y0, x1, y1), t.translate(_DIAMETER_SIGNS), float(s)))
        return rgb.size, len(page.get("rec_texts", [])), out

    def detect_lines(self, image):
        """Per-line (box, text, score) in the image's pixel frame: what arm A2's
        two-pass read uses to find the callout's own lines in a padded window."""
        return self._predict(image)[2]
```

and make `read_region` call `_predict` (keep its counts-only stderr line, the debug switch, `_reading_order`, the NaN-safe confidence and the empty case exactly as before).

- [ ] **Step 4:** run `tests/test_ocr_paddle.py` and `tests/test_scan_text.py` → all pass.
- [ ] **Step 5: commit** "Expose Paddle's per-line boxes for a two-pass read".

### Task 2: variants in `read_rows`

**Files:** Modify `app/eval/second_read.py`; Test `tests/eval/test_second_read_rows.py` (append).

Facts: `rotation_read.read_best_rotation(backend, crop) -> RotatedRead(text, confidence, angle)` calls `backend.read_region`; `_Counting` (second_read.py) wraps a reader, normalises text and counts raises; `paddle_backend._reading_order(boxes, texts, scores) -> [(text, score)]`.

- [ ] **Step 1: failing tests.** A stub reader with `read_region` (records crop sizes, returns a fixed text) and `detect_lines` (returns given lines in window coords, records window size):
  - `tight`: a VLM row (no subtype) with box 100x40 → exactly one crop of size (106, 46) (3 px each side, no upscale); CV rows unchanged (inner box, pad 0).
  - `twopass`: dump pad 6; box (200,200,300,240); stub `detect_lines` returns two lines inside the unpadded box (in window coords, window origin = (194,194)) and one line outside it → the second-pass crop equals the union of the two inside lines + 3 px (assert its size), and `read_region` is called on it.
  - `twopass` with no line inside the box → the single nearest line is kept.
  - `twopass` with no lines at all → empty read (`SecondRead(text="")`), not an error.
  - `lineselect`: same lines → text is the kept lines' texts joined in reading order (top-to-bottom, left-to-right), no `read_region` call.
  - a raising `detect_lines` → `error=True`.
  - `variant="pipeline"` → identical to the current behaviour (existing tests already cover it; add one assertion that the default is `pipeline`).
- [ ] **Step 2:** run the file → new tests FAIL.
- [ ] **Step 3: implement.** `read_rows(dump, pdf_path, reader, normalize=..., variant="pipeline")`. For VLM rows only (CV rows keep their existing branch in every variant):

```python
_TIGHT_PAD = 3          # px: "hardly any padding" (operator); also the pass-2 margin

def _keep_lines(lines, box_in_window):
    """Lines whose centre lies inside the unpadded detector box; if none, the one
    nearest its centre (stacked tolerances stay together, a stray neighbour goes)."""
    bx0, by0, bx1, by1 = box_in_window
    centre = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    inside = [l for l in lines if bx0 <= centre(l[0])[0] <= bx1 and by0 <= centre(l[0])[1] <= by1]
    if inside or not lines:
        return inside
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    return [min(lines, key=lambda l: (centre(l[0])[0] - cx) ** 2 + (centre(l[0])[1] - cy) ** 2)]
```

  - `tight`: `crop = page.crop(_clamp((x0-3, y0-3, x1+3, y1+3), W, H))`; `text = read_best_rotation(counting, crop).text`.
  - `twopass` / `lineselect`: `pad = crop_pad_for(h, env=env)`; `window_box = _clamp((x0-pad, y0-pad, x1+pad, y1+pad), W, H)`; `lines = counting.detect_lines(page.crop(window_box))` (add `detect_lines` to `_Counting`: count a raise, then re-raise; normalise each line's text); `kept = _keep_lines(lines, (x0-window_box[0], y0-window_box[1], x1-window_box[0], y1-window_box[1]))`; no kept lines → `SecondRead(text="")`.
    - `lineselect`: `text = " ".join(t for t, _ in _reading_order([l[0] for l in kept], [l[1] for l in kept], [l[2] for l in kept]))`.
    - `twopass`: union of kept boxes → page coords (+ window origin) → `_clamp` with ±3 px → `read_best_rotation(counting, page.crop(...)).text`.
  - Wrap each row's reads in try/except exactly like the existing error counting (a raising `detect_lines` must yield `error=True`, never abort the document).
  - Unknown variant → `ValueError("unknown second-read variant")`.
- [ ] **Step 4:** run `tests/eval/test_second_read_rows.py tests/eval/test_second_read.py` → all pass.
- [ ] **Step 5: commit** "Read rows tight, two-pass or by line selection for arm A2".

### Task 3: scan parse mode, per-field breakdown, variant in the report

**Files:** Modify `app/eval/second_read.py` (`second_read_report`); Test `tests/eval/test_second_read.py` (append).

- [ ] **Step 1: failing tests:**
  - `parse_mode="scan"`: a second read "4x Ø5" on a flagged row whose gold is Diameter 5 and VLM read "4" → counted as a `use1:fix` (the count is split off before parsing); under `parse_mode="pipeline"` the same read is not a fix.
  - `parse_mode="scan"` with a row whose kind gives no hint and the read "⏥ 0.05" (a GD&T symbol the parser knows — pick one from `app/pipeline/parser._GDT_SYMBOLS`) → parsed through the gdt path (`scan_hint`).
  - per-field breakdown keys exist and are correct on a small case: `field:nominal:vlm_right`, `field:nominal:paddle_right`, likewise `field:upper_tol:*`, `field:lower_tol:*`, `field:char_type:*`, counted over matched pairs (char_type only where gold has one, as `_matches_gold` does).
  - `variant` is recorded in the digest (`"variant": "twopass"`), default `"pipeline"`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: implement.** Add params `parse_mode="pipeline"`, `variant="pipeline"`. A helper:

```python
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
```

  Use it for both the pair and the phantom second-read parse (the VLM side is unchanged). Per field, using `normalize.values_equal` / `char_type_equal` exactly as `reparse._matches_gold` does, bump `field:<f>:vlm_right` when the stored row's field equals gold and `field:<f>:paddle_right` when the second read's does (skip empty second reads for the paddle side, count `field:<f>:paddle_empty` instead). Record `out["variant"] = variant`, `out["parse_mode"] = parse_mode`.
- [ ] **Step 4:** run `tests/eval/test_second_read.py tests/eval/test_second_read_rows.py tests/eval/test_reparse.py` → pass.
- [ ] **Step 5: commit** "Parse second reads like the scan tool and break results down by field".

### Task 4: runner option and operator script

**Files:** Modify `app/eval/runner.py`; Test `tests/eval/test_runner_second_read.py` (append); script `feedback/paddle/second_read.sh` in the MAIN checkout (git-ignored, not committed).

- [ ] **Step 1: failing tests:** `--second-read-variant tight` is accepted, and the digest records `"variant": "tight"` and `"parse_mode": "scan"`; `--second-read-variant twopass` with a reader lacking `detect_lines` (the Tesseract default in tests) exits 1 with a fixed sentence naming `--second-read-variant` and no report/digest written; `--second-read-variant` without `--second-read-check` exits 1 (fixed sentence); an unknown value is refused by argparse (`choices`).
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: implement.** `p.add_argument("--second-read-variant", choices=("pipeline", "tight", "twopass", "lineselect"), default="pipeline", help=...)`; add `("second_read_variant", "pipeline")` to `_NOT_WITH_REVIEWER_GRADE`; refuse the variant without the check; in `_resolve_second_reader` (or right after it, before any data loads) refuse `twopass`/`lineselect` when the reader has no `detect_lines`; pass `variant` to `read_rows` and `variant=..., parse_mode=("pipeline" if variant == "pipeline" else "scan")` to `second_read_report`; include the variant in the printed one-line summary. Update `tests/eval/test_runner_reviewer_grade.py`'s refusal list if it enumerates the table.
- [ ] **Step 4:** run `tests/eval/test_runner_second_read.py tests/eval/test_runner_output_exploits.py tests/eval/test_runner_output_hardening.py tests/eval/test_runner_reviewer_grade.py` → pass.
- [ ] **Step 5: commit** "Wire --second-read-variant for arm A2".
- [ ] **Step 6: operator script** (`feedback/paddle/second_read.sh`): loop `for variant in tight twopass lineselect; do for spec in train:... dev:... test:...` with names `paddle-a2-$variant-$split` for both the report and the digest (`--second-read-variant "$variant"`); keep the precondition notes, `.venv-paddle`, `unset SINDRI_PADDLE_DEBUG`; note that this is ~3x arm A's runtime and that train runs first for every variant.
- [ ] **Step 7:** full suite in the checkout: `NO_PROXY=127.0.0.1,localhost .venv/bin/python -m pytest -q -p no:warnings --ignore=tests/test_vlm_verify_region.py` — only the known environment failures may remain.
