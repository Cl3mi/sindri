# Arm B: Paddle page detection as tray proposals — registration (2026-12-04)

Written before any measurement. Follows arm A / A2 (`2026-12-03-paddle-second-read-*`),
which closed Paddle as a READER of the detector's boxes. This arm asks a different
question: does Paddle's page-level text DETECTION find callouts the VLM detector never
boxed? That is detection recall, the user's larger concern ("still a lot of values
missed"), and it re-runs the September OCR-proposal gate
(`2026-09-25-policy-arms-prediction.md` §4, result §7: tesseract covered 6 of 58
isolated dev misses, NO-GO at ≥ 12) with a stronger detector.

## 1. Why proposals would go to the TRAY

Proposals would never ship as balloons. They would be suggestions (violet, never
exported unconfirmed, `2026-10-07-suggestion-tray-design.md`), so **delivered precision
is unchanged by construction**: the client's first priority cannot be hurt by this arm.
The price is reviewer attention, i.e. tray noise. That is why the gate has a coverage
side and a noise side.

## 2. The check (CPU, no GPU, counts only)

`score --proposal-check --proposal-source {tesseract,paddle} --proposal-out <digest>`,
kind `proposal-check-digest`, run with `--reapply-policy` (today's flags, drops and tray).
For each scored document:

1. Render the ORIGINAL at the dump's scale. Refuse `scale_mismatch` / `page_mismatch`
   (second_read's rule).
2. Mask the CV-found marks legend and title block, as `extract()` does before detection.
3. Propose text lines with the source, in two passes (the page, then the page rotated
   90°, mapped back), and dedupe. Paddle runs on overlapping tiles (it downsizes a whole
   page). Tesseract runs `--psm 11` on the whole page, as in September.
4. Keep dimension-shaped lines with the September filter, unchanged, for BOTH sources:
   a digit; ≤ 24 chars; no digit run > 6; short side 12–120 px. Same filter, so the
   DETECTOR is the only variable.
5. Drop any proposal touching (8 px margin) a box the pipeline already has, either a
   characteristic or a tray suggestion: those values are already in front of the
   reviewer.
6. Count, with geometry exactly as `score.py`'s miss diagnosis (centre distance /
   page diagonal ≤ `max_geo_frac`):
   - `isolated`, `isolated_covered`: isolated misses with a proposal in the gate;
   - `contended`, `contended_covered` (diagnostic);
   - `isolated_near_tray`: isolated misses a TRAY row already sits near (diagnostic;
     those are reachable today);
   - `proposals`, `far_from_gold`, `near_matched_gold`, `near_unmatched_gold`, and
     `far_per_doc` (mean).
   - The identity gate: the per-document isolated set must equal `DocScore.missed_isolated`
     (raises otherwise).

## 3. Split, runs and gate

Selection on **train only** (`r3-trainpredict`, the dumps arms A/A2 used, scoped,
`--reapply-policy`), both sources. Dev and test stay unseen. They are spent only by a
later, separately registered tray-pricing arm, and only on GO.

* **Gates:** `scale_mismatch == page_mismatch == 0`; the identity gate holds;
  `docs` equals the scored documents.
* **GO iff** Paddle's `isolated_covered >= 0.20 × isolated` on train. 20% is
  September's bar (12 of 58).
* **Noise:** if `far_per_doc > 20`, GO becomes **GO-WITH-FILTER**: the next arm must
  register a gold-free filter on train, priced on far proposals, before any tray
  pricing. September's tesseract ran at ~17 far per dev document.
* **Mechanism, stated so it can be wrong:** Paddle's DB detector finds text tesseract's
  layout analysis misses on line art (small, rotated, crowded callouts). Expect Paddle
  coverage of **20–40%** of train isolated misses, tesseract **≤ 12%** (dev was 10%),
  and Paddle `far_from_gold` large (hundreds), since drawings are full of numbers the
  client does not balloon. If Paddle and tesseract cover about the same, the misses are
  missed for reasons both detectors share, and the September conclusion
  (isolated misses = a detector-WEIGHTS problem) extends to Paddle.
* **NO-GO:** record the numbers in CLAUDE.md §3, keep the check (it prices any future
  proposer), and ship nothing.

## 4. Caveats

DERIVED from stored boxes and a local rasterisation (PyMuPDF 1.24.14), as arm A.
"Covered" is an upper bound on recovery: a covered miss still has to be read correctly
and confirmed by the reviewer. The VLM notes locator is not re-run, so notes areas
are not masked: `far_from_gold` is an upper bound.
