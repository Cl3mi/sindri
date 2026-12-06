# Arm C (ballooning-policy classifier) — result (2026-12-06): NO-GO at selection

Registration: `2026-12-06-balloon-policy-model-registration.md` (`16ed32d`, count fix
`2f7602b`, both before code and measurement). Run by the operator
(`feedback/policy/arm_c.sh`) on train `r3-trainpredict`, scoped, `--reapply-policy`.
Digest: `docs/eval/armc-fit-train.json`. DERIVED. **Dev and test were never applied:**
the apply refuses a fit without a threshold, and the script stopped there.

## 1. The fit

* 1223 scored train rows (774 paired with gold, 449 false detections) over 48
  documents. 49 were scored; one has no scored row, so it adds no row.
* Out-of-fold AUC (document-grouped, 5 folds): **0.728**, inside the registered
  0.70–0.78.
* **τ: none.** No threshold on the grid has ≥ 10 rows below it of which ≥ 2/3 are
  false detections. The model ranks rows better than chance, but its low tail is not
  pure enough to flag at the client's 2:1 trade. As registered: **NO-GO at selection.**

## 2. What the model learned (standardised coefficients, largest first)

| feature | coef | reading |
|---|---|---|
| `has_tol` | +0.64 | a read tolerance → ballooned |
| `raw_len` | +0.46 | longer read text → ballooned |
| `log_nn_mm` | +0.32 | isolated → ballooned; crowded → less so |
| `has_both_tol` | −0.24 | (relative to `has_tol`) |
| `n_letters` | −0.21 | more letters → false |
| `kind_dimension` | +0.16 | |
| … `same_nominal` | **−0.04** | a repeated value predicts almost nothing |

**The registered mechanism is refuted.** The bet was that the client's policy shows
in context, a repeated value ballooned once. `same_nominal` carries essentially no
weight; only neighbour distance does, and modestly.

What ranks rows is read QUALITY: tolerance present, text length, letters. The shipped
policy already acts on that: `no_tolerance` flags dimensions read without one, and
drop stages 2–3 remove low-confidence and malformed rows. That is why the AUC is real
but the low tail mixes the policy's leftovers with real values. It is also why train,
with only 16 false balloons delivered unflagged, leaves nothing for this flag to gain.

## 3. Third closure in a row, one finding

* The verifier (2026-10-07): the false balloons look like callouts.
* B-filter (2026-12-06): no gold-free rule separates ballooned from unballooned
  dimension text.
* Arm C (2026-12-06): even a model trained on gold labels, with page context, cannot
  isolate them at the client's trade.

**Which printed dimensions the client balloons is not recoverable from the drawing and
the pipeline's own read.** The remaining routes are outside the model:
1. **Ask the client** for their ballooning rules. B1 turned a stated rule into three
   kept drops in one day.
2. **Make deleting a false balloon cheap in review:** the review loop's Delete, and B2's
   region tool for whole tables or second articles. That is already shipped and can be
   measured in the next campaign's grading.

`score --balloon-model-fit / --balloon-model` stays as the tool to price a richer model
later, e.g. with features from the client's stated rules.
