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

**Damage counter: `unflagged_wrong`.** A row `no_tolerance` flagged under the
baseline that a rule takes out of that flag and that is then wrong. It is an
UPPER bound on new silent errors: it does not check whether another flag (low
confidence, a non-dimension kind) still holds the row. `--reapply-policy`'s
`escaped_error` is the exact count. CLAUDE.md §2's read-adapter lesson applies:
a flag keyed on an absent field is defeated by anything that fills the field,
and `min_limit`, `max_limit`, `single_tolerance` and `edge_break` all fill one.
That the counter can move is shown by `touched > 0` for any of those four on
train. If all four touch 0 rows on train, the counter is untested and this is
said in the result.

## Derived scoring under ACTIVE (dev vs `r5-control`, test vs `r5-controltest`)

* `escaped_error` rises by at most 3 per split.
* Auto-accept precision does not fall by more than 0.01; delivered precision
  likewise.
* `|Δ cost|` < 1.5 per document on either split: the rules touch few rows.
* `compare` prints the "value conventions differ" warning (expected, both sides
  named). Any OTHER change to pairing counts (`n_pred`, `missed`,
  `false_detection`) is a re-pairing through `matching.py`'s nominal value
  bonus, which the reparse breakdown cannot see; if it appears, it is reported
  separately.

## Ship rule (binding, spec §4 step 3)

Each rule ships by default; the client stated it. A rule is withdrawn from
`ACTIVE` only if a non-zero `would_break` or `unflagged_wrong` is shown to be a
real fault rather than gold applying the convention inconsistently. Counts
only (field signatures) decide where they can. Where they cannot, the operator
inspects the rows with the operator-only review deck. A withdrawal is its own
commit with the counts in the message; a rule is never patched in place after
its price was seen (CLAUDE.md §4). Train selects, dev validates, test confirms.
