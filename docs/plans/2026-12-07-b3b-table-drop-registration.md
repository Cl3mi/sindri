# B3b: balloons inside ruled tables — registration (2026-12-07)

Written before any measurement. Round-2 finding **X** (`2026-12-01-feedback-round2-plan.md`
§1): balloons inside ruled tables. The client crossed out a whole material table except
material, coating and weight (7 positions), and a table at top left carried 7 balloons.
Only the title block is masked before detection, so other ruled tables are read as
callouts.

## 1. Table regions (gold-free, from the page image)

`app/pipeline/tables.py::table_regions(image)`:
* Cells are the closed rectangles `boxes._find_rectangles` finds (min side 12 px, each at
  most 5% of the page).
* Two cells are NEIGHBOURS when they share an edge: side by side with equal top and
  bottom, or stacked with equal left and right, all within 4 px.
* A table is a connected group of neighbours with **≥ 6 cells, ≥ 3 distinct rows and ≥ 2
  distinct columns**. Its region is the union of its cells.

A GD&T frame is one row of cells and never qualifies. Two frames stacked make 2 rows
and do not qualify either.

## 2. The rule `in_table`

A scored row whose box CENTRE lies inside a table region is dropped to the TRAY,
except:
* rows the `material_core` flag recognises: material, coating, weight. The client wants
  these "99% of the time", from the table or elsewhere;
* `gdt` rows.

As stage 4, after the shipped policy. A wrong drop costs a confirm click, not a value.

## 3. Pricing

`score --table-check --pdfs … --table-out <digest>` (kind `table-check-digest`):
* renders each scored original at the dump's scale (`scale_mismatch` / `page_mismatch`
  refused, as the proposal check does);
* finds the table regions on the UNMASKED page;
* applies the rule to `class_check`'s pinned B3 control;
* re-scores, matching included.

Reported: tables found, documents with a table, rows fired by kind, rows exempted, and
the B3 keep rule (`class_check.passes_b3`). Runs on train `r3-trainpredict` (selection),
dev `r6-d1` and test `r5-controltest`, scoped.

## 4. Keep rule (binding; B3a's, unchanged; select on train, confirm dev, then test)

1. delivered precision does not fall;
2. matched precision does not fall;
3. `escaped_error` does not rise;
4. false detections fall;
5. `missed` rises by at most 1 after re-scoring.

## 5. Expectation, stated so it can be wrong

* Tables on 30–60% of drawings.
* Fires on 10–40 rows per split, most of them false detections, several unflagged:
  table cells are well-formed text that reads confidently, so stage 2 keeps them.
* Delivered precision rises where an unflagged table cell was delivered.
* `missed` changes by 0–1.

The risk this keep rule must catch is a HOLE TABLE (positions and diameters listed in
a grid) that the client does balloon. Clause 5 catches it.
