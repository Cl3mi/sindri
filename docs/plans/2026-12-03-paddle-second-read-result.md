# Paddle as a second reader (arm A) — result (2026-12-03)

Registration: `2026-12-03-paddle-second-read-registration.md` (amendments 1-3 and the
consolidated gate, all before any measurement). Tool: `score --second-read-check`
(`app/eval/second_read.py`). Run by the operator (`feedback/paddle/second_read.sh`,
`.venv-paddle`, CPU) on train `r3-trainpredict`, dev `r6-d1`, test `r5-controltest`,
scoped, `--reapply-policy`. Digests: `docs/eval/paddle-sr-{train,dev,test}.json`.
DERIVED (stored boxes, re-read offline; PyMuPDF 1.24.14 locally).

## 1. Gate: passes on every split

| | train | dev | test |
|---|---|---|---|
| `identical == n_pairs` | 774 = 774 | 207 = 207 | 165 = 165 |
| `phantom_identical == n_phantoms` | 449 = 449 | 258 = 258 | 110 = 110 |
| scale / page mismatch, no_drawing, not_read, paddle_error, degenerate, duplicate_pos | all 0 | all 0 | all 0 |
| `use3:base_reconciles` | true | true | true |
| backend / normalizer | PaddleBackend / scan_text | same | same |

## 2. The reads: Paddle is worse than the VLM on our boxes

Fully right (all four fields equal gold) over matched pairs:

| | train | dev | test |
|---|---|---|---|
| VLM right | 370 / 774 (47.8%) | 100 / 207 (48.3%) | 56 / 165 (33.9%) |
| Paddle right | 222 / 774 (28.7%) | 75 / 207 (36.2%) | 41 / 165 (24.8%) |
| VLM wrong, Paddle right | 7 | 1 | 3 |
| VLM right, Paddle wrong | 155 | 26 | 18 |
| Paddle read empty | 31 | 6 | 7 |

Median 0.26-0.35 s per read (p95 1.2-1.6 s), CPU.

## 3. Against the registered rules

* **Use 1 (pre-fill flagged rows): REJECTED.** Train fix 7, break 75 (rule: fix >= 10 and
  fix >= 2 x break). Dev 1 / 19, test 3 / 12 — it would break about ten correct
  flagged values for each one it fixes.
* **Use 2 (suggest only): reported, worthless.** One-click fixes on flagged-wrong rows:
  train 7 of 398 (1.8%), dev 1 of 101, test 3 of 108; disagreement noise on
  flagged-right rows: train 89 of 198 (45%).
* **Use 3 (disagreement flag): REJECTED on train.** Auto-accept precision 0.966 → 0.979,
  but delivered precision 0.887 → 0.861 (falls) and rate 0.1425 → 0.0771 (−0.065, rule
  −0.02): it flags 79 correct unflagged values to catch 4 silent errors. Dev would have
  raised delivered precision 0.532 → 0.603 (12 unflagged phantoms flagged) with rate
  −0.0225; test precision 0.958 → 0.944. Not eligible on dev after failing selection.

## 4. Reading (corrected 2026-12-03, after the operator's challenge)

What this measured is **Paddle forced into the VLM's read conditions**, and nothing
broader. An earlier version of this section concluded "box framing holds for a third
reader"; that over-reached. The check differs from how the add/scan tool (where the
operator sees Paddle read correctly "all the time") uses Paddle in four ways:

1. **Padding.** The check pads the detector box by the VLM's tuned pad (6 or 24 px) and
   upscales short crops; the scan tool reads exactly the drawn rectangle. Paddle
   returns EVERY text line in its crop, joined, so padding pulls neighbouring text
   into the read — where the VLM, asked for the centred callout, ignores it. The
   operator confirmed in the frontend that padding is the largest quality loss.
2. **Rotation.** Full staged search in the scan tool, upright / ±90 only here.
3. **Parsing.** The scan tool's `split_count` / `scan_hint` adaptation is absent here,
   so a leading count ("4x Ø5") parses as the nominal.
4. **The bar.** Fully right = all four fields equal gold (incl. general tolerances and
   the characteristic type), not "the value looks right"; it bounds both readers alike.

So the result stands as registered — none of the three uses is shippable with
Paddle under pipeline crops and parsing — but it does not show that Paddle reads
worse than the VLM on these values. **Arm A2** (same registration doc, "Arm A2")
measures Paddle read the way the scan tool reads it, including the operator's
two-pass idea. Paddle stays the manual add/scan tool's reader meanwhile.

Not closed by this: Paddle's PAGE-level text detection as a proposal source for values
the VLM never detected (arm B, the September OCR-proposal gate re-run with a stronger
detector, proposals into the suggestion tray). It is a different question (detection
recall, not read quality) and keeps its own registration.

## 5. Caveats

Derived from stored boxes, not a predict run; the page is rasterised locally (PyMuPDF
1.24.14), so crops equal the GPU container's up to rasteriser anti-aliasing (amendment
3). Absent digest cells mean 0. `timing.n_reads` counts every read row, phantoms
included.
