# Value-column conventions (feedback sub-project A) — design

Date: 2026-11-27. Status: approved in brainstorm; revised the same day while
writing the plan (§7 lists what changed and why).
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

### 3.1 `app/pipeline/conventions.py` (new, stdlib + models only)

An ordered tuple of named rules, `RULES: Tuple[Tuple[str, Rule], ...]`, each
`fn(c: Characteristic, body: str) -> None` mutating the parsed row. `body` is
the cleaned read with its Ø/R prefix stripped (the variable of that name in
`parse_value`). `apply(c, body, names)` runs the named rules in `RULES` order.
`parse_value(raw, hint="", conventions=None)` calls it as its last step on the
plain-dimension path; `None` means `ACTIVE`. The reference, material, note,
theoretical and GD&T paths return before it, and the GD&T path already produces
nominal 0 / O = zone / U = 0, the client's convention for flatness and
perpendicularity.

| Rule | Fires when | Result (nominal / O-TOL / U-TOL) |
|---|---|---|
| `angle_type` | "°" in `body` and the type is Distance | type `Angle`; values untouched |
| `edge_break` | at least one signed number and NO unsigned one (ISO 13715 shape `-0,3`) | nominal 0; one value → placed by its sign, other side 0; two → "+" to O, "-" to U, same sign first-to-O |
| `single_tolerance` | exactly one signed number AND at least one unsigned one | `5 +0,1` → 5 / 0,1 / 0; `5 -0,1` → 5 / 0 / -0,1 |
| `min_limit` | word `MIN` in `body`, both tolerances empty | O empty / U 0 |
| `max_limit` | word `MAX` in `body`, both tolerances empty | O 0 / U empty |
| `radius_max` | BASELINE only: today's `parser.py:156-158`, Radius + "MAX" | O 0 |

Rules decide from the TOKENS of `body`, not from the fields the parser filled:
for a lone `-0,1` today's parser writes it into `upper_tol` (`parser.py:137-138`,
`_strip_sign` strips only "+"), which is the O-TOL bug the client saw.
`edge_break` and `single_tolerance` have disjoint conditions (unsigned count
0 vs ≥ 1), so no input fires both; a test pins that. The existing "+x 0" MAX
shape (`parser.py:145-149`) already yields x / 0 and `single_tolerance` gives
the same answer for it.

`BASELINE = ("radius_max",)` is the FROZEN pre-change behaviour, mirroring
`_BASELINE_CROP_KNOBS`. `ACTIVE = ("angle_type", "edge_break",
"single_tolerance", "min_limit", "max_limit")`; `max_limit` covers radii too.
The parser's flatness block (`parser.py:151-154`) is unreachable — a
`flatness` hint returns in the GD&T branch — so it is left where it is and is
not a rule.

### 3.2 Surface profile symbol (`app/pipeline/parser.py`)

`"⌓": "Surface profile"` is added to `_GDT_SYMBOLS`. This is GD&T-path type
detection, not a rule; its effect shows only in the `--reapply-policy` totals.

### 3.3 Scoring vocabulary (`app/eval/normalize.py`)

`CHAR_TYPE_SYNONYMS` gains `angle` → `Angle` and `winkel` → `Angle`. Both words
are already in `_DIMENSION_WORDS`, so the pinned size (59) and `n_gold` do not
move. Surface profile needs NO entry: an unmapped label compares as a
casefolded string, so gold "Surface profile" already equals the new constant,
and the German words (`flächenprofil`) are not in `_DIMENSION_WORDS` — adding
them would change which gold rows are scored. "winkligkeit" stays unmapped
(angularity, not angle). The "DELIBERATELY NOT MAPPED" comment is updated for
`winkel`/`angle`.

### 3.4 Recording (`app/pipeline/review.py`)

`active_review_policy()` adds `"conventions": list(conventions.ACTIVE)` whenever
`ACTIVE != BASELINE`. Every dump predicted after this change then differs in
`RunConfig` from every stored one, so `_reusable_dump` cannot reuse across the
change (the trap CLAUDE.md §5 records twice).

### 3.5 General tolerance in the export

* `app/pipeline/tolerance_standard.py` (new, stdlib only, so the eval package
  can import it without cv2): `find_standard(fields) -> str` returns the first
  title-block cell (value, then label) naming a general-tolerance standard —
  ISO 2768 (with or without DIN, any class suffix such as `-mK`), DIN 7168,
  ISO 22081 — as printed. No match → `""`. Named apart from
  `app/eval/general_tolerance.py`, the killed fill experiment, which the
  pipeline must never import.
* `app/excel.py`: whenever `title_block is not None`, the "Title Block" sheet
  is written and row 2 is `General tolerance | Allgemeintoleranz | <value>`,
  empty when none was found, never a guess. With `title_block=None` (a caller
  with no title-block data) the sheet is still omitted. The batch export always
  passes a list, so every exported workbook carries the row.
* Coverage, counts only, in the `--reparse-check` output: drawings with a
  standard found / with a non-empty `title_block` but none found / with no
  title block (`not_measured`, never counted as "not found").

### 3.6 Measurement (`app/eval/reparse.py`, `score --reparse-check`)

The existing output is unchanged except that its fresh parse now uses
`conventions=BASELINE`, so the `identical == n_pairs` gate keeps its meaning.
A new key `conventions` holds, per rule in `ACTIVE` plus `"all"`:

* `touched`: rows whose parse under `BASELINE + (rule,)` differs from the parse
  under `BASELINE` (both FRESH, so older parser drift in a dump cannot leak in);
* `would_fix` / `would_break`: correctness against gold flips between those two
  parses;
* `unflagged_correct` / `unflagged_wrong`: rows `no_tolerance` flags under the
  baseline parse and not under the rule, split by correctness after the rule.
  `unflagged_wrong` is the damage counter (each one is a new silent error).

Keys are namespaced (`conventions:<rule>:would_fix`) so the digest-key
pre-commit trap (CLAUDE.md §5) never fires.

Then one `score --reapply-policy` with `ACTIVE`, compared against `r5-control`
(dev) and `r5-controltest` (test): escaped_error, auto-accept precision,
delivered precision, cost. DERIVED, and quoted as such.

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
   patched in place after its price was seen (CLAUDE.md §4).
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
  symmetric, two-sided and GD&T reads; `edge_break` and `single_tolerance`
  never both fire; `parse_value(..., conventions=BASELINE)` reproduces today's
  outputs.
* `tests/test_parser.py`: existing tests pass unchanged (radius MAX via
  `max_limit`), ⌓ → Surface profile.
* `tests/eval/test_normalize.py`: `angle`/`winkel` map to `Angle`; the pinned
  `_DIMENSION_WORDS` size stays 59.
* `tests/eval/test_reparse.py`: per-rule breakdown, `unflagged` split and
  standard coverage on synthetic dumps.
* `tests/test_tolerance_standard.py`, `tests/test_excel.py`: standard found /
  not found; general-tolerance row present, empty when not found, present with
  an empty list, sheet omitted with `None`.
* `tests/test_extract_policy.py`: `conventions` recorded.

## 7. Revisions while planning (2026-11-27)

* `flatness_value` dropped as a rule: the code it would move is unreachable.
* Angle detection moved from the parser into the rule list (`angle_type`), so
  it is measured per rule like the rest.
* Scoring vocabulary: only `angle`/`winkel`; surface profile needs no entry and
  new German words would move `n_gold`.
* The reparse breakdown compares two FRESH parses, not a fresh parse against
  stored fields, because older train dumps predate later parser fixes.
* The general-tolerance helper lives in a new stdlib-only module, not in
  `title_block.py` (which imports cv2), so the eval coverage count can use it.
