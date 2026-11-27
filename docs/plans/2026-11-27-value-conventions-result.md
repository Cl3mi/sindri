# Value-column conventions — result (2026-11-27)

Feedback sub-project A. Design `docs/superpowers/specs/2026-11-27-value-conventions-design.md`,
registration `2026-11-27-value-conventions-registration.md` (written and
amended before any pricing). Everything here is DERIVED from stored dumps
(`score --reparse-check`, `score --reapply-policy`); no GPU run. Counts only.

**Decision: all six rules SHIP** (`angle_type`, `edge_break`,
`single_tolerance`, `min_limit`, `max_limit`, `surface_profile`), with a
follow-up flag arm registered for the rows `min_limit`/`max_limit` take out of
review (`2026-11-27-limit-flag-registration.md`). Operator's decision,
2026-11-27, after the numbers below.

## 1. Gate

`identical` matched the registration exactly on every split: train **859/880**
(the 21 are older parser fixes those dumps predate; top-level `would_fix` 6 is
the 2026-09-25 Ø-zone default, as on 2026-10-07), dev **207/207**, test
**166/166**. BASELINE reproduces the old parse.

The same-code controls (plain `score` of `r5-control` / `r5-controltest` on
this branch) reproduce the stored r5 digests on every cost aggregate. The only
differences are 2 dev and 1 test `char_type_confusion` labels: gold labels that
were `unmapped(none)` now print as Angle. That is a diagnostic label, not a
score. Digests: `docs/eval/conv-r5control{,test}-samecode-summary.json`.

## 2. Per rule (reparse breakdown, pairs held fixed)

train / dev / test:

| rule | touched | touched_all | would_fix | would_break | unflagged correct / wrong | to_tray |
|---|---|---|---|---|---|---|
| `angle_type` | 19 / 3 / 2 | 25 / 7 / 2 | 9 / 1 / 0 | 0 / 0 / 0 | 0 / 0 | 0 |
| `edge_break` | 2 / 1 / 0 | 11 / 1 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 | 0 |
| `single_tolerance` | 11 / 5 / 1 | 20 / 7 / 2 | 4 / 1 / 0 | 0 / 0 / 0 | 0 / 0 | 0 |
| `min_limit` | 37 / 11 / 19 | 46 / 22 / 23 | 22 / 7 / 10 | 0 / 0 / 0 | 11/3 · 2/1 · 3/1 | 17 / 4 / 11 |
| `max_limit` | 1 / 0 / 0 | 2 / 0 / 0 | 0 | 0 | 0 | 1 / 0 / 0 |
| `surface_profile` | 0 | 0 | 0 | 0 | 0 | 0 |
| all | 69 / 20 / 22 | 103 / 37 / 27 | 35 / 9 / 10 | 0 / 0 / 0 | 11/3 · 2/1 · 3/1 | 18 / 4 / 11 |

`flagged_new` and `from_tray` were 0 everywhere.

**Against the registration:**
* `would_break` = 0 for every rule on every split (registered 0-2). ✔
* `single_tolerance`: `would_fix` ≥ 1 on a split and 0 breaks. ✔
* `min_limit`: OUT of band. It touched 37/11/19 rows against a registered
  0-6/0-3/0-3, so MIN-type reads are far more common than assumed, and it fixes
  more than any other rule (22/7/10). `unflagged_wrong` 3/1/1 is inside 0-3.
  `to_tray` 17/4/11 is above the summed 0-10/0-5/0-5.
* `angle_type`: `would_fix` 9 on train against a registered 0-6 (out, in the
  good direction); 0 unflagged after Angle joined `DIMENSION_TYPES`. ✔
* `edge_break`: `touched_all` exceeds `touched` by 9 on train and by 0 on
  dev/test, so its re-pairing exposure is train-only.
* `surface_profile` never fired: the ⌓ glyph is not transcribed in any stored
  read, as the 2026-09-25 probe predicted.

The counter could move (`touched > 0` for the filling rules on train), so
`unflagged_wrong` is a tested damage counter here.

## 3. Derived scoring under ACTIVE vs the same-code controls

| | dev (15 docs) | test (11 docs) |
|---|---|---|
| mean review cost | 117.87 → 117.67 (−0.20, ci95 [−2.93, 3.07]) | 148.82 → 150.73 (+1.91, ci95 [−0.73, 4.64]) |
| escaped_error | 7 → 7 | 1 → 2 |
| auto-accept precision | 0.854 → 0.863 | 0.958 → 0.929 |
| delivered precision | 0.526 → 0.530 | 0.958 → 0.897 |
| auto-accept rate | 0.132 → 0.142 | 0.079 → 0.089 |
| missed | 104 → 106 | 126 → 130 |
| n_pred | 474 → 463 | 281 → 269 |
| correct (fully, unflagged) | 41 → 44 | 23 → 26 |

Neither delta is significant. Both reconcile exactly to the taxonomy:
dev 10·(+2) + 2·(−9) + 1·(−5) = −3, ÷15 = −0.20; test 5·(+1) + 10·(+4) +
2·(−8) + 1·(−8) = +21, ÷11 = +1.91.

**Test misses three registered bounds:** cost per document (registered < 1.5),
auto-accept precision (fall ≤ 0.01) and delivered precision (same). Dev holds
all of them. On test's 24 delivered values the misses are 1 new silent error
and 1 new unflagged phantom (`false_unflagged` 0 → 1).

`missed` rose by 2 / 4, inside the registered bound (≤ matched `to_tray` of
`all`: 4 / 11). The difference between `n_pred` and `false_detection` is the
tray moves; no re-pairing beyond that was needed to reconcile.

## 4. Mechanism

* **The rules fix what they target.** Rows wrong in the lower tolerance alone
  fell from 14 to 6 (dev) and from 11 to 1 (test). `missing:lower_tol` fell from
  60 to 45 and from 53 to 42. Misparse causes fell from 27 to 17 and from 24
  to 12.
* **The new silent error is a MISREAD, not a convention misfire**
  (`error_cause_crosstab.misread.escaped` 0 → 1, `wrong:nominal` +2). A MIN row
  whose nominal was misread had been flagged by `no_tolerance` only because its
  tolerances were empty. `min_limit` correctly fills U-TOL 0, so nothing flags
  it any more. This is CLAUDE.md §2's read-adapter lesson again: a flag keyed
  on an absent field is defeated by anything that fills the field, right or
  wrong.
* **The recall loss is the tray.** Rows `min_limit` unflags that read below
  0.99 confidence are moved to the suggestion tray by stage 2
  (`conf_below_099`), so they count as missed. A reviewer still sees them in
  violet.

## 5. Other measurements

General-tolerance standard found in the stored title block: train 30 of 49
documents, dev 10 of 15, test 4 of 11, with none `not_measured`. These are the
drawings whose export now names a standard in row 2 of the Title Block sheet.

## 6. Caveats

* DERIVED throughout. A predict run would also re-choose the rotation of
  vertical "MAX" crops (`extract._score` rewards a filled tolerance), which no
  derived run reproduces. `max_limit` touched one train row, so the exposure is
  small.
* Test is 11 documents and 24 delivered values; each row there is 0.04 of
  precision.
* The training-target path stays on BASELINE (`targets._verified`), so no
  target moved.
