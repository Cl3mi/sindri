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

## 4. Reading

The September finding again, from a new reader: **box framing, not the reader, limits
read accuracy.** The operator's good experience with Paddle is on rectangles a human
draws around exactly one callout; on the detector's boxes (which may clip, swallow a
neighbour, or hold stacked tolerances) Paddle's own line detection does not rescue the
read, and the VLM, which reads the same crops in context, is right 1.3-1.7x as often.
Paddle stays where it works: the manual add/scan tool (`OCR_BACKEND=paddle` there).

Not closed by this: Paddle's PAGE-level text detection as a proposal source for values
the VLM never detected (arm B, the September OCR-proposal gate re-run with a stronger
detector, proposals into the suggestion tray). It is a different question (detection
recall, not read quality) and keeps its own registration.

## 5. Caveats

Derived from stored boxes, not a predict run; the page is rasterised locally (PyMuPDF
1.24.14), so crops equal the GPU container's up to rasteriser anti-aliasing (amendment
3). Absent digest cells mean 0. `timing.n_reads` counts every read row, phantoms
included.
