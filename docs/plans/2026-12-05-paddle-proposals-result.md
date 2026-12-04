# Arm B (Paddle page detection as tray proposals) + the scan-tool rotation fix — result (2026-12-05)

Registration: `2026-12-04-paddle-proposals-registration.md` (committed `a872579`, before
any measurement). Tool: `score --proposal-check` (`app/eval/proposal_check.py`). Run by
the operator (`feedback/paddle/arm_b.sh`, CPU) on train `r3-trainpredict`, scoped,
`--reapply-policy`, 49 documents. Digests: `docs/eval/paddle-b-{paddle,tesseract}-train.json`,
`paddle-a-orient-train.json`, `paddle-a2-tightrot-train.json`. DERIVED (stored boxes,
local rasterisation, PyMuPDF 1.24.14). Dev and test were not touched.

## 1. Arm B: GO-WITH-FILTER

Gates: `scale_mismatch = page_mismatch = no_drawing = 0`, docs 49 = scored, identity
gate held (a drift would have raised).

| train | Paddle | tesseract (control) |
|---|---|---|
| isolated misses with a proposal in the gate | **87 / 204 (42.6%)** | 51 / 204 (25.0%) |
| contended misses covered (diagnostic) | 136 / 187 (72.7%) | 132 / 187 (70.6%) |
| isolated misses a tray row already sits near | 24 | 24 |
| proposals | 2683 | 1056 |
| near unmatched / near matched gold / far | 457 / 496 / 1730 | 216 / 300 / 540 |
| far per document | **35.3** | 11.0 |

* **Coverage gate (≥ 20%): PASSES**, 42.6%.
* **Noise (far per document ≤ 20): FAILS**, 35.3. Per the registration this makes the
  verdict **GO-WITH-FILTER**. The next arm must register a gold-free filter on train,
  priced on far proposals, before any tray pricing. Dev and test stay unseen.
* **The expectations, scored honestly:**
  * Paddle 20–40%: it came in just above, at 42.6%.
  * Tesseract ≤ 12%: WRONG. It covers 25.0% on train, against 10% (6 of 58) on dev in
    September. So September's NO-GO was partly a property of the dev split, or of
    today's dumps; this check cannot tell which.
* **The mechanism held:** Paddle covers 36 more isolated misses than tesseract with
  the same filter. Contended coverage is nearly equal (73% vs 71%), so the extra
  coverage is on callouts tesseract does not find at all. That is what a stronger
  detector should buy.

What "covered" means: an upper bound on recovery. A proposal's centre lies in the match
gate of a miss. It does not say the proposal's text is that value, nor that a read of
it would be right.

## 2. The scan-tool rotation fix (`69b39cf`): vertical reads nearly triple

The A2 `tight` read was re-run with the new order: a tall rectangle reads ±90 first,
upright as the fallback. Same pairs, same crop, same parse; only the order changed.

| train, Paddle fully right | vertical (294) | horizontal (480) | total |
|---|---|---|---|
| VLM | 170 (58%) | 200 (42%) | 370 |
| arm A (padded crop, forced ±90, pipeline parse) | 109 (37%) | 113 (24%) | 222 |
| A2 `tight`, old order (upright first) | 36 (12%) | 112 (23%) | 148 |
| A2 `tight`, **new order** | **96 (33%)** | 112 (23%) | 208 |

* **Horizontal is bit-identical** (112, Use 1 fix/break 2/13 both). The change reached
  only tall rectangles, as designed.
* Vertical 36 → 96. Use 1 breaks fell 143 → 85, and every one of those 58 removed breaks
  was vertical.
* Still below arm A's vertical 109 and far below the VLM's 170. The second read stays
  rejected (Use 1 5/85, Use 3 rate −0.067). The fix is a scan-tool improvement, not a
  pipeline arm.
* Arm A's orientation split, now measured: horizontal 113 (24%), the same as every A2
  variant. On horizontal callouts, framing and parsing changed nothing for Paddle. Its
  gap to the VLM there is the reader itself, mostly stacked tolerances.

## 3. What next (not registered yet)

A gold-free proposal filter, selected on train. Its damage counter is `isolated_covered`
lost; its target is far-from-gold per document. Candidates that need no GPU:
* the proposal must parse as a dimension (a nominal from Paddle's own line text,
  through `scan_text` + `parse_value`);
* not inside a table grid (the F1.2 grid-line barriers / `find_plain_rectangles`);
* a text height consistent with the drawing's detected callouts.

The verifier is NOT a candidate. A yes/no VLM question was closed on phantoms
(`2026-10-07-verifier-result.md`) because callout-like text that the client does not
balloon looks like a callout.
