# Experiments

<!-- Append-only. One entry per experiment/eval run. Never edit prior entries. -->

Raw results only. Decision rationale lives in `docs/adr/`, system shape in `ARCHITECTURE.md`,
status in `ROADMAP.md`. Backfilled 2026-11-21 from `docs/plans/*-result.md`, `*-prediction.md`,
`*-registration.md`, the 2026-09-09 handoff and the committed digests in `docs/eval/`. Every figure
below was checked against a digest or the result doc it cites. Where `CLAUDE.md` and a digest
disagreed, the digest won (one case is noted in the 2026-09-15 crop entry).

## How to read this log (read before using any entry)

**A result here is a measurement under named conditions, not a verdict on an idea.** Most entries
say "closed" or "killed". That means *this variant, under these conditions, failed its registered
rule*. It does not mean the direction can never work. Each entry therefore ends with
`Revisit if:`, which names the condition that would change the answer. Before acting on an entry,
check whether that condition still holds today. Several already have changed.

**Tags at the start of each `Config:` line**

- `Era N`: the project state the number was measured in (table below). A number from one era
  is not comparable to a number from another unless the entry says so.
- `dev` / `test` / `train`: which split. Dev is 20 documents unscoped, or 15 under the scope policy.
  Test is 11 scoped documents and deliberately adversarial. Train is 49-60 documents.
- `MEASURED` = a native predict run, then scored. `DERIVED` = CPU re-score of stored dumps
  (`--reapply-policy`, `--policy-check`, `--reparse-check`). Derived numbers were exact every time
  they were later checked natively (r4-control, r5-control, r5-controltest), but they are not runs.
  `DIAGNOSTIC` = no treatment, only a measurement of existing dumps.

**Project state by era, and how it shaped what was tried**

| Era | Dates | State of the project | Effect on experiments |
|---|---|---|---|
| 0 | to 2026-09-02 | 20-doc unscoped dev split. `LOW_CONF` 0.6. A char_type scoring bug existed (174.30 reference). Weights miss 10 > escaped 5 > false 2 > flag 1. Crop pad 6. No policy rules. | Question was "which pipeline knob or prompt reduces review cost". Detection and prompt knobs were tried first because they were cheap. Absolute costs here are one scoring policy behind later eras. |
| 1 | 09-03 to 09-14 | `LOW_CONF` 0.8 (170.05 unscoped reference). Scope policy 2026-09-09: single-sheet, full-resolution drawings only, so 15 dev documents (133.93 reference). Still pad 6. | Question moved to "read quality" (LoRA adapter, serving stacks, model size). All model-swap arms were priced on 15 docs, where significance is weak. |
| 2 | 09-15 to 09-24 | Crop pad 24 shipped (131.87). Test split measured for the first time (165.18). | Question became "what does the reader see". Input-side levers (crop, parser) replaced model-side ones. Test showed dev is optimistic. |
| 3 | 09-25 to 10-06 | Gold-free flag/drop policy shipped by default, then drop stage 2. Controls: `r5-control` dev 117.87, `r5-controltest` test 148.82. Client ranked precision over recall (2026-10-05), which `weights.json` still does not encode. | Question became "what is delivered unflagged, and is it true". Auto-accept precision and delivered precision became the first-class guards, ahead of review cost. Older arms were re-priced under the active rules (the adapter flipped from win to loss). |
| 4 | 10-07 to now | Automated-precision direction closed and written up. Product work is the batch/async review app, the HITL capture, the client review campaign (C1/C2) and its hardening. Pilot `pilot-1` is built but not yet inspected, run or graded. | No pipeline experiment is open. The next measurements come from the client's own review actions, not from gold. |

**Constraints that shaped every experiment** (a future session may be able to relax some of them):

- The client corpus is under NDA, so every result is a counts-only digest. An agent never sees a
  drawing, so diagnoses rest on aggregates and operator review, not on looking at rows.
- Decoding is greedy, so the noise floor is zero and one arm per hypothesis is enough. Any non-zero
  delta is causal. This also means "no repeats" is by design, not an omission.
- GPU time is scarce (two shared H100s, an unreliable host). That is why most arms were first
  priced on CPU from stored dumps, and why later arms were registered before they ran.
- Gold is a strict subset of what the client inspects (they balloon fewer values than they check).
  "Phantom", "false detection" and "missed" all mean "not in gold" or "in gold", not "wrong about
  the drawing". Several closed leads depend on this and could reopen if the client's ballooning
  policy turns out to be learnable or changeable.
- Scope was fixed in 2026-09-09: 24 of 99 corpus drawings are out of scope (oversized or multi-page).
  Nothing here says anything about those.

**Pending, no entry yet:** the pilot campaign grade (`score --reviewer-grade`). Its digest will be
the first measurement of reviewer effort against the client's own actions. Several `Revisit if:`
lines below point at it.

---

## 2026-08-18 — Rung 0 baseline (historical, pre-ROADMAP)
Config: [Era 0 · dev, 20 docs, unscoped · MEASURED] 72B AWQ, two-stage detect then read, pad 6, committed prompts (`prompt_sha256 aa7659f1929184ea`), frame-corrected gold, weights 10/5/2/1. `docs/eval/baseline-summary.json`.
Result: review cost 173.05 (174.30 before the 2026-09-02 char_type scoring fix), recall 0.6457, precision 0.3711, field_acc 0.3799, escaped_rate 0.2600. missed 169 (contended 82 / isolated 74 / unlocated 13), false_detection 522. An older 245.30 in git history measured a coordinate bug, not the model.
Decision: Use as the Era 0 reference only. Every later arm is judged against the control named in its own comparison file, never against this number.
Revisit if: never quote this as current quality. Era 3 controls (r5-control, r5-controltest) replaced it.

## 2026-08-19 — Historical: render budget and matching mode
Config: [Era 0 · dev, 20 docs · MEASURED] (a) pixel budget 80 → 150 MP, un-clamping two sheets to 300 dpi (`render150`). (b) `--assignment max_cardinality` matching instead of greedy.
Result: (a) `render150`: +1.65 cost, ci95 [−0.70, 4.65], not significant; isolated misses 251 → 252, so resolution recovered nothing. Its absolute cost (246.95) comes from the coordinate-bug era. (b) max_cardinality recovered 26 misses by destroying 27 correct pairings. field_acc on matched rows fell 36.4% → 25.4% while review cost fell (168.60), which is why cost alone cannot judge an arm.
Decision: (a) reverted, do not build tiled rendering on the premise that resolution recovers misses. (b) kept only as the `--assignment max_cardinality` diagnostic, never the default.
Revisit if: (a) a different model or serving stack makes a drawing's resolution the binding constraint. (b) not worth revisiting. The greedy default is what the field_acc guard exists to protect.

## 2026-08-21 — Historical: detection knobs (direction run, 4 arms)
Config: [Era 0 · dev, 20 docs · MEASURED] control plus one knob per arm: `tightmerge` (`merge_y_gap` 20 → 8), `nomerge` (`merge_max_lines` 2 → 1), `finetiles` (tile 1024 → 768). Control reproduced the baseline on 20/20 documents at delta 0.0. Scored on the 174.30 scoring. `docs/plans/2026-08-21-direction-run-findings.md`.
Result: tightmerge +0.35 (ci95 [−1.35, 1.9], 2 of 6 weightings, not robust). nomerge +5.60 (significant, 0/6). finetiles +5.00 (ci95 [−1.7, 13.45], 0/6; damage concentrated 12× on render-clamped sheets, `missed_isolated` 16 → 28 there). Break-even is 5.0 false detections per recovered miss. Measured 6.50 and 8.75, above break-even in both directions. Only 8 of 82 contended misses were merge artefacts.
Decision: Committed detection defaults kept as locally optimal on all three knobs. Merge artefacts are not the explanation for contended misses.
Revisit if: detection changes in kind (new detector weights or a different localiser). These knobs were tuned for one detector. The one thing that did move isolated misses later was changing the detector's weights (2026-09-05).

## 2026-08-26 — Historical: read-stage diagnostics (Rung 2 Phase A)
Config: [Era 0 · dev, 20 docs · DIAGNOSTIC] four values-blind aggregates over the 196 matched-but-wrong rows: failing field, failure mode, whether the pair hit the right callout, and read confidence. No GPU.
Result: all four fields fail on about three fifths of wrong rows. 42% of wrong rows are wrong in the entire value. Single-field ceilings: tolerance-only fixes could convert at most 29 rows (about −5.8 cost), char_type-only 23 rows (about −4.6). All 105 escaped errors sit at confidence ≥ 0.8.
Decision: Killed the registered `readtol` prompt arm (it could reach at most 29 of 196 rows). Two arms left: `readcenter` and `detectbox`. Confidence thresholding for silent errors was rejected as saturated.
Revisit if: the confidence signal changes, for example calibrated confidence from a different model. The saturation finding is about this reader's token confidence only.

## 2026-08-27 — Historical: read prompt toward the centre callout (`readcenter`)
Config: [Era 0 · dev, 20 docs · MEASURED] read prompt names the centre callout. Detection unchanged (bit-identical), so it isolates the read prompt.
Result: +0.90 cost (ci95 [−0.50, 2.45]), field_acc −0.0162. Target bucket `misread.misplaced` unchanged at 64 → 64.
Decision: Closed. Rows in that bucket are not an ambiguity about which callout to read.
Revisit if: a failure bucket is found whose cause is callout selection. This one was refuted for that bucket only.

## 2026-08-28 — Historical: detect prompt toward tighter boxes (`detectbox`)
Config: [Era 0 · dev, 20 docs · MEASURED] detect prompt asks for tighter boxes.
Result: first scored −0.25 (4 of 6 weightings). Under the corrected char_type policy: +0.75, ci95 [−5.75, 7.45], 3 of 6 weightings. It destroyed 18 legitimate gdt/theoretical matches by the `score_kinds` mechanism. Its target bucket moved the wrong way (49 → 54).
Decision: Closed. Also settles that suppressing non-dimension detections is the closed `score_kinds` family again.
Revisit if: gold's `dimension` bucket stops including GD&T and surface callouts (`normalize._DIMENSION_WORDS`). The mechanism depends on that scoring choice.

## 2026-09-02 — Historical: char_type scoring fix
Config: [Era 0 · dev, 20 docs · DERIVED] `char_type_kind` matched on word containment while the synonym map matched the whole label, so compound gold labels ("Diameter MIN") were admitted to scoring and judged unequal. Fixed the matcher. Earlier, adding the obvious German synonyms moved nothing (byte-identical re-score).
Result: 174.30 → 173.05 (−1.25). Predicted about −4.6. It corrected 16 of 115 char_type rows, of which only 5 were wrong in char_type alone. Residual: `Diameter→Distance` 11 and `Distance→Diameter` 11, a symmetric confusion over the leading Ø.
Decision: Kept. Do not propose more synonym entries. No arm verdict flipped when all arms were re-scored.
Revisit if: new gold labels arrive in a vocabulary the map has not seen. `char_type_confusion` in the digest is the aggregate to read first.

## 2026-09-03 — Historical: `review.LOW_CONF` 0.6 → 0.8
Config: [Era 0→1 · dev, 20 docs · MEASURED on both quantisations] threshold change only. `r3-awqcontrol`, `r3-nf4control`.
Result: AWQ 173.05 → 170.05 (−3.00), exactly as derived. The 0.6 to 0.8 band was 18 matched pairs, all wrong. NF4 179.80 → 176.40 (−3.40, 17 rows). Recall, n_pred, missed, false_detection and field aggregates bit-identical. A re-run 9.5 h later reproduced it.
Decision: Kept. 170.05 (AWQ) and 176.40 (NF4) are the Era 1 controls.
Revisit if: the confidence distribution changes (a different model or serving stack). A threshold tuned on this reader's confidence does not transfer.

## 2026-09-05 — Later: "Retrain the read adapter after the `render_target` fix; price it under the active rules" (void arm)
Config: [Era 1 · dev, 20 docs · MEASURED] `lora72bnf4`: `read-lora-v1` (r=8, 731 verified pairs, 645 train / 86 validation, best checkpoint epoch 2) on an NF4 base. `resolve_adapter` wrapped the whole model, so detection ran through adapted weights too.
Result: +10.00 vs `r3-nf4control` (186.40 vs 176.40). false_detection 607 → 931, `n_pred` 926 → 1291. The only observed movement of isolated misses: 75 → 43.
Decision: Void, because it never tested the read stage alone. Fixed scoping so `detect_regions` generates inside `_base_weights()`.
Revisit if: a detection-scoped adapter is trained on real box targets. Gold has balloon positions, not callout boxes, so box targets would have to be synthesised from `tighten_to_ink`. That is the blocker, not compute. The 75 → 43 movement is the one evidence that detector weights can move isolated misses.

## 2026-09-07 — Later: "Retrain the read adapter after the `render_target` fix; price it under the active rules"
Config: [Era 1 · dev, 20 docs · MEASURED] `r3-loraread`: adapter scoped to the read pass, NF4 base, vs matched control `r3-nf4control` (176.40). `docs/plans/2026-09-07-rung3-loraread-result.md`.
Result: 172.00 (−4.40, ci95 [−7.9, −1.2], 6 of 6 weightings). field_acc 0.3730 → 0.4119, escaped_rate 0.2579 → 0.2096, escaped_error 123 → 100. Cost reconciles: 10(+1) + 5(−23) + 2(+1) + 1(+15) = −88, over 20 docs. The win is 23 silent errors converted for 15 extra flags. Detection identical (`n_pred` 926). `dropped_tolerances` 95 → 33 but `wrong:*_tol` +88 (it learned to always emit a tolerance-shaped output, because `render_target` renders `+x -y` whenever gold has one). Still +1.95 worse than the 170.05 production serves.
Decision: First win of the campaign, but not shippable alone. It later reversed under the shipped policy (2026-10-05).
Revisit if: `render_target` is fixed so a target never renders a tolerance the drawing does not print, and the retrained adapter is priced under the active flag rules with `escaped_error` as the damage counter. This is still an open Later item.

## 2026-09-08 — Later: "Retrain the read adapter after the `render_target` fix; price it under the active rules" (serving)
Config: [Era 1 · dev, 20 docs · MEASURED] two serving questions. (a) `lora72bawq`: attach the adapter to the AWQ base. (b) vLLM native LoRA (route B) with and without the adapter. `docs/plans/2026-09-08-deployment-routes.md`, `docs/eval/vllm*`.
Result: (a) PEFT refused at load: autoawq replaces q/k/v/o_proj with `WQLinear_GEMM`, which PEFT cannot inject into. The later `device_map ... CPU or disk` errors are downstream of a leaked 40 GB, not a separate fault. (b) vLLM control 178.70 (+8.65 vs 170.05 AWQ, ci95 [−1.95, 20.65], not significant). vLLM + adapter 174.05, −4.65 vs its control (ci95 [−9.6, −0.45]). So the adapter gain replicated on a second stack; the serving stack costs more than the gain.
Decision: (a) an impossibility, not a loss. Routes left were NF4 serving, merge-and-requantise, or vLLM. Neither route moves ballooning at all. The adapter was scoped away from detection.
Revisit if: the base weights or serving stack change. The merge route (`merge_lora.py`, `loramerged` / `mergedcontrol`) was built but never run, and is marked do-not-run after 2026-10-05. A merged checkpoint cannot keep read/detect scoping.

## 2026-09-09 — Later: "Cut detection cost (fewer/cheaper tiles, lower `max_new_tokens`)" (model-size ladder)
Config: [Era 1 · dev, 15 scoped docs · MEASURED] same pipeline, different localising-and-reading model: 32B AWQ and 7B AWQ vs the 72B AWQ production (133.93). `docs/plans/2026-09-09-session-handoff.md` §2.
Result: 32B 172.73 (+38.8), recall 0.7749, field_acc 0.2614, silent-wrong 0.3215, n_pred 890. 7B 180.00, recall 0.2605, n_pred 168, missed 74%. 72B production: recall 0.7170, field_acc 0.4798.
Decision: Smaller models rejected on quality. The 32B finds more rows but delivers far fewer correct ones (see the hybrid, next entry).
Revisit if: a smaller model is evaluated for cost reasons and quality is the secondary question. Detection is about two thirds of per-document cost (10 m 55 s and 23 m 45 s detect-only on two dev docs, against a roughly 16 min full-predict median), so a cheaper detection path would still shorten every run.

## 2026-09-11 — Historical: hybrid detector (32B localises, 72B transcribes)
Config: [Era 1 · dev, 15 scoped docs · MEASURED] `r3-hybrid-scoped`. Registered beforehand in `2026-09-09-hybrid-arm-prediction.md`. `docs/plans/2026-09-11-hybrid-arm-result.md`.
Result: 173.93, +40.00 vs `r3-awqcontrol-scoped` (ci95 [26.07, 56.27], significant, 0 of 6 weightings better). Detection moved as aimed (contended 19 → 10, isolated 58 → 49), but silent errors 71 → 105 and fully-correct values 107 → 66. Holding the reader and changing the boxes: field_acc 0.4798 → 0.2739 (−0.206). Holding the boxes and changing the reader 32B → 72B: +0.013. The registered `field_acc >= 0.40` gate tripped and the arm was still valid, because greedy determinism proves the reads ran on the 72B.
Decision: Detector swap closed. The central finding is that the input to the read (the crop) holds more read quality than the reader does, which redirected the campaign to crop preparation.
Revisit if: the swap is paired with a way to get usable boxes from the cheaper detector. The 32B's extra recall is recall of boxes, not values. Never quote its 0.7749 as an improvement.

## 2026-09-15 — Next: "Turn the test-run findings into a registered improvement plan" (crop pad)
Config: [Era 1→2 · dev, 15 scoped docs · MEASURED] `SINDRI_CROP_PAD` 6 → 24 px. Registered in `2026-09-14-crop-context-arm-prediction.md`. `docs/eval/cropctx-scoped-*`.
Result: 131.87 vs 133.93: −2.07, ci95 [−5.33, +0.47], not significant on cost but better under 6 of 6 weightings. field_acc 0.4798 → 0.5291 (+0.049, larger than the adapter's +0.039). Detection bit-identical. Cost reconciles: 5(−7) + 1(+4) = −31, over 15 docs. Only about 4 of 11 rows that became correct were tolerance-only. The registered mechanism was the smaller half.
Decision: Shipped (`_CROP_PAD` = 24). `active_crop_knobs` compares against a frozen 6/40/3.0 baseline so older dumps stay reproducible.
Revisit if: `CLAUDE.md` calls this a significant win. The digest says robust across weightings but not significant on cost. On test the gain did not carry over (2026-10-06).

## 2026-09-15 — Historical: first measurement of the test split
Config: [Era 2 · test, 11 scoped docs · MEASURED] production configuration at pad 6, never before predicted on test. `r3-awqtest-scoped`. `docs/plans/2026-09-15-test-split-result.md`.
Result: 165.18 vs dev's 133.93. Recall 0.6301 vs 0.7170, field_acc 0.3804 vs 0.4798, missed 37.0% vs 28.3%. `missed_unlocated` 31 of 292 test gold rows vs 11 of 311 on dev. Charging unlocated rows at w=5 gives dev 130.27, test 151.09, gap −31.25 → −20.8. A NaN confidence made one dump write-only on this run (guarded since).
Decision: Quote the product as a range, never the dev number alone. Not a comparison (different documents, no ci95), and the test split is adversarial by construction (6 of 19 predicted documents multi-page, vs 1 of 20 in dev).
Revisit if: a test number is quoted without its split or its 11-document caveat. About a third of the gap is how unlocated gold is priced. What remains is the field_acc fall on unfamiliar layouts.

## 2026-09-16 — Historical: crop pad dose 48
Config: [Era 2 · dev, 15 scoped docs · MEASURED] `cropctx48`, pad 48 vs pad 24. Registered rule: "field_acc up AND misplaced_matches ≤ 46 → take 48".
Result: 132.73 vs 131.87, field_acc 0.5426 vs 0.5291, escaped_rate 0.2154 vs 0.2058. Both registered conditions held and 48 is still the worse setting. `misplaced_matches` never moved (42 at both doses), while the damage landed in the flagged/silent split. Three rows became fully correct and three became escaped between the doses.
Decision: Stay at 24, do not test 96. The rule's counter had to respond to the previous dose to be allowed to decide, and it had not.
Revisit if: the review policy changes what a silent error costs. This curve was measured at the weights and flag rules of Era 2.

## 2026-09-16 — Historical: crop height diagnostic (`_MIN_CROP_H`, `_MAX_UPSCALE`)
Config: [Era 2 · dev, 15 scoped docs · DIAGNOSTIC] `read_accuracy_by_crop_height` over matched rows. No GPU.
Result: only 9 of 223 matched rows (4.0%) sit below `_MIN_CROP_H`. Accuracy falls with height: 0.71 at 28-40 px, 0.59 at 40-80, 0.40 at ≥80 px (126 of 223 rows). The pad-6/24/48 win was almost entirely in the ≥80 band (0.3968 → 0.4724 → 0.4921). Those boxes are clipped, not over-filled.
Decision: The two resolution knobs refuted without a run (they cannot reach 96% of rows, and more pixels is backwards). Registered the height-dependent pad as the one remaining lead.
Revisit if: `tighten_to_ink`'s `pad=3` is treated as untested. It is the same context lever as the crop pad, whose curve is peaked, so it is not a resolution knob.

## 2026-09-17 — Historical: height-dependent crop pad (`r3-tallpad`)
Config: [Era 2 · dev, 15 scoped docs · MEASURED] pad 48 for boxes ≥120 px, 24 elsewhere. Registered in `2026-09-16-tall-pad-arm-prediction.md`.
Result: 132.53 vs 131.87 (+0.67, ci95 [0.0, 1.53]), 0 of 6 weightings better. The `120-200` band moved 0.523 → 0.585 and every other band came back bit-identical. It fixed 6 flagged rows (no saving, since flagged_error and flagged_correct both cost 1) and broke 2 unflagged ones (+5 each).
Decision: Closed. Fixing a read only pays if the row was an escaped error. Before proposing any read-quality change, ask which taxonomy bucket the fixed rows are currently in.
Revisit if: the weights change so that a flagged error costs more than 1, or a flag rule stops flagging those rows. The lesson depends on today's flag/escaped cost ratio.

## 2026-09-17 — Historical: read accuracy by kind
Config: [Era 2 · dev, 15 scoped docs · DIAGNOSTIC] `read_accuracy_by_kind` on the shipped configuration (later extended with `wrong_fields`).
Result: dimension 189 rows at 0.6085, gdt 17 at 0.1765, theoretical 9 / surface 4 / note 4 at 0.0000. The 34 non-dimension rows are 15.2% of matched rows and carry 26 of the 64 escaped errors.
Decision: Routed the next two arms (theoretical parser, gdt review) and the non-dimension flag rule.
Revisit if: read `wrong_fields` before proposing a fix to a kind. A low per-kind accuracy does not say the kind is parser-reachable.

## 2026-09-22 — Historical: theoretical (boxed callout) parser fix
Config: [Era 2 · dev, 15 scoped docs · DERIVED] `parse_value` classifies boxed callouts from their text instead of emitting `THEORETICAL`, which gold's vocabulary does not contain (gold → Theoretical totals exactly 9). Priced with `score --reparse-check` (gate `identical == n_pairs` held 223/223). Commit `874771c`, reverted `89e0375`.
Result: `would_fix 0, would_break 0`. `identical` 223 → 214, exactly the 9 boxed rows. Those rows are wrong in their values too (7 of 9 in all four fields; 86% of their predictions are false detections), so unblocking the char_type comparison exposed them and they stayed wrong.
Decision: Reverted. The commit stays in history because it also made boxed gold rows renderable as training targets, which the bound cannot price (`reparse.py` prices only the prediction path).
Revisit if: an adapter is retrained and needs those targets (cherry-pick the commit). A correctness fix pays only when it is the row's last fault.

## 2026-09-25 — Historical: gdt review and the Ø-zone default
Config: [Era 2→3 · dev, 15 scoped docs · DERIVED] operator reviewed 8 gdt char_type-only rows in the local review app, then a closed-vocabulary probe (`vocab_probe`) cross-checked the answers. Registered table in `2026-09-22-gdt-review.md`. `docs/eval/gdt-review-tally.json`.
Result: the tally said the reader transcribes every symbol (8 of 8) and 4 rows were parser-fixable. The probe withdrew that: the characteristic's symbol is absent from at least 6 of 8 transcriptions (nothing before the value on 3, only the Ø zone sign on 3). What survived: `_gdt_type` defaulted Ø-zone frames to Flatness, which never has a cylindrical zone. Defaulting them to Position (`49f0629`): `would_fix 2, would_break 0`, −0.67 cost on dev (131.87 → 131.20), derived. The registered prediction that 3 rows would come back `scorer_already_matches` was refuted 0 of 3.
Decision: Kept. No profile-symbol parser arm. Raise 2 `gold_disagrees_with_drawing` rows with the client.
Revisit if: the −0.67 is quoted as measured. Cross-check operator answers against a closed-vocabulary probe before acting, and name the known traps (Ø is usually the zone sign, stacked frames carry two characteristics) in review questions.

## 2026-09-25 — Later: "Turn the test-run findings into a registered improvement plan" (policy rules)
Config: [Era 2→3 · train / dev / test · DERIVED, then MEASURED 2026-09-27] gold-free post-read flag and drop rules, each priced on train (select), dev (validate), test (confirm). Registered in `2026-09-25-policy-arms-prediction.md`. `docs/eval/policy-*.json`, `docs/eval/policy-*-joint.json`.
Result: kept `nondim_kind` flag (dev −6.73, test −3.64), `no_tolerance` flag (dev −5.60, test −11.27) and `contained_duplicate` drop (dev −0.80). Joint: dev 131.87 → 118.73 (−13.13, ci95 [−18.0, −8.7], better on 15 of 15 documents and 6 of 6 weightings), test 165.18 → 149.73. Auto-accept precision 0.53 → 0.80 (dev), 0.44 → 0.70 (test). Measured by `r4-control`: reproduced the derived digest to the decimal. Failed: flags `tall_box`, `diameter_sign`, `asymmetric_tol`, `multiline` (never fires), `gdt_guessed` (subset of nondim_kind); drops `empty_read`, `no_digit`, `note_kind`, `theoretical_kind`, `repeated_value_nearby`, `theoretical_no_nominal`. `no_tolerance` was registered as a negative control and refuted: gold carries a tolerance on nearly every row (general tolerance from the title block), so a dimension with none is wrong by construction.
Decision: Shipped by default (ADR 0003). Do not re-propose a kind-drop: it is the closed `score_kinds` family again, measured rule by rule.
Revisit if: a model change fills the field a flag keys on. A flag on an ABSENT field is defeated by any model that fills it, right or wrong (this is exactly what happened to the adapter, 2026-10-05).

## 2026-09-26 — Later: "Cut detection cost (fewer/cheaper tiles, lower `max_new_tokens`)" (OCR proposals)
Config: [Era 3 · dev, 15 scoped docs · DIAGNOSTIC / CPU feasibility gate] tesseract OCR proposals as extra candidates for isolated misses (`score --proposal-check`). Registered GO threshold ≥ 12 of 58 isolated misses. `docs/plans/2026-09-25-policy-arms-result.md` §7, `docs/eval/proposal-check-dev.json`.
Result: an OCR proposal lands in the match gate of only 6 of 58 isolated misses (expected 15-30), against 253 of 385 proposals far from any gold. A perfect verifier would cap at about −3.6 per document.
Decision: Built and reverted. The misses the VLM makes are misses tesseract makes too.
Revisit if: a different detector (weights, not knobs) is available. Isolated misses remain a detector-weights problem.

## 2026-10-05 — Later: "Retrain the read adapter after the `render_target` fix; price it under the active rules" (repricing)
Config: [Era 3 · dev, 15 scoped docs · DERIVED] `score --reapply-policy` on stored dev dumps of the scoped adapter arms (NF4 and vLLM), under the shipped flag/drop rules, pad 6. Registered in `2026-10-05-read-adapter-repricing-prediction.md`.
Result: the adapter's old −3.40 / −2.47 became +3.33 (NF4, ci95 [+0.87, +6.33]) and +4.27 (vLLM, ci95 [+0.73, +8.07]), both significant, 0 of 6 weightings. Auto-accept precision 0.75 → 0.66 (NF4). Mechanism, reconciling exactly: the adapter fills missing tolerances with plausible wrong ones, `no_tolerance` stops firing, and rows go from flagged to silently wrong (flagged_error −20/−23, escaped_error +13/+14). NF4's serving overhead is +0.20 here (was +3.53). The unscoped/merged shape costs +17.20 and `contained_duplicate` absorbs none of its +183 false detections.
Decision: Deploying `read-lora-v1` by any route (NF4, vLLM, merge-and-requantise) closed. Do not run `mergedcontrol` / `loramerged`. The adapter itself is not closed, only this checkpoint.
Revisit if: a retrained adapter whose targets never render a tolerance the drawing does not print. Then price under the active rules with escaped_error as the damage counter. Price every read-stage arm under the active flag rules before believing an older number.

## 2026-10-05 — Historical: fill the ISO 2768 general tolerance from the title block
Config: [Era 3 · train, 49 scoped docs · DERIVED] `score --gentol-check` on `r3-trainpredict`. Registered in `2026-10-05-general-tolerance-registration.md` before any split was touched. `docs/eval/gentol-check-train.json`.
Result: would_fix 12, would_break 63 (break rate 0.84, Wilson upper 0.91). Gate `fix ≥ 4·U·n` and `fix ≥ 20` both failed; also failed with the worst document removed. Of 93 matched rows read without a tolerance, gold holds the ISO-m value on only 17, a different printed tolerance on 45 (0 hold the table magnitude in another shape) and none on 16. Re-scored: +4.90 per doc, 0 of 6 weightings, precision 0.755 → 0.653.
Decision: Killed at the train gate, nothing shipped. Kept as measurement only (`app/eval/general_tolerance.py`); a test forbids any pipeline import. Dev and test were never scored with it.
Revisit if: gold's tolerance convention changes or the client confirms it. The finding is about this gold: missing tolerances are mostly tolerances the drawing prints and the read lost. Dev and test remain unseen for any re-registration.

## 2026-10-06 — Historical: shipped configuration measured on test (`r4-controltest`)
Config: [Era 3 · test, 11 scoped docs · MEASURED] shipped config (pad 24, policy stage 1) on GPU 0, 19 dumps, 0 failures. Registered in `run_gpu_queue.sh` `stage_why`. `docs/eval/r4controltest-scoped-summary.json`.
Result: 149.82 vs derived 149.73 (+0.09, ci95 [−1.55, 1.73], 3 of 6 weightings). Missed 108 exactly as registered, n_pred 354 (IN), auto-accept precision 0.6842 (registered > 0.6986, OUT), rate 0.1781 (IN). Pad 24's dev gain did not carry over: field_acc +0.027, 24 silent errors of 76 auto-accepted.
Decision: Quote the product as dev 118.73 / test 149.82, both measured. `r4-control` and `r4-controltest` were the controls until stage 2 shipped.
Revisit if: pad 24 is credited with a test improvement. It is cost-neutral on test, and field_acc rose on both splits while precision moved the other way.

## 2026-10-06 — Later: "High-confidence phantoms: ask the client what they leave unballooned, or learn that policy from train gold" (drop stage 2)
Config: [Era 3 · train select, dev validate, test confirm · DERIVED, then MEASURED] drop stage 2 candidates, each firing only on a row that would otherwise ship unflagged. Selected on train: `conf_below_099 + material_kind + tight_cluster`. Registered in `2026-10-06-phantom-drops-registration.md`. `docs/eval/drop-check-*.json`, `docs/eval/r5control*`.
Result: delivered precision train 0.577 → 0.888, dev 0.419 → 0.526, test 0.536 → 0.958. Matched-only precision up on all three. Cost of it: auto-accept rate dev 0.225 → 0.132, test 0.178 → 0.079, 29 correct values dropped per split; recall dev 0.717 → 0.666, test 0.630 → 0.569. Dev missed its band: 30 dev phantoms read at ≥ 0.99. Native runs `r5-control` (dev 117.87) and `r5-controltest` (test 148.82) reproduced the derived digests identically on all 37 aggregates.
Decision: Shipped as drop stage 2, with dropped rows going to the suggestion tray (ADR 0009). `r5-control` and `r5-controltest` are the controls for every later arm.
Revisit if: delivered precision is compared against the old matched-only figure. The two answer different questions. Test's 0.958 is on 24 delivered values, so it is thin.

## 2026-10-07 — Historical: parser fix for a positive second tolerance
Config: [Era 3 · train, dev, test · DERIVED] a second signed tolerance keeps its own sign (`parse_value("20 +0,2 +0,1")` returned `lower_tol = "-+0,1"`). `score --reparse-check`. Registered in `2026-10-07-parser-plus-lower-registration.md`, keep rule `would_break == 0` on all splits.
Result: `would_break` 0 on train (880 pairs), dev (207) and test (166). `would_fix` 0 on dev and test, and train's 6 are the earlier Ø-zone fix (those dumps predate it). No matched row in any split carries two "+" tolerances.
Decision: Kept as a pure correctness fix. It moves no current metric. It makes such gold rows renderable as training targets (`targets.render_target` now prints "5 +0,3 +0,1").
Revisit if: the expectation was a measurable gain. It was not, and the registered would_fix range was 0-3.

## 2026-10-07 — Later: "High-confidence phantoms: ask the client what they leave unballooned, or learn that policy from train gold" (VLM verifier)
Config: [Era 3 · train, 221 rows asked · DERIVED from `runner verify`] yes/no VLM verifier ("is the outlined region a callout an inspector would balloon?") on a 3× context crop, applied to rows delivered after stages 1 and 2. Registered in `2026-10-07-verifier-registration.md`. `docs/eval/verifier-check-train.json`, `docs/eval/verifier-profile-train.json`.
Result: control 196 delivered = 174 correct / 6 wrong / 16 phantom. All three thresholds (P(yes) < 0.5, 0.7, 0.9) raise delivered precision slightly and fail the matched-precision-must-not-fall rule: each drops 1-3 correct values and no wrong ones. 191 of 196 delivered values, including 14 of 16 phantoms, get P(yes) ≥ 0.9.
Decision: Closed at train selection, nothing shipped. Dev and test verdicts exist on the GPU host but were never priced, so both splits remain unseen for this question.
Revisit if: the client states or demonstrates what they leave unballooned. The surviving phantoms probably are real dimensions the client chose not to balloon, so no gold-free question about the drawing can see them. A classifier of the client's ballooning policy, learned on train gold, is a different experiment and was not run. The pilot grade may show whether these rows are what reviewers actually delete.

## 2026-11-26 — Now: "Operator: run the client-feedback reader on the four returned drawings, agent validates the tables"
Config: [client feedback round 1 · 4 returned drawings · deterministic, no model] `read_feedback.py` (`app/feedback/`) on the client's marked-up PDFs + feedback workbooks, originals found for all 4 (`red_dropped=0`). Run 1 with the plan's rules; run 2 after six rule fixes from run 1's geometry (`fix/feedback-reader-rules`). Stage-B gate registered in the plan: build the HPC VLM tie-breaker only if any page has > 5 unresolved links or > 10% of remarks sit in unresolved links.
Result: balloons = sheet rows on all 4 (56/27/19/70), 0 check problems both runs. Remarks 9/9/3/7. Run 1: unresolved 7/3/0/0, 3 of 6 "see note on drawing" sheet rows had their PDF remark, 2 neighbours wrongly discarded by small crosses. Run 2: unresolved 4/0/0/1, 6 of 6 rows carry their remark (one as a recorded two-balloon tie), 0 neighbour discards; 2 of 28 remarks (7%) in unresolved links.
Decision: Stage B not built. Reader merged as the tool for later feedback rounds; the 4 tables feed the next brainstorm (turning the feedback into product changes).
Revisit if: a later round's pages exceed the gate, or the operator's on-screen spot-checks contradict a link (each becomes a failing synthetic test first). Open: one remark next to several frames is recorded as a tie, pending the operator's spot-check. Also relevant to the 2026-10-07 verifier entry: the client has now stated several things they never balloon (bracketed dimensions, boxed note numbers, revision markers, view labels, count multipliers).

## 2026-11-27 — Now: "Feedback sub-project A: the client's nominal / O-TOL / U-TOL conventions"
Config: [Era 3 · train, dev, test · DERIVED] six post-read value rules in `app/pipeline/conventions.py` (`angle_type`, `edge_break`, `single_tolerance`, `min_limit`, `max_limit`, `surface_profile`), each priced alone on top of the frozen `BASELINE` through the real post-read pipeline (`score --reparse-check`, pairs held fixed), then `--reapply-policy` under ACTIVE against same-code re-scores of `r5-control` / `r5-controltest`. Registered (and amended before pricing) in `2026-11-27-value-conventions-registration.md`. `docs/eval/conv-*.json`; result doc `2026-11-27-value-conventions-result.md`.
Result: gate exact (train 859/880, dev 207/207, test 166/166); same-code controls reproduce every r5 cost aggregate. `would_break` 0 for every rule on every split; `would_fix` all 35 / 9 / 10, of which `min_limit` 22 / 7 / 10 (it touched 37/11/19 rows against a registered 0-6/0-3/0-3). Damage: `min_limit` unflags 3 / 1 / 1 rows that are wrong, all misreads `no_tolerance` had been catching by accident, and sends 17 / 4 / 11 to the tray. Derived dev 117.87 → 117.67 (−0.20, n.s.), escaped 7 → 7, auto-accept precision 0.854 → 0.863, delivered 0.526 → 0.530. Test 148.82 → 150.73 (+1.91, n.s.), escaped 1 → 2, precision 0.958 → 0.929, delivered 0.958 → 0.897, missing three registered bounds on 24 delivered values. `surface_profile` never fired. General-tolerance standard found in 30/49, 10/15, 4/11 title blocks.
Decision: All six ship (operator, 2026-11-27): the columns now follow the client's stated rules. Follow-up flag arm `limit_filled` registered in `2026-11-27-limit-flag-registration.md` to keep MIN/MAX-filled rows in review. Until it is priced, a MIN/MAX misread can ship silently.
Revisit if: the review campaign shows reviewers correcting MIN/MAX rows, or `limit_filled` fails its keep rule. A predict run on current code also re-chooses the rotation of vertical "MAX" crops, which this derived run cannot reproduce.

## 2026-11-27 — Now: "Feedback sub-project A follow-up: keep MIN/MAX-filled rows in review (`limit_filled`)"
Config: [Era 3 · train, dev, test · DERIVED] flag rule `limit_filled` (a dimension row whose read says MIN/MAX and whose columns are exactly what `min_limit`/`max_limit` write), `--reapply-policy` on the same stored dumps against the shipped conventions (`conv-reapply-{train,dev,test}`). Registered before it was built in `2026-11-27-limit-flag-registration.md`. `docs/eval/limitflag-*`.
Result: escaped_error 11 → 6 / 7 → 6 / 2 → 1. Auto-accept precision 0.944 → 0.966 / 0.863 → 0.875 / 0.929 → 0.958. Delivered precision up on all three. Rate −0.011 / −0.007 / −0.010. Missed −8 / −2 / −4 (the tray rows return). Cost −0.96 / −0.13 / −1.91 (n.s.); better under only 4/6, 3/6, 3/6 weightings. On test it reproduces the r5 control exactly.
Decision: Kept by OPERATOR OVERRIDE. It passed the precision, silent-error and rate clauses, failed the registered "6 of 6 weightings" cost clause, and the client ranks precision first. Do not quote it as passing its rule.
Revisit if: a later flag arm registers a weightings clause. That clause penalises any flag that returns correct rows to review, so register flags on precision, rate and escaped_error instead.

## 2026-11-28 — Now: "Feedback sub-project B1: never-balloon classes as drop stage 3, material_core flag"
Config: [Era 3 · train, dev, test · DERIVED] candidate drops `reference_dim`, `count_multiplier`, `gdt_no_zone`, `theoretical_no_nominal`, `single_letter`, `note_number_list`, `dimension_no_value` and flag `material_core` (`app/pipeline/policy_rules.py`), each priced as stage 3 over a PINNED copy of the shipped policy by `score --class-check` on `r3-trainpredict` / `r4-control` / `r4-controltest` (r5 lost its stage-2 rows before the tray), plus `feedback_class_check.py` against the client's crossed balloons on the four feedback drawings. Registered in `2026-11-28-ballooning-policy-registration.md`; result `2026-11-28-ballooning-policy-result.md`; digests `docs/eval/b1-*.json`.
Result: `reference_dim` fires 0 times (no read is a whole bracketed value; 18/11/0 reads contain a parenthesis). Every other drop fires on FLAGGED rows only, so delivered precision 0.887 / 0.539 / 0.958, matched precision and escaped_error are identical under every arm. Kept drops remove 20 / 10 / 5 flagged false balloons for 12 / 5 / 1 matched balloons sent to the tray. Feedback drawings: all reproduced; every selected rule hit only crossed balloons; `dimension_no_value` would have removed an edge break the client praised. `gdt_no_zone` 2 phantoms vs 3 real and `single_letter` 3 vs 4 on dev. `material_core` returns 2 / 1 / 0 material rows from the tray, flagged.
Decision: Keep `count_multiplier`, `theoretical_no_nominal`, `note_number_list` (stage 3) and `material_core` (flag); reject the rest, every outcome as registered. The real-below-phantoms clause was added after all diagnostics were seen and can only reject. No reference setting is built.
Revisit if: B2's region tool or the review campaign shows reviewers deleting revision letters or GD&T frames with no value (re-price `single_letter` / `gdt_no_zone`), or a read change starts keeping whole bracketed values (`reference_dim`).

## 2026-12-02 — Now: "Feedback round 2 D1: salvage truncated detection lists, cap 2048 (r6)"
Config: [Era 3 · dev, test · MEASURED vs DERIVED] `r6-control` / `r6-controltest` = D1 (`parse_detections_status` salvage + `SINDRI_DETECT_MAX_TOKENS` 2048) plus the plain-rectangle filter (`fa1cb6f`, then default-on), `r6-d1` = D1 alone (dev). Baselines: r5 dumps reapplied under today's code (`r6base-reapply-*`, DERIVED). Scoped. Registered before the run in `2026-12-01-d1-registration.md`; result `2026-12-01-d1-result.md`; digests `docs/eval/r6*`. Three documents first crashed (detector boxes wholly off the page → `PIL.crop`); fixed (`_drop_off_page`) and resumed after a check found 0 degenerate rows in all 59 dumps, so the resumed runs equal full re-runs.
Result: Shipping gate FAILS on dev: missed 106 → 115 (test 127 → 116); escaped 6 → 8 / 1 → 1; delivered precision 0.5385 → 0.5316 / 0.9583 → 0.9600. D1 alone passes: dev missed 106 → 104, escaped 6 → 6, 13 of 15 documents bit-identical, cost −0.67 (n.s.). The filter causes the failure: vs `r6-d1` it removes 63 mostly-flagged false detections and 15 boxed callouts gold balloons (matched note 9 → 2, theoretical 11 → 3), so missed +11, escaped +2, matched precision 0.875 → 0.840. Telemetry: capped 2 / 2, salvaged 4 of 1056 / 2 of 452 tiles: mechanism confirmed but rare; cap still binds on 2 tiles per split. Test: cost −7.27 (6/6, n.s.), almost all from one dense drawing (−84), unattributed by design.
Decision: Ship D1 and the off-page drop; plain-rectangle filter OFF by default (operator, 2026-12-02), kept as an arm behind `SINDRI_DROP_PLAIN_RECTS=1`. Dev control is now `r6-d1` (MEASURED, = the shipped configuration); test has no measured run of the shipped configuration, so test comparisons use `r6base-reapply-test` (DERIVED) until one exists.
Revisit if: a registration targets the boxed rows gold does NOT balloon (re-price the filter on those alone), or `capped` grows on new drawings (a 4096 cap is a separate arm). A predict run on test of the shipped configuration is owed.

## 2026-12-03 — Now: "Arm A: PaddleOCR as a second reader on the detector's boxes"
Config: [Era 3 · train, dev, test · DERIVED] `score --second-read-check` (`app/eval/second_read.py`): every scored row's crop rebuilt exactly as extract.py read it (dump's scale and crop knobs, CV rows on the 4 px inner box at pad 0, gdt upright), re-read with `PaddleBackend` + `scan_text.normalize_scan_text`, parsed like the VLM text, gold pairs held fixed; three uses registered with keep rules before measurement (`2026-12-03-paddle-second-read-registration.md`, amendments 1-3). Train `r3-trainpredict`, dev `r6-d1`, test `r5-controltest`, scoped, `--reapply-policy`. Result `2026-12-03-paddle-second-read-result.md`; digests `docs/eval/paddle-sr-*`.
Result: Gate passes on all splits (identical 774/207/165 of 774/207/165, 0 errors, reconciles). Paddle reads WORSE than the VLM on the detector's boxes: fully right 28.7% vs 47.8% (train), 36.2% vs 48.3% (dev), 24.8% vs 33.9% (test). Use 1 (pre-fill flagged): fix/break 7/75, 1/19, 3/12. Use 2: 7 of 398 flagged-wrong rows fixable, 45% noise on flagged-right rows. Use 3 (disagreement flag), train: precision 0.966 → 0.979 but delivered 0.887 → 0.861 and rate −0.065 (79 correct values flagged to catch 4 silent errors). ~0.3 s per read on CPU.
Decision: All three uses REJECTED as registered. Paddle stays the manual scan/add tool's reader. Corrected the same day: this measured Paddle under the VLM's read conditions (VLM-tuned crop padding, limited rotation, no scan-text adaptation), so it does not show Paddle reads worse than the VLM; padding is the operator's observed main loss (Paddle reads every line in its crop).
Revisit if: arm A2 (tight box / two-pass / line selection, registered in the same doc) reports — it is the direct follow-up — or arm B (Paddle's page-level detection as tray proposals) is registered.

## 2026-12-04 — Now: "Arm A2: Paddle read like the scan tool (tight / two-pass / line selection)"
Config: [Era 3 · train, dev, test · DERIVED] `score --second-read-check --second-read-variant {tight,twopass,lineselect}`: VLM rows read on the box ±3 px (tight), on a tight crop around the callout's own lines found by Paddle in the padded window (twopass, the operator's idea), or by those lines' first-pass text (lineselect); `read_best_rotation`; scan-tool parse (split_count, kind hint or scan_hint). Same dumps, gates and keep rules as arm A; one variant to be selected on train. Registered (Arm A2) before measurement; digests `docs/eval/paddle-a2-*`; result §4b of `2026-12-03-paddle-second-read-result.md`.
Result: Gate passes on all nine runs. Train fully right: tight 19.1%, twopass 18.6%, lineselect 15.4% (arm A 28.7%, VLM 47.8%); Use 1 fix/break 5/143, 6/133, 4/149; Use 3 delivered precision falls and rate −0.066 to −0.069 in every variant. Vertical callouts (294 of 774) collapse: Paddle 2-12% vs VLM 58% — `read_best_rotation` stops on a plausible-looking upright misread, where arm A forced ±90. Horizontal only: Paddle ~24% vs VLM 42%; per field the tolerances lose most (upper 294 vs 459, lower 291 vs 454; nominal 365 vs 476).
Decision: A2 REJECTED — no variant passes on train, so none is confirmed (dev/test diagnostic only). Paddle remains the add tool's reader. With tight framing it still does not beat the VLM on the values the VLM gets wrong.
Revisit if: the add tool's vertical-text weakness is fixed (rotate tall rectangles first, as `_best_read` does) and a reader handles stacked tolerances — then a horizontal-and-vertical re-run; or arm B (Paddle page detection as tray proposals) is registered.

## 2026-12-05 — Now: "Scan tool: read a tall rectangle sideways first"
Config: [Era 3 · train · DERIVED] `rotation_read.read_best_rotation` reads ±90 before upright when the rectangle is tall (h > 1.3·w, `extract._is_vertical`'s rule), `69b39cf`. Measured by re-running the A2 `tight` read on `r3-trainpredict` (same pairs, crop and parse; only the order changed). Digest `docs/eval/paddle-a2-tightrot-train.json`; result §2 of `2026-12-05-paddle-proposals-result.md`.
Result: Paddle fully right on vertical callouts 36 → 96 of 294 (12% → 33%); horizontal bit-identical (112 of 480); Use 1 breaks 143 → 85, all 58 removed breaks vertical. Still below arm A's vertical 109 and the VLM's 170. Arm A's own split, now measured: vertical 109, horizontal 113.
Decision: KEPT as a scan-tool fix (add tool's reader). The second read stays rejected (Use 1 5/85).
Revisit if: vertical scans still read badly in the review UI — the remaining gap to arm A's padded ±90 read is the crop, not the order.

## 2026-12-05 — Now: "Arm B: Paddle page detection as tray proposals (CPU feasibility gate)"
Config: [Era 3 · train · DERIVED] `score --proposal-check --proposal-source {paddle,tesseract}`: masked page, two orientations, September's dimension-line filter for both sources, proposals touching a balloon or tray row dropped, coverage with score.py's geometry. Paddle on 1600 px tiles (200 overlap). Registered `2026-12-04-paddle-proposals-registration.md` (GO iff Paddle covers ≥ 20% of train isolated misses; far per doc > 20 → GO-WITH-FILTER). Digests `docs/eval/paddle-b-*-train.json`; result `2026-12-05-paddle-proposals-result.md`.
Result: Paddle covers 87 of 204 isolated misses (42.6%), tesseract 51 (25.0%); contended 73% vs 71%. Far from gold per document: Paddle 35.3 (1730 of 2683 proposals), tesseract 11.0. Registered expectation for tesseract (≤ 12%) was wrong: train is not September's dev (10%).
Decision: GO-WITH-FILTER — coverage passes, noise fails. Next: register a gold-free proposal filter on train (parses as a dimension; not in a table grid; text height like the drawing's callouts), damage counter `isolated_covered` lost, target far per doc ≤ 20. Dev/test unseen until a tray-pricing arm.
Revisit if: a filter cannot bring far per doc under 20 without dropping coverage below 20% — then Paddle proposals are a detection signal for a review aid (e.g. "possible missed value" markers), not tray rows.

## 2026-12-06 — Now: "Arm B-filter: gold-free filters for Paddle proposals"
Config: [Era 3 · train · DERIVED] `score --proposal-check --proposal-source paddle` on `r3-trainpredict`, all 31 subsets of five rules (`parses` with ≤ 2 leftover letters, `confident` ≥ 0.90, `callout_height` within [0.75, 1.33] of the drawing's own callouts, `in_view` via `ink_views`, `not_boxed`). Registered `2026-12-05-proposal-filter-registration.md` (+ two amendments, before measurement): eligible iff far per doc ≤ 20 and isolated covered ≥ 20%. Digest `docs/eval/paddle-bfilter-train.json`; result `2026-12-06-proposal-filter-result.md`.
Result: Unfiltered reproduces arm B exactly (87 of 204, 35.3 far/doc). No subset eligible: best coverage `not_boxed` 86 / 33.2 far; nearest `parses+confident+callout_height+not_boxed` 60 (29.4%) / 20.04 far; only all five gets under 20 (18.5) at 17.6% coverage. Every rule removes covered and far proposals in about equal proportion (~15–25 far per covered miss throughout).
Decision: NO-GO as registered — Paddle proposals do not go to the tray; they stay a diagnostic. Far proposals look like dimension text on every gold-free axis: unballooned dimensions, the verifier's finding from a second direction.
Revisit if: a classifier of the client's ballooning policy is trained on train gold (supervised), or the client states the policy — then re-price the same proposals through it with `score --proposal-check`.

## 2026-12-06 — Now: "Arm C: ballooning-policy classifier learned from train gold"
Config: [Era 3 · train · DERIVED] `score --balloon-model-fit` on `r3-trainpredict` reapplied: 27 gold-free row and page-context features, L2 logistic regression (numpy Newton), document-grouped 5-fold out-of-fold probabilities; τ = largest grid value with ≥ 10 rows below it and ≥ 2/3 of them false. Use: final flag on unflagged rows; keep rule on dev (delivered precision up under the precision guards) and test (do no harm). Registered `2026-12-06-balloon-policy-model-registration.md`; digest `docs/eval/armc-fit-train.json`; result `2026-12-06-balloon-policy-model-result.md`.
Result: 1223 rows (774 ballooned / 449 false) over 48 docs; OOF AUC 0.728 (registered 0.70–0.78); τ = none — no low-score set reaches 2 false per correct. Coefficients: read quality dominates (has_tol +0.64, raw_len +0.46, n_letters −0.21), neighbour distance +0.32, and the registered mechanism, same-value repeats, −0.04 (≈ nothing).
Decision: NO-GO at selection; dev/test never applied. Third closure in a row (verifier, B-filter, arm C) on one finding: which printed dimensions the client balloons is not recoverable from the drawing or our read.
Revisit if: the client states their ballooning rules (turn them into features or B1-style rules and re-price with `--balloon-model-fit`), or review-campaign grading shows deleting false balloons is the real cost.

## 2026-12-07 — Now: "B3a: drop overlapping duplicate balloons (round-2 finding U)"
Config: [Era 3 · train, dev, test · DERIVED] `score --class-check --class-rules overlap_duplicate`: drop the weaker of two rows sharing ≥ half the smaller box with the same kind and value (full read for GD&T) to the tray, as stage 4, priced on a pinned copy of today's policy (B1 stage 3 incl.). Keep rule: delivered/matched precision not down, escaped not up, false detections down, missed ≤ +1 after re-score. Registered `2026-12-06-b3-overlap-duplicate-registration.md`; digests `docs/eval/b3a-*.json`; result `2026-12-07-b3a-overlap-duplicate-result.md`.
Result: Fired 10 / 4 / 4, all on flagged rows. Train: false 449 → 444 but missed 433 → 438 (+5) — 5 of 10 dropped rows were matched and their survivor did not re-pair (two real same-value callouts under overlapping boxes). Dev passes (delivered 0.532 → 0.544, missed +1), test passes (false −4, missed 0).
Decision: REJECTED at selection (train clause 5). Rule kept as an inactive candidate. U is small after stages 1–3 and only on flagged rows.
Revisit if: a pre-stage-2 dedupe is registered — `tight_cluster` trays BOTH members of an unflagged close twin pair, the real one too, which is the larger effect of finding U.

## 2026-12-07 — Now: "B3b: balloons inside ruled tables to the tray (round-2 finding X)"
Config: [Era 3 · train, dev, test · DERIVED] `score --table-check`: tables = connected grids of edge-sharing rectangles (≥ 6 cells, ≥ 3 rows, ≥ 2 columns) on the rendered unmasked page; a row whose box centre is inside one goes to the tray, except material_core rows and GD&T. Priced as stage 4 on class_check's pinned B3 base under B3a's keep rule. Registered `2026-12-07-b3b-table-drop-registration.md`; digests `docs/eval/b3b-*.json`; result `2026-12-07-b3b-table-drop-result.md`.
Result: Tables 173 / 47 / 34 on 49 of 49, 14 of 15, 10 of 11 drawings (title blocks count). Fired 5 / 0 / 6, all flagged: false detections 449 → 444 and 110 → 105, missed 433 → 433 and 127 → 128; delivered and matched precision and escaped unchanged on every split. Dev not exercised (the digest's `passes: false` is passes_b3 applying clause 4 to zero firings, against the registration's wording).
Decision: PASSES as registered (selected on train, test passes, dev not exercised); small (≈ 5 flagged false balloons per split). Not shipped yet: shipping needs table regions stored in the dump, or `--reapply-policy` cannot reproduce stage 4 — operator decision.
Revisit if: the client's crossed table positions are checked against the feedback drawings, or the regions are stored and a predict run measures stage 4 natively.

## 2026-12-07 — Now: "F1.3a: parts by ink, balloons by island membership (views-spiral-v3)"
Config: [Era 3 · dev, test, feedback · MEASURED by the operator] `numbering_check.py` banded/v2/v3 on `r6-d1` (20 docs) and `r5-controltest` (19) plus the 4 feedback drawings. v3 = an ink island is a part when its ink ≥ 10% of the largest island's (balloon counts decide nothing), and a balloon belongs to the island under its anchor (`Characteristic.view`) instead of the smallest containing view box. Keep rule: hard_steps v3 < v2 on dev AND test AND ≥ 3 of 4 feedback drawings; long jumps ≤ 1.10 × v2; visual check; identity. Registered `2026-12-07-f1.3a-parts-design.md`; result `2026-12-07-f1.3a-parts-result.md`; digests `docs/eval/f13-{identity,reversal}-{dev,test}.json`.
Result: hard_steps 153 → 154 (dev), 103 → 108 (test), feedback 1 of 4 lower; long jumps 94 → 88 / 61 → 63; identity and reversal Δ 0.0 everywhere (pos never reaches scoring on these splits, so term 4 cannot fail). Box-rule fixes were rare: membership differed from the box rule on 6 rows per split. The damage is part → satellite: small-ink islands holding balloons are real detail views, and demoting them folds their balloons into the big part's spiral (test `a0d5ed7c` 12 → 19, dev `961693d9` 25 → 30). 38 / 30 parts hold no balloon.
Decision: NOT KEPT (term 1). Operator: ship views-spiral-v2 again and keep the v3 code as a measured rule and as tooling (membership plumbing, `refresh_result(rule=...)`, numbering_check v2/v3, anchor-move fix).
Revisit if: parts are re-registered so that ink only PROMOTES islands holding no balloon or 1–2 balloons, and never demotes one that holds balloons (watch `p2s` and `viasat`). Otherwise move on to F1.3b, the within-part order.

## 2026-12-07 — Now: "F1.3b: order along the outline, spiral inward (views-spiral-v4)"
Config: [Era 3 · dev, test, feedback · MEASURED by the operator] `numbering_check.py` banded/v2/v4 on `r6-d1` (20 docs) and `r5-controltest` (19) plus the 4 feedback drawings; v2 and v4 share v2's views. v4: inside a view with a stored ink outline (`ExtractionResult.view_outlines`), balloons are peeled into depth bands from the outline (w = 0.08 × its larger side); each band is read clockwise along the outline, and each later band starts where the previous ended, so the order ends inside. Keep rule: hard_steps v4 < v2 on dev AND test AND ≥ 3 of 4 feedback drawings; long jumps ≤ 1.10 × v2; `closes_on_start` ≤ v2 per split and lower in total; visual check. Registered `2026-12-07-f1.3b-outline-spiral-design.md`; result `2026-12-07-f1.3b-outline-spiral-result.md`; digests `docs/eval/f14-{identity,reversal}-{dev,test}.json`.
Result: hard_steps 153 → 141 (dev), 103 → 109 (test), feedback 38 → 43 (0 of 4 lower); long jumps 94 → 99 / 61 → 64; closes_on_start 5 → 0 (dev), 0 → 1 (test), 3 → 0 (feedback). Outlines on every ink view (no fallbacks). The test loss is three drawings (`69872454` +4, `abd7486a` +4, `a0d5ed7c` +3); `69872454` is also the one worse feedback drawing (hard_steps 17 → 22, long jumps 6 → 11). Identity and reversal Δ 0.0.
Decision: Registered terms 1 and 3 FAIL on test. KEPT BY OPERATOR OVERRIDE after the visual check: v4 ships (extraction, exports, campaigns, review UI). The UI now numbers confirmed rows without suggestions.
Revisit if: the operator reports parts read badly along far-out dimension chains (start with `69872454`); register an outline from undilated ink, or band 0 along the hull with only the inner bands on the outline.

## 2026-12-07 — Now: "F3: bubbles on a ring around each part, in number order (ring-v1)"
Config: [Era 3 · dev, test, feedback · MEASURED by the operator] `numbering_check.py` places the SAME v4 numbering by nearest (pre-F3) and by ring, on `r6-d1` (20 docs) and `r5-controltest` (19) plus the 4 feedback drawings. Ring: outer-band bubbles projected just outside each part's stored outline, spread along it in number order (isotonic spacing, 2r + clearance apart), blocked spots nudged outward, else nearest and counted. Keep rule: leader_crossings ring < nearest on dev AND test AND ≥ 3 of 4 feedback drawings; bubble hard_steps down; bubbles_on_ink not up; mean leader ≤ 2× nearest; visual check. Registered `2026-12-07-f3-ring-placement-design.md`; result `2026-12-07-f3-ring-placement-result.md`.
Result: leader_crossings 5 → 13 (dev), 29 → 47 (test), 1 → 8 (feedback); bubble hard_steps 159 → 152 / 122 → 111; bubbles_on_ink 3 → 3 / 4 → 2; mean leader 14.1 → 24.4 / 14.7 → 21.4 mm; ring fallbacks 19% / 33% (expected < 15%); leaders_on_ink 139 → 204 / 128 → 180. The ring sits outside the dilated envelope, which already holds the part's own dimensions, so its leaders cross them.
Decision: Registered term 1 FAILS on every split. KEPT BY OPERATOR OVERRIDE after the visual check: ring-v1 ships (extraction, exports, campaigns); `--placement nearest` stays for comparison.
Revisit if: crossings or leaders over dimensions draw complaints; register a ring between the part's ink and its dimension chains (outline from undilated ink), or a ring only where nearest swaps neighbours.

## 2026-12-13 — Now: "F3.1: leaders never over values or crossing (ring-v2)"
Config: [Era 3 · dev, test, feedback · MEASURED by the operator] `numbering_check.py` places the SAME v4 numbering by nearest, ring-v1 and ring-v2, on `r6-d1` (20 docs) and `r5-controltest` (19) plus the 4 feedback drawings (`feedback/f16/measure.sh`). ring-v2: every spot (ring walk, then nearest-blank search) passes a `LeaderGuard` — the export's own leader meets no other callout (grown 2.5 pt) or bubble, crosses no placed leader, is ≤ 120 pt from its callout; last resort a hug beside the callout, counted `forced`; tray placed after with the confirmed rows as `prior`. Keep rule: non-forced leaders over callouts = 0 on every split; crossings ring-v2 ≤ nearest on dev, test, feedback; bubble hard_steps ring-v2 < nearest on dev AND test; far leaders = 0; visual check. Registered `2026-12-12-f3.1-clean-leaders-design.md`; result `2026-12-13-f3.1-clean-leaders-result.md`; ADR 0015.
Result: crossings (nearest / ring-v1 / ring-v2) 5/13/1 (dev), 29/47/2 (test), 1/8/0 (feedback); over callouts 33/46/0, 63/75/0, 6/12/0; far leaders 0/28/0, 0/20/0, 0/10/0; bubble hard_steps 159/152/160, 122/111/124, 46/44/50; ring fallbacks 97 → 162 / 120 → 176 (ring-v1 → ring-v2); forced 2.3% / 9.2% / 1.7% (test 29 of 42 overlapped callouts, 23 on `a0d5ed7c` + `ef4c0de1`); bubbles on ink 3/3/10, 4/2/32 (hugs allowed on line work); `v2_failed` 0 everywhere.
Decision: Terms 1, 2, 4 pass; registered term 3 FAILS on dev and test (the guard's rejected ring spots fall to the order-blind nearest search). KEPT BY OPERATOR OVERRIDE after the renders: ring-v2 ships; `--placement ring-v1 | nearest` stay. Operator: two bubbles over lines must stop — next run, a bubble never sits on ink and a longer leader on whitespace is the first rule to bend.
Revisit if: next placement run — hug off ink with a longer leader (bubbles_on_ink ≤ nearest as a term), and a rejected ring spot slides along the outline before falling back (counter: `ring_fallback`); the overlapped-callout cluster rule if `forced_overlapped` stays high.
