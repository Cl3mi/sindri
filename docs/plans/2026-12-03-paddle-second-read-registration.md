# Paddle as a second reader (arm A) — registration (2026-12-03)

Registered BEFORE any measurement. CPU only, on stored dumps; no GPU run, no
product change. Operator decisions (2026-12-03): arm A (second reader) before
arm B (page proposals, re-running the September OCR-proposal gate); measure all
three product uses on the same reads; the PaddleOCR backend is the other
session's (`app/pipeline/ocr/paddle_backend.py`, `OCR_BACKEND=paddle`, used today
only by the scan/add tool), committed by that session before this is built.

## Why

On the 11 re-ballooned drawings 37% of the client's values came out right, 36%
were found but misread, 27% missed (`feedback/reballoon/out/`, counts only). The
operator finds Paddle reads well on rectangles a human draws in the add tool.
The question is whether it also reads well on the boxes OUR detector draws.

**The mechanism this assumes, and the reason it may fail:** the September finding
is that box FRAMING, not the reader, limits read accuracy (hybrid arm:
`field_acc` −0.206 from worse boxes, +0.013 from a better reader on the same
boxes). Paddle reads the same imperfect crops. It differs from the VLM in one
way that can matter: it detects the text lines INSIDE a crop and orders them
(`_reading_order`), so a loose or swallowed-neighbour box may hurt it less. If
that is not enough, every use below comes back near zero, and that is a valid,
cheap answer.

## Method

* Dumps (the shipped boxes per split): train `r3-trainpredict` (selection),
  dev `r6-d1` (the dev control), test `r5-controltest` (the read of every box
  predates D1 but the boxes are the test control's).
* Control = today's post-read code on each dump (`reapply_current_code`: re-parse
  under the dump's conventions, today's flags and drops), scored with today's
  matcher. The gold pairs of that control are HELD FIXED; only the values change
  (the `--reparse-check` discipline).
* Paddle read: for every SCORED row (characteristics with a `target_region`; tray
  suggestions are never scored, so they are only counted) rebuild the read crop
  as `extract.py` does: the page rendered at the dump's own scale (a render whose
  scale differs is skipped and counted, `scale_mismatch`), `_prep_crop` with the
  DUMP's crop knobs from `RunConfig.extra` (absent keys = the frozen baseline
  6 / 40 / 3.0, not today's 24), and `_best_read`'s rotation search for vertical
  boxes. Read with `PaddleBackend`, then `normalize_scan_text` and `parse_value`
  with the row's kind hint and the same conventions the control was parsed with
  (ACTIVE under `--reapply-policy`, else the dump's own).
* **Crop fidelity (amended before any measurement, 2026-12-03):** dumps store the
  tightened detector box, not the box that was read. For VLM-detected rows the
  two are the same box, so the rebuilt crop is exact. For the CV-detected boxed
  callouts the read used a frame-stripped inner box at pad 0, which is not stored;
  their rebuilt crop is an APPROXIMATION (outer box, normal pad). Results are
  therefore also reported by `kind`, and any use that wins only on
  `theoretical`/`gdt` rows is quoted with that caveat. (The approximation clause is superseded by
  Amendment 3 below: those crops ARE reproducible exactly.)
* **Amendment 2 (2026-12-03, before any measurement):** (a) Use 1 and Use 3
  are priced POST-POLICY (after flags and the drop stages). A product
  implementation must apply them after the drop stages, or be re-priced: a
  disagreement flag applied as an ordinary flag rule would pull stage-2 tray
  rows back as flagged balloons, which this check never reads. Use 1's replaced
  value could also change stage-3 drops and the matcher's value bonus; that is
  accepted under the fixed-pairs discipline. (b) The theoretical to note_ref
  relabel is evaluated on the VLM text, not the second read's, so
  theoretical/note rows carry the crop caveat for this reason too. (Since
  Amendment 3 this is a relabel caveat, not a crop caveat: the crops are exact.) (c) The gate
  additionally requires `gate:no_drawing == 0`, `gate:not_read == 0` and
  `use3:base_reconciles` true on every split.
* **Amendment 3 (2026-12-03, before any measurement):** the CV-boxed rows' read
  crop IS reproducible exactly, which withdraws amendment 1's approximation
  caveat. Verified in the code: VLM detections never carry a subtype, so
  `subtype in {gdt, theoretical, note_ref}` only ever comes from CV boxes
  (`note_ref` is the relabelled `theoretical`); `boxes.detect_boxes` always sets
  the inner box to the outer box inset 4 px, falling back to the outer box if
  that is degenerate; CV rows skip ink-tightening, so the stored `target_region`
  is `clamp(outer)`; `extract.py` read them on the inner box with pad 0, and
  `gdt` rows through `read_region_gdt` with no rotation search. `read_rows`
  mirrors this (`gdt`: one upright read of the second reader; the others: the
  rotation search on the inner box), and a test pins the 4 px inset against
  `detect_boxes` itself. Every scored row's crop is therefore rebuilt exactly,
  up to the PDF rasteriser version: the check renders locally and the dump was
  rendered in the GPU container, so the PyMuPDF version is recorded in the
  digest as `rasteriser`. Also: the page's `page_rect` must match the dump's
  (1e-3 pt) or the document is skipped as `page_mismatch`; the second reader's
  text is normalised BEFORE the rotation is chosen; a degenerate box (no area
  once clamped) is counted as `gate:degenerate`, never as an empty read; two
  scored rows sharing a `pos` are counted as `gate:duplicate_pos`. The gate
  additionally requires `gate:degenerate == 0`, `gate:page_mismatch == 0` and
  `gate:duplicate_pos == 0` on every split.
* **Gate (must hold or nothing is quotable):** re-parsing each row's STORED VLM
  text through the same parse path reproduces the control (`identical ==
  n_pairs`, the `--reparse-check` discipline; this validates the PARSE side, not
  the crop, see above). `scale_mismatch` is 0 on every split. No Paddle read
  fails silently: exceptions are counted (`paddle_error`) and must be 0. The
  backend actually used is recorded, and a run that fell back from Paddle to
  Tesseract is refused.
  **Consolidated gate (consolidated 2026-12-03, before any measurement;
  supersedes the scattered lists in amendments 2(c) and 3).** Every condition
  is required on EVERY split (train, dev, test), or nothing from that split is
  quotable: `gate:identical == gate:n_pairs`; `gate:phantom_identical ==
  gate:n_phantoms`; each of `gate:scale_mismatch`, `gate:page_mismatch`,
  `gate:no_drawing`, `gate:not_read`, `gate:paddle_error`, `gate:degenerate`,
  `gate:duplicate_pos` equals 0; `use3:base_reconciles` is true; `backend` ==
  "PaddleBackend" (no fallback); `rasteriser` is recorded (non-empty);
  `normalizer` == "scan_text.normalize_scan_text" (added 2026-12-03, review,
  before any measurement: the runner also refuses to start with Paddle and no
  importable normaliser, so an identity fallback cannot reach a digest).
* Comparison against gold uses the scorer's own field comparisons (nominal, both
  tolerances, char_type); "right" = all four equal.
* Outputs: counts only, per split, by the control's taxonomy bucket
  (flagged_correct, flagged_error, correct, escaped_error, false_detection),
  each as the 2x2 VLM-right / Paddle-right table, plus "Paddle empty", plus CPU
  seconds per row (median, p95). Never a value.

## The three uses and their registered rules

**Use 1 — pre-fill flagged rows.** When a matched row is FLAGGED and Paddle's
parsed value differs from the VLM's and is non-empty, the row takes Paddle's
value (still flagged; the VLM text stays in the Read column). Unflagged rows are
untouched, so delivered and auto-accept precision cannot change.
* `fix` = flagged, VLM wrong, Paddle right. `break` = flagged, VLM right, Paddle wrong.
* KEEP iff on train `fix >= 10` AND `fix >= 2 * break`, THEN on dev and on test
  `fix > break`. Damage counter: `break` (it moved in the hybrid arm, where a
  better reader broke rows; it is responsive).
* Expected (registered): train fix in 10-25% of flagged-wrong rows, break at most
  a third of fix. Below 10% of flagged-wrong rows, Use 1 is not worth an image.

**Use 2 — suggest only.** Paddle's read is shown beside the VLM's, one click to
take it. Nothing changes in scored numbers. REPORTED, no keep rule: the share of
flagged-wrong rows where Paddle is right ("one-click fixes available") and of
flagged-right rows where Paddle disagrees ("noise the reviewer must ignore").

**Use 3 — disagreement flag.** An UNFLAGGED row (matched or a phantom) whose
Paddle read disagrees with the VLM's, or is empty, gets flagged.
* Caught = escaped_error rows flagged; also phantoms (unflagged false detections)
  flagged, which leave the delivered set. Cost = correct unflagged rows flagged.
* KEEP iff on train auto-accept precision does not fall, `delivered_precision`
  does not fall, and the auto-accept rate falls by at most 0.02 (the project's
  standing guards), THEN the same on dev and on test. Silent errors are already
  low (dev 6, test 1), so the expected gain is small; the rate is the counter
  most likely to fail.

## What a result does NOT decide

Shipping any use needs a Paddle build in the GPU image (or Paddle on the host),
priced separately; a predict run on current code confirms it. Arm B (page
proposals into the suggestion tray) is registered separately, after this.
