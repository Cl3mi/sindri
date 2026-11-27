# Value-column conventions (feedback sub-project A) — design

Date: 2026-11-27. Status: approved in brainstorm, awaiting spec review.
Source: client feedback round 1 (`docs/plans/2026-11-26-session-handoff.md`
§7; the git-ignored `feedback/BRIEF.md` §A holds the per-row sources). This doc
carries no client values: every example below is synthetic.

## 1. Goal

Make the O-TOL / U-TOL / nominal columns follow the conventions the client
stated for their inspection report, and fix the one place where we are wrong by
construction (a single printed tolerance always lands in O-TOL). The client
will build a report macro on the Excel format, so the columns must mean what
they say.

Out of scope: ballooning policy (sub-project B+C), numbering (F1), balloon
style (F2), placement (F3), detection and read quality (D/E). Anything the
client did not state is left for the review UI to teach us.

## 2. Decisions taken in the brainstorm

1. **General tolerance: report the standard, never compute values.** Rows
   without a printed tolerance keep empty O-TOL/U-TOL and stay flagged by
   `no_tolerance`; the export names the standard the title block cites. Reason:
   the 2026-10-05 general-tolerance result found 45 of 93 untoleranced reads
   carry a DIFFERENT printed tolerance the read lost, so a computed value would
   ship those as authoritative silent errors.
2. **The client's stated rule is the spec, measured but not gated on gold.**
   Each rule ships unless a break or a newly unflagged wrong row turns out to be
   a real fault rather than gold inconsistency. Counts and decision go to
   `EXPERIMENTS.md`.
3. **Rules live in a named module called from `parse_value`** (not inline, not
   export-only), so scoring, the review UI, manual scan-adds and the export all
   see the same values and every rule is measurable by name.
4. **MAX mirrors MIN** for every dimension (the client stated MIN only); this
   replaces today's radius-only MAX rule.
5. **No GPU run.** The rules are post-read; `--reapply-policy` on stored dumps
   has reproduced native runs exactly (r4-control, r5-* on 37 aggregates). The
   next GPU run for any other reason carries the rules and confirms natively.

## 3. Components

### 3.1 `app/pipeline/conventions.py` (new)

An ordered tuple of named rules, `RULES: Tuple[Tuple[str, Callable], ...]`.
Each rule is `fn(c: Characteristic, text: str) -> None`, mutating the parsed
row; `text` is the cleaned read. `apply(c, text, names=ACTIVE)` runs them in
order. `parse_value` calls `apply` as its last step on the plain-dimension path
only — the reference, material, note, theoretical and GD&T paths return before
it, and the GD&T path already produces nominal 0 / O = zone / U = 0, which is
the client's convention for flatness and perpendicularity.

| Rule | Fires when | Result (nominal / O-TOL / U-TOL) |
|---|---|---|
| `single_tolerance` | exactly one signed tolerance, and not the "+x 0" MAX shape `parser.py` already handles | `5 +0,1` → 5 / 0,1 / 0; `5 -0,1` → 5 / 0 / -0,1 |
| `min_limit` | "MIN" in the text, no tolerance read | O empty / U 0 |
| `max_limit` | "MAX" in the text, no tolerance read | O 0 / U empty |
| `edge_break` | only signed numbers, no unsigned one (ISO 13715 shape, `-0,3`) | nominal 0, each value placed by its sign |
| `flatness_value` | moved unchanged from `parser.py:151-154` | nominal 0 / O = value |
| `radius_max` | BASELINE only: today's `parser.py:156-158`, radius + "MAX" | O 0 (superseded by `max_limit` in `ACTIVE`) |

Rules decide from the TOKENS of `text` (the read with its Ø/R prefix stripped,
`body` in `parse_value`), not from the fields the parser already filled,
because today's parser has already destroyed the sign they need
(`parser.py:136-138` strips it). `single_tolerance` requires an unsigned
nominal and `edge_break` requires none, so the two shapes are disjoint and no
input fires both; a test pins that. `single_tolerance` overrides the
`parser.py:137-138` assignment (sign stripped, always upper); `max_limit`
replaces `parser.py:156-158`.

`ACTIVE` is every rule except `radius_max`. `BASELINE = ("flatness_value", "radius_max")` is the
FROZEN pre-change behaviour (radius-only MAX kept as a baseline-only rule so the
reparse gate can reproduce old dumps), mirroring `_BASELINE_CROP_KNOBS`.

### 3.2 Type detection (`app/pipeline/parser.py`)

* **Angle**: a "°" in a non-GD&T read sets `char_type = "Angle"` (new constant
  `ANGLE`). The number regex already skips "°", so `30° ±3°` parses to
  30 / 3 / -3 through the existing symmetric branch.
* **Surface profile**: `"⌓": "Surface profile"` added to `_GDT_SYMBOLS`.
* No edge-break type name: the client's label is unknown; the row keeps the
  type the parser gives it today.

### 3.3 Scoring vocabulary (`app/eval/normalize.py`)

`CHAR_TYPE_SYNONYMS` gains `angle`/`winkel` → `Angle` and `surface profile` /
`flächenprofil` / `flaechenprofil` → `Surface profile`, with each value also a
key (`test_every_synonym_value_is_also_a_key`). The comment block that lists
these as deliberately unmapped is updated: the reason (no parser constant) no
longer holds. "angle", "winkel" and "profile" are already in
`_DIMENSION_WORDS`, so `n_gold` must not move; a test pins the scored-row set
on a fixture. "winkligkeit" stays unmapped (angularity, not angle).

### 3.4 Recording (`app/pipeline/review.py`)

`active_review_policy()` adds `"conventions": list(conventions.ACTIVE)` whenever
`ACTIVE != BASELINE`. Every dump predicted after this change then differs in
`RunConfig` from every stored one, so `_reusable_dump` cannot reuse across the
change (the trap §5 of CLAUDE.md records twice).

### 3.5 General tolerance in the export

* `title_block.general_tolerance(fields) -> str` (new): the first title-block
  cell whose value or label names a known general-tolerance standard — ISO 2768
  (with or without DIN, any class suffix such as `-mK`), DIN 7168, ISO 22081 —
  returned as printed. No match → `""`.
* `app/excel.py`: the Title block sheet always starts with the row
  `General tolerance | Allgemeintoleranz | <value>`; the value is empty when
  none was found, never a guess. The sheet is written even when the title
  block list is empty, so the macro can rely on the row.
* Counts-only coverage figure from stored dumps: drawings with a standard found
  / drawings with a non-empty `title_block`. Dumps that hold no title block are
  counted as `not_measured`, never as "not found".

### 3.6 Measurement (`app/eval/reparse.py`, `score --reparse-check`)

* The existing gate stays first: with `names=BASELINE`, `identical == n_pairs`.
* **Per-rule breakdown**: for each new rule, re-parse with `BASELINE + (rule,)`
  and report `touched` (rows whose fields change), `would_fix`, `would_break`.
* **`unflagged`** per rule: rows where `no_tolerance` held under the baseline
  parse and not under the rule, split `unflagged_correct` / `unflagged_wrong`
  against gold. `unflagged_wrong` is the damage counter (each is a new silent
  error); `touched > 0` shows it can move.
* Keys are namespaced (`conventions:<rule>:would_fix`) so the digest-key
  pre-commit trap (§5) never fires.

Then one `score --reapply-policy` with `ACTIVE`, against `r5-control` (dev) and
`r5-controltest` (test): escaped_error, auto-accept precision, delivered
precision, cost. These are DERIVED and quoted as such.

## 4. Procedure

1. Register predictions per rule in
   `docs/plans/2026-11-27-value-conventions-registration.md` before any
   pricing: `single_tolerance` fixes ≥ 1 row on some split and breaks 0
   (today's output is wrong by construction); `min_limit` / `max_limit` /
   `edge_break` touch few rows; `would_fix` near 0 is possible if gold applies
   the conventions inconsistently and does NOT block shipping.
2. Price on train (`r3-trainpredict` dumps), then dev, then test.
3. Per rule: ship by default. A non-zero `would_break` or `unflagged_wrong` is
   inspected by field signature (counts only); if that cannot tell gold
   inconsistency from a real fault, the operator inspects the rows with the
   operator-only review deck. A rule found faulty is removed from `ACTIVE`, not
   patched in place after its price was seen (§4: not eligible on that split).
4. Log counts and the decision per rule in `EXPERIMENTS.md`.

## 5. Side effects, stated so nobody is surprised

* `/api/read_region` (scan rectangle) goes through `parse_value`, so manual adds
  get the same columns.
* `targets.render_target` verifies through `parse_value`; the rules change which
  gold rows are renderable as training targets. `--reparse-check` cannot see
  that path (CLAUDE.md §2); no training is planned, so it is noted, not priced.
* The review UI needs no change; MIN/MAX/edge-break rows arrive with filled
  columns and no longer carry `no_tolerance`.

## 6. Tests (TDD, one task one commit)

* `tests/test_conventions.py`: each rule fires on its shape and does NOT fire on
  symmetric, two-sided, "+x 0" MAX, and GD&T reads; `edge_break` and
  `single_tolerance` never both fire; `BASELINE` reproduces today's
  outputs on the existing parser test strings.
* `tests/test_parser.py`: Angle via "°" (with and without ±), ⌓ → Surface
  profile, radius MAX still O 0 via `max_limit`.
* `tests/eval/test_normalize.py`: new values are keys; scored-row set unchanged.
* `tests/eval/test_reparse.py`: per-rule breakdown and the `unflagged` split on
  synthetic dumps; baseline gate still `identical == n_pairs`.
* `tests/test_excel.py`: general-tolerance row present, empty when not found,
  present with an empty title block.
* `tests/test_*review*` / config tests: `conventions` recorded iff
  `ACTIVE != BASELINE`.
