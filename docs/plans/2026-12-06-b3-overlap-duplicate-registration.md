# B3a: overlapping duplicate balloons — registration (2026-12-06)

Written before any measurement. Round-2 finding **U**
(`2026-12-01-feedback-round2-plan.md` §1): "two or three balloons on one value (5
instances in one drawing)". Overlapping detect tiles return the same callout twice, with
slightly different boxes. `contained_duplicate` (stage 1) catches only a box wholly
inside a bigger one whose text it repeats.

B3 also covers **X** (balloons inside ruled tables). That needs the page image (grid
cells), which pricing from stored dumps cannot see, so it is a separate arm (B3b) with
its own registration.

## 1. Not a re-run of `repeated_value_nearby`

September rejected `repeated_value_nearby` (4/6 weightings on train, failed test). It
drops an identical read anywhere within `NEAR_HEIGHTS` box heights. That reaches two
REAL callouts with the same value side by side (a symmetric part), which the client may
balloon twice. This rule requires the boxes to OVERLAP: one callout seen twice, never
two callouts.

## 2. The rule `overlap_duplicate`

A row `c` is dropped when another row `o` satisfies all of:

* the boxes overlap: intersection ≥ 0.5 × the SMALLER box's area;
* same `kind` and the same non-empty `nominal`. For `gdt` rows, whose nominal is "0"
  by parser construction, the full read must agree (`_same_read`), so two different
  frames never collide;
* `o` ranks above `c`: higher confidence, then the larger box, then the box further up
  and to the left (smaller `y0`, then `x0`). Rows identical on all of these keep both,
  the drop rules' existing tie convention (Amendment 1);
* `o` is itself the top-ranked row among the overlapping same-value rows around it
  (local maximum). A chain of three never drops all of them.

**Placement:** a new drop stage 4 after B1's stage 3, sending dropped rows to the TRAY
(still shown, confirmable, never exported unconfirmed). A wrong drop costs a click,
not a lost value.

## 3. Pricing

`score --class-check --class-rules overlap_duplicate`. The base is a PINNED copy of
TODAY'S shipped policy:
* flags `nondim_kind`, `no_tolerance`, `limit_filled`, `material_core`;
* stages 1–3 as active on 2026-12-06.

This is not B1's pinned base, which predates stage 3. The B1 candidates keep their own
base, and a run mixing the two families is refused.

Runs, `--reapply-policy`, scoped:
* train `r3-trainpredict` (selection);
* dev `r6-d1`;
* test `r5-controltest`.

## 4. Keep rule (binding; every split; select on train, confirm dev, then test)

1. delivered precision does not fall;
2. matched (auto-accept) precision does not fall;
3. `escaped_error` does not rise;
4. false detections fall wherever the rule fires (≥ 1 firing);
5. **`missed` rises by at most 1, measured AFTER re-scoring.** B1's "collateral" clause
   counts a dropped row that was matched in the control as lost. For a duplicate, the
   surviving twin usually re-pairs with the same gold row, so only the re-score tells a
   real loss from a swap. Collateral buckets are still reported, as a diagnostic.

No cost clause (cost reported) and no weightings clause (CLAUDE.md §2: that clause
penalises any rule that returns correct rows to review).

A split where the rule never fires passes vacuously on 1–3 and 5. It is reported as
"not exercised", as B1 did for `note_number_list` on test.

## 5. Expectation, stated so it can be wrong

* Fires on 5–25 rows per split. Most are false detections (the second box of a pair)
  or swaps that re-pair.
* False detections fall by about the number fired. `missed` changes by 0.
* Precision: delivered precision rises slightly where an unflagged twin was a false
  detection, and is unchanged elsewhere.
* If it fires 0 times on train, the duplicate artefact is gone since D1 (larger detect
  token budget, salvage) or `contained_duplicate` already covers it, and U is closed
  without a rule.

## Amendment 1 (2026-12-06, before any code or measurement)

The tie-break first read "then the lower `pos`". `pos` is assigned AFTER the drop rules
run in the pipeline, and `tests/test_policy_rules.py::test_drop_rules_do_not_depend_on_pos`
pins that no rule may read it: the pipeline's call and a reloaded dump would disagree,
and the offline price would stop being exact. The tie now breaks on the box position;
a complete tie keeps both rows.

## Amendment 2 (2026-12-06, before measurement): what stage 2 already removes

Found while writing the tests, on synthetic rows. Stage 2's `tight_cluster` sends EVERY
unflagged box whose centre lies within 50 px of another box to the tray, both
members of a close pair. So an unflagged twin pair close together is ALREADY in the
tray, the real one with it, before this rule runs. The rule therefore reaches:
* FLAGGED twins, which `tight_cluster` ignores;
* unflagged twins whose centres are more than 50 px apart while still sharing half the
  smaller box (wide boxes shifted along their length).

The rule and the keep rule are unchanged. The expectation in §5 is revised DOWN to
**0–10 firings per split, mostly flagged rows**. Because flagged rows do not count in
delivered precision, expect delivered precision UNCHANGED and false detections down by
the number fired.

A separate question this raises, NOT priced here: `tight_cluster` also trays the REAL
member of an unflagged close twin pair. A dedupe that kept the better twin before
stage 2 would return it as a balloon. That would be a stage-1 change, with its own
registration.
