# Ballooning policy rules (feedback sub-project B1) — design

Date: 2026-11-28. Source: client feedback round 1 (`feedback/BRIEF.md` §B, §C,
git-ignored), the reader's per-balloon tables (`feedback/out/`), and the
2026-10-07 verifier dead end (CLAUDE.md §3), which concluded that the phantoms
left after drop stage 2 are the client's ballooning choices. The client has now
stated several of those choices. This document holds no client values or text.

## 1. Scope

B+C from the brief is split three ways (operator, 2026-11-28):

* **B1 (this spec)**: gold-free rules for the never-balloon classes, the
  material split, and a setting for bracketed dimensions. Priced like
  sub-project A.
* **B2 (own spec, later)**: a reviewer-UI tool that removes every balloon in a
  region (a second article on the sheet, the material table).
* **Text-note recall** (brief §C, second item) moves to D (detection).

Out of B1: the material table as a region (a dump stores no table geometry, so
no rule over it can be priced offline; B2), and view labels the reader turned
into an invented value (no text signature; D/E).

## 2. What the client's crossed positions look like in our exports

Checked against the four feedback tables (counts only here):

| class | crossed positions | what we exported |
|---|---|---|
| bracketed (reference) dimension | 3 | plain `Distance`, never `Reference` |
| count multiplier ("4x" beside a dimension) | 3 | `Distance`, small integer nominal, no tolerance |
| drawing revision / change-index marker | 4 | `Flatness` with no zone value (2), `Theoretical` with no nominal (1), `Material` one letter (1) |
| section / detail view label | 2 | `Distance` with no nominal (1), `Distance` with an invented toleranced value (1) |
| boxed note-number list | 1 | `Note` made only of numbers and commas |
| material-table cells | 7 | mixed kinds inside one table |

**Consequence:** the parser's `Reference` path (`parser.py`, a numeric value
inside parentheses) caught none of the three bracketed dimensions. Either the
read drops the parentheses or the crop clips them. Whether `raw_text` keeps
`(…)` and a trailing `x`/`×` is therefore UNKNOWN and is the first thing the
diagnostic (§5.1) measures. A rule keyed on a signature the dumps never carry
is dropped before registration.

## 3. Components

### 3.1 `app/pipeline/policy_classes.py` (new)

Pure text predicates over a raw read, no `Characteristic` dependency, so the
pipeline rules and the eval diagnostic share them:

* `is_bracketed(raw)`: the whole read is ONE parenthesised group holding a
  number (so "(1) (2)" and "R5 (2x)" are not).
* `is_count_multiplier(raw)`: a bare count, `4x` or `x4` (1-3 digits). A dimension that
  merely CARRIES a count ("4x R2,5") is not a multiplier.
* `is_single_letter(raw)`: one letter or a section label "A-A", optionally in
  parentheses or a triangle. Any digit disqualifies (M6 is a thread, R1 a
  radius), so a letter+digit revision index is deliberately not matched.
* `is_number_list(raw)`: two or more integers separated by commas/spaces and
  nothing else; a decimal written with a comma ("10,2") is NOT a list.
* `is_material_core(raw)`: material designation (Werkstoff numbers `1.xxxx`,
  steel/aluminium designations), coating words (verzinkt, beschichtet,
  eloxiert, lackiert, pulverbeschichtet, RAL nnnn, …) or a weight (number +
  `kg`/`g` not glued to a preceding token, Gewicht). The lexicon is a module constant with a comment per
  group.

### 3.2 `app/pipeline/policy_rules.py`

Candidate DROP rules. Unlike stage 2 they fire **whether or not the row is
flagged**: a never-balloon class is a balloon the client must delete either
way, and `nondim_kind` flags every `gdt`/`theoretical`/`note` row, so an
"unflagged only" condition would make four of these rules fire on nothing.
The price of that is recall on flagged rows, which §5's collateral counter
covers.

| rule | fires on |
|---|---|
| `reference_dim` | `dimension` row with `is_bracketed(raw_text)` — narrower than the parser's `Reference` path, which also takes "(1) (2)" |
| `count_multiplier` | `dimension` row with `is_count_multiplier(raw_text)` |
| `gdt_no_zone` | `gdt` row with no number read (empty `upper_tol`) |
| `theoretical_no_nominal` | existing rule; re-priced under §5's keep rule |
| `single_letter` | `theoretical` / `note` / `material` row with `is_single_letter` (material: reaches a FLAGGED one-letter marker, which `material_kind` cannot) |
| `note_number_list` | `note` row with `is_number_list` |
| `dimension_no_value` | `dimension` row with an empty `nominal` |

Candidate FLAG rule `material_core`: a `material` row with
`is_material_core(raw_text)`. The material split needs no change to
`material_kind`: that drop already fires only on UNFLAGGED rows, so flagging
the core rows first keeps them in the list for review, and every other
material-kind row (a one-letter revision marker included) still goes to the
tray. Since flags precede drops, ordering is already correct.

Rules that survive pricing become **`ACTIVE_DROP_STAGES[2]`**, a third stage,
so each stage stays judged on what the previous one left, as priced. Stage-3
drops land in the suggestion tray exactly like stage 2
(`extract._policy_with_suggestions` takes `dropped[1:]`).

**`DROP_REASONS`**: one human string per stage-3 drop rule (e.g. "bracketed
(reference) dimension — not ballooned by default; confirm to add"), checked
1:1 by a test like `FLAG_REASONS`, so a reviewer sees why a violet row is in
the tray. HOW it reaches the UI (the suggestion's `review_reasons` or a new
optional field) is decided in the plan after reading how `table.js`,
`viewer.js`, the journal replay and the grader treat suggestions; a new field
must default to `None`, never a plausible value (CLAUDE.md §4).

### 3.3 Setting `SINDRI_BALLOON_REFERENCE`

`0` (default) or `1`, validated at boot like the `SINDRI_BALLOON_*` settings,
documented in `docs/deploy/vps.md`. With `1`, `reference_dim` is removed from
stage 3, so bracketed dimensions ship as ordinary rows. The recorded
`drop_rules` in `RunConfig.extra` follows `active_drop_rules()`, so the setting
is visible in every run and `compare_runs` sees two settings as two configs.
Not priced: the default is the arm being priced; `1` is the client's opt-in.

### 3.4 Eval

* **Class diagnostic** (counts-only digest; a new `score` flag or an
  extension of `--policy-check`, decided in the plan): per candidate rule and
  split, rows fired by matched/false × flagged/unflagged, and the matched drops
  split into **policy-excluded** (the paired gold row carries the class's own
  gold label, e.g. `Reference`/`Klammermaß`) and **collateral** (everything
  else), with collateral further split by fully-correct × flagged. Plus
  raw-text SHAPE counts (has parentheses, ends in `x`/`×`, single letter,
  number list) over all rows and over matched rows. Keys namespaced, no values.
* **Feedback-drawing check** (operator-run, counts only): applies each rule to
  the run dumps that produced the four exports and joins by `pos` to
  `feedback/out/*.marks.json`'s crossed/uncrossed positions. Output per drop
  rule: `hit_crossed`, `misfire_remarked` (an uncrossed balloon the client
  commented on, e.g. "leave these out by default" without a cross; a human
  reads the remark) and `misfire_untouched` (no cross, no remark). Per flag
  rule: `on_crossed` (bad) and `on_kept` (the goal). If the rebuilt rows do
  not reproduce the exported table (nominal and type; client-edited yellow
  rows exempt) the part is `not_measured`, never a pass.

Both run on real data, so they are ONE operator script in a git-ignored
folder inside the worktree (the Bash tool cannot see the client root).

## 4. Data flow

read → parse (A's conventions) → flag rules (now + `material_core`) → drop
stage 1 (duplicates, vanish) → stage 2 (phantoms, tray) → **stage 3 (policy
classes, tray)** → numbering → export. Unchanged downstream: the scorer reads
`characteristics` only; `reapply_current_code` starts from
`characteristics + suggestions`; the tray is never exported unconfirmed.

## 5. Pricing (registered before any price is seen)

1. **Diagnostic** (§3.4) on train/dev/test. A rule that fires on 0 train rows
   is dropped before registration: a counter that cannot move falsifies
   nothing.
2. **Registration** `docs/plans/2026-11-28-ballooning-policy-registration.md`:
   per surviving rule, mechanism, predicted counts, keep rule.
3. **Pricing**: `score --class-check` (each candidate as stage 3 over a
   PINNED copy of today's policy) on `r3-trainpredict` / `r4-control` /
   `r4-controltest`; the r5 dumps lost their stage-2 drops before the tray
   existed, so `material_core` cannot be priced on them. After shipping,
   `--reapply-policy` confirms against the r5-based reports.
   Select on train, validate on dev, confirm on test. DERIVED throughout.

**Gold vs stated policy (operator, 2026-11-28): policy wins, reported.** Gold
comes from historical stamped drawings and is inconsistent on these classes,
so a matched row dropped as policy-excluded is reported, not charged as a
miss.

**Keep rule (binding), per rule, on each of train, dev, test:**
* delivered precision does not fall;
* auto-accept precision does not fall;
* `escaped_error` does not rise;
* false detections fall (flagged or not: that is the benefit for rules that
  fire on flagged rows, which precision cannot see);
* collateral drops of fully-correct rows (flagged or not) ≤ 1;
* feedback-drawing check: ≥ 1 `hit_crossed` and 0 `misfire_untouched`;
  each `misfire_remarked` is read against its remark and called in the
  result doc (`not_measured` is not a pass; the rule then needs an operator
  decision). For `material_core`: 0 `on_crossed`.

**No weightings clause and no cost clause** (`2026-11-27-limit-flag-registration.md`,
Result); cost is reported for information.

**`material_core`** is a flag, so delivered precision cannot fall by
construction. Reported: material/coating/weight rows returned from the tray
(now flagged) and the remaining material-kind drops. Gold scores Material but
not coating or weight (`normalize.CHAR_TYPE_SYNONYMS`), so a recovered
coating/weight row prices as a false detection; it is reported separately and
not charged.

## 6. Testing (TDD, synthetic pages and strings only)

* Predicates: positives and the near misses — "(R5)" vs "R5 (2x)", "4x R2,5"
  (a dimension, not a multiplier), "A-A" vs "A1", "201, 202" vs "10,2",
  a coating word inside a note sentence.
* Rules: fire only on the signature, on flagged and unflagged rows alike;
  `material_core` flags and `material_kind` then leaves the row alone.
* Stages: stage 3 sees only what stage 2 kept; its drops land in suggestions.
* `DROP_REASONS` 1:1 with the stage-3 rules.
* Setting: invalid values refuse the boot; `1` keeps a bracketed row and
  RunConfig's `drop_rules` lacks `reference_dim`.
* Diagnostic: partitions reconcile (fired = matched + false; matched drops =
  policy-excluded + collateral).
* Reviewers check that each new test would have FAILED on the old code.

## 7. Order of work

1. predicates + candidate rules, all INACTIVE;
2. diagnostic digest + feedback-drawing check + the operator script;
3. registration (after the diagnostic, before pricing);
4. pricing (operator script), result doc `2026-11-28-ballooning-policy-result.md`;
5. activate the survivors as stage 3, `DROP_REASONS`, the setting, docs;
6. EXPERIMENTS.md entry, CLAUDE.md §2 note.

Nothing ships before step 4 decides it.

## 8. Risks

* The parentheses/`x` may not survive the read at all (§2). Then
  `reference_dim` and `count_multiplier` fire on ~0 rows and are dropped at
  step 1; the classes stay a read-stage problem (D/E) or B2's manual removal.
* `gdt_no_zone` and `dimension_no_value` overlap failed rules from 2026-09-25
  (`no_digit`, `theoretical_no_nominal`). They are re-proposed only because the
  keep rule changed (policy-excluded is not charged) and their signatures are
  narrower; if collateral is above the bound they close again. `no_digit`
  failed for hitting matched FLAGGED rows, which these rules now also reach,
  so collateral on flagged rows is the counter to watch.
* Four feedback drawings are a small client-labelled set; a hit there is
  evidence of the mechanism, not of its rate.
