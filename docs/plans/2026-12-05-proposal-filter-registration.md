# Arm B-filter: a gold-free filter for Paddle proposals — registration (2026-12-05)

Written before any measurement. Follows arm B's GO-WITH-FILTER
(`2026-12-05-paddle-proposals-result.md`): Paddle proposals cover 87 of 204 isolated
train misses (42.6%), but leave 35.3 far-from-gold proposals per drawing against a cap
of 20. Arm B's registration requires a filter registered and selected on train before
any tray pricing.

## 1. Candidate rules (each keeps a proposal when it holds)

All are gold-free. Each uses only the proposal's own line, the drawing, and the
pipeline's own detections.

| rule | keeps a proposal when | mechanism |
|---|---|---|
| `parses` | its text, through `scan_text` (look-alikes, count split, scan hint) and `parse_value`, yields a nominal, AND at most 2 letters remain once the words MIN/MAX are removed (Amendment 1) | notes, table text and part numbers rarely read as a dimension |
| `confident` | the source's line score ≥ 0.90 (Paddle's recognition score; NaN fails) | junk lines on hatching and geometry read with low scores |
| `callout_height` | its text height (short side) is within [0.75, 1.33] × the median height of the dimension-shaped lines Paddle found ON the pipeline's own boxes in the same drawing. Fewer than 3 such lines → the rule keeps everything | dimension text has one height per drawing; title, table and note text often differ |
| `in_view` | its centre lies inside a drawing view from `views.ink_views` (the F1.2 detection, with grid-line barriers, title block cleared) | callouts sit around the part; tables and notes form their own regions |
| `not_boxed` | it is not the content of a single-cell plain rectangle (`boxes.find_plain_rectangles` + `in_plain_rectangle`) | boxed note numbers and table cells. **Expected risk:** gold DOES balloon boxed basic dimensions (D1's plain-rect filter dropped 15 such), so this rule may cost coverage |

## 2. One run, every subset

`score --proposal-check --proposal-source paddle` (one ~9 h CPU run on train,
`r3-trainpredict`, scoped, `--reapply-policy`, as arm B) reports the unfiltered counts
as before, plus, for each of the 31 non-empty subsets of the five rules (a proposal
must pass every rule in the subset): `isolated_covered`, `contended_covered`,
`proposals`, `far_from_gold`, `far_per_doc`, near matched / unmatched gold. It also
reports the selection below.

## 3. Selection rule (train), fixed now

1. **Eligible:** `far_per_doc ≤ 20` AND `isolated_covered ≥ 0.20 × isolated` (arm B's
   coverage bar must still hold after filtering).
2. **Pick** the eligible subset with the most `isolated_covered`. Ties go to lower
   `far_per_doc`, then to fewer rules.
3. **None eligible → NO-GO for tray rows.** Paddle proposals stay a diagnostic. A review
   aid ("possible missed value here") would be its own registration.

**Damage counter:** `isolated_covered` lost to the filter. It responds by construction:
every rule removes proposals, and the unfiltered 87 is the ceiling. **Target:**
`far_per_doc`. The selected subset, unchanged, goes to a tray-pricing arm, registered
separately, which spends dev and then test. A selected subset is not re-tuned after dev
is seen.

## 4. Expectation, stated so it can be wrong

* `parses` alone removes the most far proposals while keeping most coverage. Expect far
  per doc ~20–25 and coverage ~75–80 of 87.
* `in_view` helps on drawings with tables and notes.
* `not_boxed` costs a few covered misses.
* Expect the selected subset to be `parses + in_view` or `parses + callout_height`, at
  far per doc 12–18 with 65–80 isolated covered (32–39%).
* If no subset is eligible, far proposals are mostly real dimension text the client does
  not balloon. That is the verifier's lesson again (`2026-10-07-verifier-result.md`), and
  the tray is the wrong place for them.

## Amendment 1 (2026-12-05, before any measurement)

A probe of `parse_value` on SYNTHETIC strings showed it finds a nominal in nearly any
text with a digit:
* `Blatt 2` → 2, `Rev. 3` → 3, `ISO 1302` → 1302, `DIN ISO 2768-mK` → 2768,
  `SCHNITT B-B 2` → 2.

The proposal filter already requires a digit, so `parses` as first written would remove
almost nothing. It now also requires at most 2 letters left after removing MIN/MAX.
* Kept: `Ø12 +0.1`, `R6 (2x)`, `M8x1.25`, `Ø20 H7`, `0.1 A`.
* Dropped: the words and standards above.

No client data was looked at, and no count had been produced.

Also fixed in the same amendment, while writing the tests: when `ink_views` finds no
view on a drawing, `in_view` keeps every line. It cannot judge there, as
`callout_height` cannot with fewer than 3 calibration lines. Dropping everything
would score a CV failure as a perfect filter.

## 5. Caveats

DERIVED, local rasterisation, as arm B. `in_view` and `not_boxed` use the pipeline's CV
on the masked page, so they match production only as far as the masking does. "Covered"
stays an upper bound on recovery.
