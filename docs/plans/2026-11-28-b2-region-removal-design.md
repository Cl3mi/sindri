# B2: remove every balloon inside a drawn region — design

Feedback round 1, sub-project B2 (B1 = never-balloon rules, shipped
2026-11-28; text-note recall moved to D). Settled with the operator on
2026-11-28 in a brainstorm, one question at a time.

## 1. Why

The client named two cases where a whole AREA of the drawing must lose its
balloons, which no per-row rule can express:

* **A second article** on the same drawing that is not being inspected. One
  feedback drawing had a frame drawn around roughly thirty of our balloons
  with the remark that these surplus stamps must be removable.
* **The material table**, from which only material, coating and weight may be
  taken. Another feedback drawing had a large X over every balloon we placed
  in that table.

Today the reviewer deletes such balloons one at a time, each with its own
reason prompt. B2 adds a reviewer-UI tool: draw a rectangle, see what it
catches, pick why, and all of it goes in one undoable step.

B2 changes no pipeline output, so it needs no pricing.

## 2. Decisions (operator, 2026-11-28)

| Question | Decision |
| --- | --- |
| Material-table exception | **None.** The region removes everything inside; the reviewer re-adds the core rows (scan tool) or draws a tighter region. One rule, no hidden exceptions. |
| What is "inside" | The **centre of the anchor box** (`target_region`) lies in the region, edges inclusive; a row with no anchor falls back to its bubble (`balloon_xy`). The anchor is what the article or table owns: a bubble parked outside the frame still goes, and a neighbour's long leader into the frame does not drag it in. |
| Tray suggestions inside | **Removed too.** The region means "nothing here is inspected". |
| Reason | **Required, one of two**, picked on the preview card: `other_article` ("Second article"), `excluded_table` ("Table · not inspected"). They point at different levers. |
| Journal shape | **One new event `delete_region`** carrying the box, the explicit ids and the reason (approach A). Rejected: N `delete_row` events from one compound op (would teach `journal.js` and retract multi-event ops, and loses the box); a `region` tag on `delete_row` (same, plus N undos). |
| Commit flow | **Preview, then the reason commits.** Nothing is journaled until a reason is picked; Esc cancels without a trace. Rejected: apply-at-once with a late reason (a mis-drawn region flashes away, and a region could reach grading without a reason). |
| Precision in the C2 digest | **Kept in**, unchanged definition, plus `*_excl_region` figures beside it. |

## 3. Journal contract

### Event

```json
{"seq": 17, "type": "delete_region", "box": [x0, y0, x1, y1],
 "ids": ["r3", "r9", "s2"], "reason": "other_article"}
```

* `box`: page-image pixels, the same frame as `move_target`; four finite
  numbers, `x0 < x1`, `y0 < y1`. Recorded for grading and audit only.
* `ids`: a **non-empty** list of strings — balloons and suggestions alike,
  deduped by the UI (`opBulkReview`'s lesson: a dup id once caused 124 replay
  mismatches). Membership is decided ONCE, in the browser, at preview time;
  replay never recomputes it from the box, so it cannot drift from what the
  reviewer saw.
* `reason`: **required**, from a new closed set
  `REGION_REASONS = {"other_article", "excluded_table"}`.

`REGION_REASONS` is a separate vocabulary from `DELETE_REASONS`: the
single-balloon delete card must never offer "Second article", and a
`delete_row` must never carry a region reason. `validate_event` refuses a
`DELETE_REASONS` key on a `delete_region` and vice versa.

### Python (`app/review/`)

* `journal.py`: `EVENT_TYPES` gains `delete_region`; `REGION_REASONS`
  defined beside `DELETE_REASONS`; `validate_event` checks the shape above.
  `net_events` and retract need no change: one op, one event, one undo.
* `replay.py`: `delete_region` pops each id (an id already gone is a no-op,
  as `delete_row`). `ReviewStore.progress` and seal go through `replay`, so
  progress counts and seal mismatches follow with no further change.

### JS (`app/static/js/`)

* `state.js`: `opDeleteRegion(box, ids, reason)`. `do()` removes the rows
  with those ids (deduped) and keeps them; `undo()` pushes them back and
  renumbers; the selection (and `anchorId`) is cleared if its row was
  removed; `describe()` = "remove N balloons (region)". `opFromEvent`
  restores it.
* `region.js` (new): pure `rowsInRegion(rows, box)` — anchor-centre rule with
  the bubble fallback, edges inclusive, returns balloons and suggestions —
  plus the preview session logic (§4).
* `reasons.js`: `REGION_REASONS` and its labels; `tests/js/reasons.test.mjs`
  pins the mirror against `journal.py`.
* `tests/js/fuzz_journal.mjs` generates `delete_region` events, so
  `tests/review/test_journal_replay_parity.py` exercises the JS↔Python
  contract for the new type.

## 4. Reviewer UI

### Mode

* Toolbar button **"Remove region"** beside Add, shortcut **X** (free today;
  the client's own gesture was an X). Tooltip and help overlay list it.
* A third canvas mode. Add, Pan and Remove-region are mutually exclusive:
  `toggleAdd` / `setPan` become one `setMode()` so no two can be active.
* Reuses the add-mode rubber band, styled red and dashed. Alt/Space-pan and
  middle-button pan still win, as in add mode.
* **One-shot**: the mode turns off after a commit or a cancel. It is
  destructive, and a drawing usually needs one region.

### Preview → commit

1. Mouseup with a box of at least 4 × 4 plan px (the scan threshold):
   `rowsInRegion` computes the members.
2. **None**: toast "No balloons in this region"; nothing journaled; the mode
   stays on so the reviewer can redraw.
3. **Some**: the region box stays drawn, members get a `region-doomed` class
   (red ring; suggestions keep their violet dashed look, ringed as well), and
   a card anchored at the region reads
   **"Remove N balloons + M suggestions"** (the suggestion part omitted when
   M = 0) with **[1] Second article**, **[2] Table · not inspected**,
   **[Esc] Cancel**.
4. Picking a reason (click, or `1` / `2`) runs
   `apply(opDeleteRegion(box, ids, reason))` with the ids captured at preview
   time, filtered to those still present, and toasts
   "Removed N balloons — Ctrl+Z restores them". If none is still present the
   commit is a no-op.
5. Cancel, Esc, a click outside the card, a session switch or close, or any
   other op reaching the `op` bus drops the preview without trace.

The card is its own small component: pure logic in `region.js`, DOM in the
viewer. It is NOT `reasons.js`'s `openReason`, which applies at once and takes
a late pick — the opposite of this flow. It borrows that card's look and
`classifyKey` for the digit keys (plain digits outside an editor, Alt+digit
anywhere).

### Guards

* `state.readOnly` (another tab holds the writer): the button is disabled and
  `X` does nothing; `apply()` refuses anyway.
* Campaign instances (`SINDRI_CAMPAIGN_ONLY`): no new `/api` route — the
  change travels as a journal event on the existing `/events` route — so
  `tests/test_api_campaign.py`'s route classification is unaffected.

## 5. Grading and the C2 digest

### `app/review/grading.py`

* `_last_reasons` reads `delete_region`: every id in it gets the region
  reason as its `delete` reason and `region: True`.
* The grade itself is unchanged: `phantom` for a balloon,
  `suggestion_deleted` for a tray row, each with the region reason, and the
  graded record gains `region: bool` (False for every other row).
* `_grade_scans`: a scanned row removed by a region is `deleted` with the
  region reason (its `deleted` set includes `delete_region` ids).

### `app/eval/campaign_grade.py`

* `_phantom_reason` accepts `REGION_REASONS` keys (today an unknown key
  becomes "other").
* Two `EXACT_LEVERS` entries:
  `phantom:other_article` → "article boundary (future auto-region arm)",
  open; `phantom:excluded_table` → "ballooning policy: table regions", open.
* Digest block `regions`: `n` (region events), `by_reason`, `balloons`,
  `suggestions` — counts and closed words only, never the box.
* `precision` and `unflagged_precision` keep their definitions (a
  region-removed balloon was delivered and the client had to delete it, as
  with every phantom). Beside them: `precision_excl_region` and
  `unflagged_precision_excl_region`, the same ratios with region-removed
  balloons left out of the denominator. The region counts join the
  partition check, so every ratio still reconciles from counts in the digest.
* `digest_scan` must stay clean on the new keys.

## 6. Testing

TDD; every new test is shown to fail on the code before it.

* Python: `tests/review/test_journal.py` (shape; refusals for empty ids,
  inverted or non-finite box, missing or unknown reason, a delete reason on a
  region and a region reason on a `delete_row`), `test_replay.py`,
  `test_store.py` (progress and seal after a region delete, and after its
  retract), `test_grading.py` (phantom and suggestion_deleted with the region
  reason and `region: True`; scan outcome), `tests/eval/test_campaign_grade.py`
  (levers, `regions`, `*_excl_region`, partition), `test_digest_scan.py`.
* JS (node, run inside pytest): `tests/js/region.test.mjs` (membership: anchor
  centre, bubble fallback, inclusive edges, suggestions; preview session:
  cancel, digit commit, vanished ids filtered), `state.test.mjs`
  (`opDeleteRegion` do / undo / event / dedup / selection), `reasons.test.mjs`
  (mirror), `fuzz_journal.mjs` (new type); the parity test stays green.
* Optional browser test (`tests/browser/`, skips without Chromium): draw,
  preview, pick 1, count, Ctrl+Z restores.
* All test values are synthetic. Nothing from `feedback/` enters a test or a
  doc.

## 7. Out of scope

* Suggesting the region automatically (`boxes.find_plain_rectangles` already
  drops detections inside plain drawn rectangles, `extract.py`): a pipeline
  change, so a separate priced arm.
* Keeping material/coating/weight rows inside a region (decided: remove all).
* Regions on later pages (scope is single-sheet drawings).
