# Ballooning-policy candidates (B1) — registration (before pricing)

Registered 2026-11-28, after the price-free diagnostic
(`docs/eval/b1-diag-{train,dev,test}.json`, `score --class-check
--class-diagnostic`) and the feedback-drawing check
(`feedback_class_check.py`, counts in the git-ignored
`feedback/out/class-check.json`), and before any arm was priced. Spec
`docs/superpowers/specs/2026-11-28-ballooning-policy-design.md` §5; plan
`docs/superpowers/plans/2026-11-28-ballooning-policy.md` Task 9. Counts only.

Dumps: `r3-trainpredict` (train), `r4-control` (dev), `r4-controltest` (test).
The r5 dumps lost their stage-2 drops before the suggestion tray existed, so
`material_core` cannot be priced on them; `class_check` reapplies the pinned
stage 2 itself (BASE_FLAGS `nondim_kind, no_tolerance, limit_filled`;
BASE_STAGES `contained_duplicate` | `conf_below_099, material_kind,
tight_cluster`).

## 1. What the diagnostic showed

**Dropped before registration (spec §5.1: fires on 0 train rows):**
`reference_dim`. Shapes: a whole-read bracketed value occurs 0 / 0 / 0 times
(train / dev / test) while a parenthesis occurs somewhere in 18 / 11 / 0
reads. The read keeps parentheses, but never as the whole value, so a
bracketed dimension is not recognisable from the read. It stays a read-stage
problem (sub-project D/E) or the reviewer's manual removal (B2).

**Every surviving drop fires only on FLAGGED rows** (`*_unflagged` = 0 in
every bucket, every split). Delivered and auto-accept precision therefore
cannot move except through re-pairing; the benefit is flagged false
balloons the reviewer no longer deletes, and the cost is matched rows sent
to the tray.

Dropped-row histogram (train / dev / test). "Phantoms" = false detections
removed; "real" = matched rows sent to the tray (all collateral, any
correctness); policy-excluded = 0 everywhere.

| rule | fired | phantoms | real (fully correct) |
|---|---|---|---|
| `count_multiplier` | 7 / 2 / 3 | 4 / 2 / 2 | 3 (0) / 0 / 1 (0) |
| `gdt_no_zone` | 15 / 5 / 1 | 8 / 2 / 1 | 7 (0) / 3 (0) / 0 |
| `theoretical_no_nominal` | 19 / 10 / 3 | 12 / 6 / 3 | 7 (0) / 4 (0) / 0 |
| `single_letter` | 18 / 7 / 3 | 11 / 3 / 3 | 7 (0) / 4 (0) / 0 |
| `note_number_list` | 6 / 3 / 0 | 4 / 2 / 0 | 2 (0) / 1 (0) / 0 |
| `dimension_no_value` | 27 / 10 / 5 | 14 / 9 / 1 | 13 (1) / 1 (0) / 4 (0) |

`material_core`: returned from the tray 2 / 1 / 0 (all `material`, none
coating or weight), newly flagged 2 / 1 / 0, `not_measured` false on every
split.

**Feedback drawings** (four parts, every one reproduced; yellow exemption
used 0 times), totals:

| rule | hit_crossed | misfire_untouched | misfire_remarked |
|---|---|---|---|
| `count_multiplier` | 3 | 0 | 0 |
| `gdt_no_zone` | 2 | 0 | 0 |
| `theoretical_no_nominal` | 1 | 0 | 0 |
| `single_letter` | 2 | 0 | 0 |
| `note_number_list` | 1 | 0 | 0 |
| `dimension_no_value` | 1 | 0 | 2 |
| `material_core` | (flag) fired 0, on_crossed 0 | | |

The two remarked misfires, read by hand: one is an edge break the client
explicitly PRAISED having ballooned (an endorsement, so a real misfire); the
other is a placement complaint ("unclear where it points"), neutral.

## 2. Keep rule (binding)

Per drop rule, on each split where it FIRES (a split where it fires 0 times
is not exercised and neither passes nor fails it; `class_check.passes`
returns False there because false detections cannot fall, and that False is
overridden by this rule):

1. delivered precision does not fall;
2. auto-accept (matched) precision does not fall;
3. `escaped_error` does not rise;
4. false detections fall;
5. collateral fully-correct drops ≤ 1;
6. **NEW: real < phantoms** — matched rows sent to the tray (all collateral,
   flagged or not, any correctness) are fewer than false detections
   removed. A rule must remove more phantoms than real balloons;
7. feedback drawings: ≥ 1 `hit_crossed`, 0 `misfire_untouched`, and no
   remarked misfire the client's remark endorses.

Clauses 1-5 are `class_check.passes`; 6 and 7 are read off the digest and
`class-check.json`. No weightings clause, no cost clause (cost reported).
An unmeasured precision is never a pass (spec; also when both control and
arm are unmeasured — strict, by choice).

**Clause 6 was added after the diagnostic of ALL three splits had been seen**
(operator decision, 2026-11-28). It was argued from the train figures
(`dimension_no_value` 13 real vs 14 phantoms) and it can only reject a rule,
never admit one. It is registered here openly so its dev/test effect is not
mistaken for a blind prediction.

`material_core` (flag) is kept iff, on each split where it changes
anything: `escaped_error` does not rise and delivered precision does not
fall (`passes` in its digest entry), and `on_crossed` = 0.

**Selection:** a rule is SELECTED on train iff it passes every clause there
(clause 7 included); dev and test price only the selected set
(`--class-rules`). A rule is KEPT iff it passes on every exercised split.
Kept drops become `ACTIVE_DROP_STAGES[2]`; a kept `material_core` joins
`ACTIVE_FLAG_RULES`. The joint arm of the kept set is reported, not judged.

## 3. Predictions

From the diagnostic, before any price:

* `dimension_no_value`: NOT selected — clause 7 (the praised edge break).
  Also expected to fail clause 6 on test (4 real vs 1 phantom).
* `gdt_no_zone`, `single_letter`: selected on train (clause 6: 7 < 8,
  7 < 11); expected to FAIL dev on clause 6 (3 vs 2, 4 vs 3).
* `count_multiplier`, `theoretical_no_nominal`: selected and kept
  (clause 6 holds where exercised: 3<4, 0<2, 1<2; 7<12, 4<6, 0<3).
* `note_number_list`: selected and kept; not exercised on test.
* Clauses 1-3: no change on any split, because every firing row is flagged;
  a non-zero delta would come only from re-pairing and would be reported.
* Clause 4: holds wherever the rule fires (every rule removes ≥ 1 phantom
  where it fires).
* `material_core`: kept; `escaped_error` and delivered precision unchanged,
  `missed` −2 / −1 / 0 at most (the returned material rows that match gold).

Damage counters and whether they can move: clause 6's "real" count moved on
every split for at least four rules in the diagnostic, so it can falsify.
Clause 5 moved once (`dimension_no_value`, train). Clauses 1-3 could not
move in the diagnostic's terms (flagged-only firing); they guard re-pairing.
