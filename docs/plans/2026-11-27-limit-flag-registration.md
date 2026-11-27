# Follow-up flag for limit-filled rows — registration (before building)

Registered 2026-11-27, before the rule exists in code and before any price of
it has been seen. It follows `2026-11-27-value-conventions-result.md` §4.

**Problem.** `min_limit` (and `max_limit`) fill one tolerance with 0 on a
MIN/MAX read, so `no_tolerance` stops flagging those rows. On a row whose
NOMINAL was misread, that flag had been the only thing holding it in review:
3/1/1 rows (train/dev/test) become silent errors. A further 17/4/11 rows are
moved to the suggestion tray by stage 2 (`conf_below_099` fires only on
unflagged rows), which costs recall.

**Rule.** A flag rule `limit_filled`: flag a `dimension` row whose read carries
the word MIN or MAX (the conventions' word-boundary match) and whose tolerance
columns are exactly what `min_limit`/`max_limit` write. The columns keep the
client's convention; the row is still reviewed, the way it was before the
conventions shipped.

**Mechanism it assumes.** For these rows the empty tolerance was never the
point. A MIN/MAX limit row carries one fewer read-checkable field than a
toleranced one, so a reviewer should see it. Flagging them does not change any
value.

**Predictions** (vs the shipped ACTIVE conventions, DERIVED via
`--policy-check` / `--reapply-policy`; train selects, dev validates, test
confirms):

* Flags the rows `min_limit` + `max_limit` unflagged: 14 / 3 / 4 matched rows
  (train/dev/test), plus any unmatched MIN/MAX reads.
* `escaped_error` −3 / −1 / −1. The rows return to `flagged_error`.
* The 18 / 4 / 11 `to_tray` rows return to `characteristics` (they are flagged,
  so stage 2 cannot drop them), and `missed` falls by about that much on matched
  rows.
* The auto-accept rate falls by the correct rows it re-flags, 11 / 2 / 3, i.e.
  ≤ 0.02 on every split.
* Auto-accept precision does not fall on any split.

**Keep rule (binding).** Keep iff, on each of train, dev and test, auto-accept
precision does not fall, the rate does not fall by more than 0.02, and
`escaped_error` does not rise, under 6 of 6 weightings for cost. Damage counter:
the auto-accept rate. It moved by +0.010/+0.010 when the conventions shipped,
so it can move. If it fails, the conventions stay as shipped and the review
campaign decides.
