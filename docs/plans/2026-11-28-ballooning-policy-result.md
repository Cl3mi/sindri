# Ballooning-policy candidates (B1) — result (2026-11-28)

Feedback sub-project B1. Spec `docs/superpowers/specs/2026-11-28-ballooning-policy-design.md`,
registration `2026-11-28-ballooning-policy-registration.md` (written before
any price). DERIVED throughout (`score --class-check`, each candidate as drop
stage 3 over a pinned copy of the shipped policy) on `r3-trainpredict` /
`r4-control` / `r4-controltest`. Digests: `docs/eval/b1-diag-*.json`,
`docs/eval/b1-class-{train,dev,test}.json`. Counts only.

**Decision: KEEP `count_multiplier`, `theoretical_no_nominal`,
`note_number_list` as drop stage 3, and `material_core` as a flag.** Rejected:
`gdt_no_zone` and `single_letter` (dev, clause 6), `dimension_no_value`
(feedback clause 7), `reference_dim` (never fires). Every outcome matched the
registered prediction.

## 1. Against the keep rule

Phantoms = flagged false detections removed; real = matched rows sent to
the tray. Every drop fired on flagged rows only, on every split.

| rule | train ph / real | dev ph / real | test ph / real | clauses 1-5 | clause 6 | clause 7 | verdict |
|---|---|---|---|---|---|---|---|
| `count_multiplier` | 4 / 3 | 2 / 0 | 2 / 1 | ✔ | ✔ | ✔ (3 hits) | **kept** |
| `theoretical_no_nominal` | 12 / 7 | 6 / 4 | 3 / 0 | ✔ | ✔ | ✔ (1) | **kept** |
| `note_number_list` | 4 / 2 | 2 / 1 | not fired | ✔ | ✔ | ✔ (1) | **kept** (test not exercised) |
| `gdt_no_zone` | 8 / 7 | 2 / 3 | 1 / 0 | ✔ | ✘ dev | ✔ (2) | rejected |
| `single_letter` | 11 / 7 | 3 / 4 | 3 / 0 | ✔ | ✘ dev | ✔ (2) | rejected |
| `dimension_no_value` | 14 / 13 | (not priced) | (not priced) | ✔ train | ✔ train | ✘ | not selected |

Clauses 1-5: delivered precision (train 0.887, dev 0.539, test 0.958),
matched precision (0.966 / 0.875 / 0.958) and `escaped_error` (6 / 6 / 1)
are IDENTICAL under every arm, as predicted for flagged-only firing; false
detections fall wherever a rule fires; at most one fully-correct row is lost
(`dimension_no_value`, train). `note_number_list` on test is not exercised:
`passes` reads False there only because nothing fired, which the
registration overrides.

`material_core` returned 2 / 1 / 0 material rows from the tray, all now
flagged, none coating or weight; `escaped_error` and delivered precision
unchanged → kept. All returned rows are unmatched to gold (false detections
+2 / +1), so as balloons they are material/coating text gold does not
carry; the client said they balloon material "99% of the time", which is
why they are shown for review rather than hidden.

## 2. What it buys

The kept drops remove flagged false balloons a reviewer would otherwise
delete: train 20 (4 + 12 + 4), dev 10, test 5, against 12 / 5 / 1 matched
balloons moved to the tray (still shown in violet, confirmable). The joint
arm reported in the digests covers the five train-SELECTED drops, not the
kept three; the kept set's joint effect is confirmed by `--reapply-policy`
after activation (plan Task 12). Cost is reported, not judged (all within
±1 per document).

## 3. Caveats

* Clause 6 was added after the diagnostic of all three splits was seen; it
  only rejects (registration §2).
* The feedback drawings are four documents; a hit there shows the mechanism,
  not its rate.
* Bracketed dimensions are not addressed: no read is a whole bracketed
  value. The `SINDRI_BALLOON_REFERENCE` setting is therefore not built.
* `gdt_no_zone` and `single_letter` removed only crossed balloons on the
  feedback drawings and passed test; they fail on dev's 3-vs-2 and 4-vs-3,
  i.e. one balloon each. Revisit with B2's reviewer tool data or a larger dev.

## 4. Shipped and confirmed (2026-11-28)

Stage 3 and `material_core` are active on `main`. Confirmed by
`--reapply-policy` (DERIVED, current code), plan Task 12:

* **Reconciliation (r4 dumps, `docs/eval/b1-reapply4-{dev,test}-summary.json`).**
  Every taxonomy count equals the class-check control plus the sum of the
  four kept arms' deltas, exactly, on dev and test (dev false 267 → 255,
  missed 104 → 106, flagged_error 101 → 99; test false 115 → 110, missed
  126 → 127, flagged_error 109 → 108). The kept rules do not interact; the
  shipped code is the priced code.
* **Against the last shipped state (r5 dumps, `limitflag-reapply-*`,
  `docs/eval/b1-reapply-{dev,test}-vs-limitflag.json`).** Dev false
  detections 267 → 254, missed 104 → 106, cost 117.53 → 117.00 (−0.53,
  n.s.); test 115 → 110, 126 → 127, 148.82 → 148.73 (−0.09, n.s.). Delivered
  precision (0.539 / 0.958), matched precision (0.875 / 0.958) and
  `escaped_error` (6 / 1) unchanged. `compare_runs` warns that recall fell;
  that is the registered cost (matched balloons sent to the tray). On r5
  `material_core` cannot return a row (stage-2 rows deleted before the tray),
  hence dev 254 there against 255 on r4.
