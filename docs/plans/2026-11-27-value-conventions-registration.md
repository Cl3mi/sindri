# Value-column conventions — registration (before pricing)

Registered 2026-11-27, before any `score --reparse-check` or `--reapply-policy`
has been run with the conventions. Design:
`docs/superpowers/specs/2026-11-27-value-conventions-design.md`; code on
`feature/value-conventions` (`app/pipeline/conventions.py`).

**What is priced.** Each rule in `conventions.ACTIVE` ALONE on top of
`BASELINE`, plus `all` (= `ACTIVE`), as two fresh parses per matched pair
against gold (`reparse.py`, key `conventions`). Stored dumps all predate the
change, so they are re-parsed under `BASELINE` for the gate. Then one
`--reapply-policy` per split (dev, test) against `r5-control` /
`r5-controltest`, DERIVED.

## Gate (must hold before any number below is read)

`identical` equals the value it had on 2026-10-07 for the same dumps
(`2026-10-07-parser-plus-lower-registration.md`): train **859 of 880**, dev
**207 of 207**, test **166 of 166**. Train's 21 differences are parser fixes
those dumps predate. Any other value means BASELINE no longer reproduces the
old parse; stop.

## Predictions per rule (train / dev / test)

The rules change columns only on the shapes they name, and the client stated
them, so gold should mostly agree. Where gold applies a convention
inconsistently, `would_fix` can sit near 0 without blocking the ship (spec §2.2).

| rule | mechanism it assumes | touched | would_fix | would_break | unflagged_wrong |
|---|---|---|---|---|---|
| `single_tolerance` | gold writes a lone printed tolerance in its own column with 0 opposite; today a lone "-x" lands in O-TOL and both lone shapes leave the other column empty | 3-40 / 1-15 / 1-15 | ≥ 1 on at least one split | **0 on every split** (today's output is wrong by construction) | 0-3 per split |
| `edge_break` | reads with only signed numbers are ISO 13715 edges; gold has nominal 0 | 0-8 / 0-4 / 0-4 | 0-4 | 0-2 (a signed-only read can be a clipped crop of a real nominal) | 0-2 |
| `min_limit` | gold writes MIN as U-TOL 0 with O-TOL empty | 0-6 / 0-3 / 0-3 | 0-4 | 0-1 | 0-3 |
| `max_limit` | mirror of MIN, every type (radius_max did radii only) | 0-6 / 0-3 / 0-3 | 0-4 | 0-1 | 0-3 |
| `angle_type` | a read with "°" that is not a chamfer is an angle, and gold labels it Winkel/Angle | 0-25 / 0-10 / 0-10 | 0-6 | 0-3 (gold may label an angle with a distance word) | 0 (does not fill tolerances) |
| `surface_profile` | ⌓ in a GD&T read; the 2026-09-25 probe found the characteristic's symbol rarely transcribed | 0-2 per split | 0-1 | 0 | 0 |

**Damage counter: `unflagged_wrong`.** A matched row the full post-read
pipeline (`reapply_current_code`: parse, review flags, flag rules, drop stages)
leaves FLAGGED under the baseline and SHIPS unflagged under the rule, and that
is then wrong. That is a new silent error, the thing the client ranks above
everything. Pairs are held fixed, so it is exact up to re-pairing (below).
CLAUDE.md §2's read-adapter lesson applies:
a flag keyed on an absent field is defeated by anything that fills the field,
and `min_limit`, `max_limit`, `single_tolerance` and `edge_break` all fill one.
That the counter can move is shown by `touched > 0` for any of those four on
train. If all four touch 0 rows on train, the counter is untested and this is
said in the result.

## Amendment (2026-11-27, still before any pricing run)

A whole-branch review found two faults in the measurement as first registered;
both are fixed in code (`45b9956`, `df8c030`) and this section replaces the
earlier wording. No number had been produced.

1. The first damage counter looked at `no_tolerance` only. `angle_type` also
   removed the "missing nominal" flag on a clipped angle read (Angle was not in
   `review.DIMENSION_TYPES`); Angle is now in that set, so `angle_type` should
   unflag nothing (`unflagged_*` 0 is still the prediction).
2. Stage-2 drops (`conf_below_099`, `tight_cluster`) fire only on UNFLAGGED
   rows, so a row a rule unflags is often moved to the suggestion tray instead
   of shipped: a matched flagged row (cost 1) becomes missed (cost 10). New
   per-rule counts, reported for every rule:

   | count | meaning | prediction per split |
   |---|---|---|
   | `to_tray` | matched row in characteristics under baseline, tray (or gone) under the rule: lost recall | 0-10 train, 0-5 dev, 0-5 test, summed over the four filling rules; `angle_type`/`surface_profile` 0 |
   | `from_tray` | the reverse | 0 for every rule |
   | `flagged_new` | shipped under baseline, flagged under the rule | 0-2 per split (`angle_type` reaches missing-nominal only on an empty nominal, which was already flagged as Distance) |
   | `touched_all` | parse differs over ALL stored predictions, matched or not: the bound on re-pairing | ≥ `touched`; `edge_break`'s excess over its `touched` is the re-pairing exposure |

   `to_tray` is recall, which the client ranks below precision, so it is NOT a
   withdrawal criterion on its own. It is reported beside `unflagged_correct`,
   because a rule that sends more correct rows to the tray than it delivers
   trades recall for nothing visible to the client.

## Derived scoring under ACTIVE (dev vs `r5-control`, test vs `r5-controltest`)

* **Same-code control first.** Each r5 control is re-scored on this branch
  (plain `score`, no reapply). Its cost aggregates must reproduce the stored
  r5 report exactly: the scoring-side changes (Angle as a weak synonym, the
  label whitelist) cannot move cost for rows a BASELINE parse produced. The
  derived reports are compared against these same-code controls. A mismatch
  stops the step.
* `escaped_error` rises by at most 3 per split.
* Auto-accept precision does not fall by more than 0.01; delivered precision
  likewise.
* `|Δ cost|` < 1.5 per document on either split: the rules touch few rows.
* `missed` may rise by up to the matched `to_tray` of `all` on that split;
  `n_pred` falls by the rows moved to the tray. A change beyond that is
  re-pairing through `matching.py`'s nominal value bonus (only `edge_break`
  changes a nominal) and is reported separately against `touched_all`.
* `compare` prints "value conventions differ: ['radius_max'] -> [ACTIVE]"
  (expected). A predict run would also re-choose the rotation of vertical
  "MAX" crops (`extract._score` rewards a filled tolerance), which no derived
  run can reproduce; derived-equals-native may miss there.

## Ship rule (binding, spec §4 step 3)

Each rule ships by default; the client stated it. A rule is withdrawn from
`ACTIVE` only if a non-zero `would_break` or `unflagged_wrong` is shown to be a
real fault rather than gold applying the convention inconsistently. Counts
only (field signatures) decide where they can. Where they cannot, the operator
inspects the rows with the operator-only review deck. A withdrawal is its own
commit with the counts in the message; a rule is never patched in place after
its price was seen (CLAUDE.md §4). Train selects, dev validates, test confirms.
