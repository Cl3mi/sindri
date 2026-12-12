# B3b (balloons inside ruled tables) — result (2026-12-07): PASSES, small, not yet shipped

Registration: `2026-12-07-b3b-table-drop-registration.md` (`73cd793`, before code and
measurement). Priced by `score --table-check` (`app/eval/table_check.py`; rule
`tables.table_drop`) against `class_check`'s pinned B3 base. Operator script
`feedback/b3/b3b.sh`. Digests: `docs/eval/b3b-{train,dev,test}.json`. DERIVED.

## 1. Against the keep rule

| | train (49) | dev (15) | test (11) |
|---|---|---|---|
| tables found / drawings with one | 173 / 49 | 47 / 14 | 34 / 10 |
| fired (to tray) | 5 (all flagged false) | **0** | 6 (5 flagged false, 1 flagged matched) |
| fired by kind | dimension 2, surface 2, theoretical 1 | — | dimension 4, theoretical 2 |
| exempt inside tables | material_core 1, gdt 4 | 0 | 0 |
| 1. delivered precision | 0.8866 = | 0.5316 = | 0.9583 = |
| 2. matched precision | 0.9663 = | 0.875 = | 0.9583 = |
| 3. `escaped_error` | 6 = | 6 = | 1 = |
| 4. false detections fall | 449 → 444 ✔ | not exercised | 110 → 105 ✔ |
| 5. `missed` ≤ +1 | 433 → 433 ✔ | 104 → 104 ✔ | 127 → 128 ✔ |
| verdict | **selected** | **not exercised** | **passes** |

* **Dev's digest says `passes: false`. That is the code's reading, not the registration's.**
  §4 makes clause 4 apply "wherever the rule fires (≥ 1 firing)" and calls a split
  without firings "not exercised". `class_check.passes_b3` applies clause 4
  unconditionally. The registration governs: dev is not exercised. The code should
  report "not exercised" for zero firings; that fix is a small follow-up.
* On test, one flagged MATCHED row went to the tray (`collateral_other`: a matched row
  that was already read wrong), and `missed` rose by that 1, within the bound. It stays
  visible and confirmable in the tray.

## 2. Reading

* **Tables are everywhere and almost empty of balloons.** About 3.5 tables per
  drawing: the title block and its sub-tables, revision and parts tables. Yet only 0–6
  rows per split sit inside one after the shipped policy, because the title block is
  masked before detection and drop stages 2–3 already remove most cell text.
  Registered expectation: 10–40 firings, tables on 30–60% of drawings. Firings came in
  far below; table prevalence far above (the title block counts).
* **What it buys is small:** about 5 flagged false balloons per split go to the tray.
  Delivered precision does not move, since every firing was a flagged row.
* **What it is for is the client's explicit request**, the crossed-out material table
  (X). Whether it reaches those exact positions would need the feedback drawings'
  marks, which were not registered as a clause here.

## 3. Shipping is an operator decision, with one real cost

**Status (2026-12-13): SHIPPED as registered** (branch `feature/b3b-ship-tables`): drop stage 4 after
stages 1-3 and the flags, tray destination, GD&T / `material_core` exempt. The fix below is built:
regions stored as `ExtractionResult.table_regions` (None on older dumps), `--reapply-policy` applies
the stage where they exist and reports `table_drop_not_measured`, `table_drop: "b3b-v1"` recorded in
RunConfig.extra / review header / campaign.json, and `export_share.refresh_result` applies it on its
own render. The predict run that measures it natively is still owed.

Shipping means:
* computing `table_regions` during extraction (the page image is there);
* applying `table_drop` as drop stage 4, with a tray reason;
* recording it in `RunConfig.extra`.

**The cost:** `--reapply-policy` re-derives policy from STORED dumps, which carry no
table geometry. Like the plain-rectangle filter (CLAUDE.md §2, D1), it then cannot
reproduce stage 4 on older dumps, and derived prices of later arms would silently omit
it.

The fix is to store the regions in `ExtractionResult` (as `views` / `title_box` are),
with None, never [], on dumps predicted before. Then `reapply` applies stage 4 where
regions exist and reports it unmeasured where they do not. That is a few hours of TDD
work plus one predict run to measure it natively.
