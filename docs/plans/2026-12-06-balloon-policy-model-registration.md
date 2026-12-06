# Arm C: a ballooning-policy classifier learned from train gold — registration (2026-12-06)

Written before any measurement. Follows two closures that point here:
* The verifier (`2026-10-07-verifier-result.md`): phantoms look like callouts because
  they mostly ARE callouts the client chose not to balloon.
* B-filter (`2026-12-06-proposal-filter-result.md`): no gold-free rule separates
  ballooned from unballooned dimension text.

Both name the same next route: learn the client's ballooning policy from gold. This arm
does that for the rows the pipeline already DELIVERS, where the client's first priority
(precision) is lost. Re-pricing Paddle proposals through the same model is a later,
separate registration, and only if this one keeps.

## 1. Where the room is (today's shipped policy)

| split | run | delivered: correct / silently wrong / false unflagged | delivered precision |
|---|---|---|---|
| train | `r3-trainpredict` reapplied | 172 / 6 / 16 | 0.887 |
| dev | `r6-d1` (measured) | 42 / 6 / **31** | **0.532** |
| test | `r5-controltest` reapplied | 23 / 1 / 0 | 0.958 |

Dev is where the arm can win. On test it can only hold or hurt, so test is a do-no-harm
check.

## 2. The model (fixed now)

* **Rows and label.** Every scored row (characteristics with a box) of every train
  document after `--reapply-policy`, flagged or not. Label 1 = paired with a gold row
  (the client ballooned it), 0 = a false detection.
* **Features.** 25, gold-free, from the row and its page in the dump. No image and no
  re-read, so the model runs wherever a dump exists:
  * one-hot `kind` (dimension, gdt, surface, note, material) and `subtype == theoretical`;
  * one-hot `char_type` (Diameter, Radius, Distance, Angle);
  * has a tolerance; has both tolerances;
  * log(1 + |nominal|); number of decimals in the nominal (capped at 3);
  * raw text length and letter count (capped);
  * a count marker (`scan_text.split_count`); a MIN/MAX word;
  * read confidence (NaN → 0);
  * log box width and height in mm;
  * box centre as a fraction of the page; distance to the nearest page edge;
  * log distance in mm to the nearest other row;
  * the number of OTHER rows on the page with the same nominal (capped at 5);
  * log number of rows on the page.

  The mechanism is in the context features: a client who balloons a repeated
  dimension once, and not the 3rd copy of a value, leaves a trace in the
  same-nominal count and the neighbour distance that no look at one crop can see.
* **Fit.** L2-regularised logistic regression (λ = 1, bias unpenalised) on standardised
  features, by Newton's method, in numpy. No hyper-parameter search.
* **Out-of-fold probabilities.** 5 folds, grouped by DOCUMENT (sorted doc ids
  round-robin), so no drawing is scored by a model that saw it.

## 3. Selection on train (the threshold τ)

From the train out-of-fold probabilities over ALL rows: τ is the LARGEST value in
{0.05, 0.10, …, 0.95} such that:
1. at least 10 rows have p < τ;
2. at least 2/3 of them are false detections.

None → **NO-GO at selection.** The final model is then refit on all train rows and
frozen, with τ, into the digest.

The 2/3 bar is the client's trade stated as a ratio: flag at most one correct value
for every two false balloons caught. It is the same order as phantom stage 2, which
shipped at about 29 correct values per split for large precision gains.

## 4. Use and keep rule (dev, then test; the frozen model, never refit)

**Use:** after the whole shipped policy, an UNFLAGGED characteristic with p < τ is
flagged (`needs_review`, reason "ballooning policy"). A flag hides nothing: the row is
still shown and still a balloon, but it is no longer delivered as checked. Then
re-score.

**Keep iff:**
* **dev:**
  * delivered precision strictly up;
  * matched (auto-accept) precision not down;
  * `escaped_error` not up;
  * correct values flagged ≤ 2 × false balloons flagged.
* **test:**
  * delivered precision not down;
  * `escaped_error` not up;
  * at most 2 correct values flagged (test has 0 false balloons to catch).

The auto-accept rate is reported, not gated: the 2:1 cap is what bounds it.

If kept, shipping is an operator decision. The model then becomes a pipeline flag rule
(`policy_rules`) with its coefficients in the repo. That move is its own commit,
re-confirmed by `--reapply-policy` like every rule before it.

## 5. Expectation, stated so it can be wrong

* Train out-of-fold AUC 0.70–0.78.
* τ around 0.3–0.4.
* Dev: 8–15 of the 31 false balloons flagged, for 4–10 correct values; delivered
  precision 0.53 → 0.58–0.65.
* Test: 0–2 correct values flagged.
* The likely failure is that the dev false balloons are confident, well-formed, unique
  dimensions. Then no gold-free feature reaches them either, the client's policy is not
  visible on the page, and the route is a conversation with the client.

## 6. Data handling

The digest carries feature NAMES, coefficients, feature means and standard deviations,
τ and counts. They are aggregate statistics over many rows, never a value of one row.
They are also what a shipped rule would commit, so the operator sees them before any
shipping decision.
