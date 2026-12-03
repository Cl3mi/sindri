# Review loop: keyboard navigation through values — design (2026-12-03)

**Why.** The operator rehearsed the client review app on four re-ballooned drawings
(`feedback/reballoon/rehearsal-manifest.json`, campaign `rehearsal-1`) and stopped
before grading: stepping through the values is too slow. Today there is no
row-to-row navigation at all. A value is reached by clicking its balloon or table
row; the arrow keys nudge the selected balloon; `Y` accepts every visible row at
once; Delete opens the reason card. The operator wants to press next/previous and
quickly adjust, delete or accept the value in front of them. Grading the
rehearsal waits on this.

**Decisions (operator, 2026-12-03).** Next follows the TABLE ORDER UNDER THE
CURRENT FILTER (and search); ↓/↑ AND J/K both navigate; the reason card stays and
ONE DIGIT picks the reason, then commits.

## 1. Behaviour

**Current value** = the existing selection (`state.selectedId`). Clicking a
balloon or a row and using the keys therefore stay in sync; no new state.

**Navigation list** = `state.rows.filter(isVisibleRow)` in `state.rows` order:
exactly the rows the table shows, by the predicate the table itself uses
(`state.js`'s `isVisibleRow`), so the two cannot disagree.

| Key (outside a cell editor) | Effect |
|---|---|
| ↓ or J | select the next row of the list; with nothing selected, the first |
| ↑ or K | select the previous row; with nothing selected, the last |
| Enter | accept the current row, then select the next |
| E or F2 | edit: focus the current row's nominal cell, text selected |
| Delete / Backspace | (unchanged) reason card; a digit deletes, then select the next |
| Alt+arrows | nudge the balloon (what plain arrows did before; Shift = ×10) |

At either end of the list the selection stays and the status line says
"first" / "last". An empty list does nothing.

**Accept** reuses the existing rules, one row at a time: a flagged or unchecked
row → OK (`opBulkReview([id], true)`); a suggestion → confirmed
(`opConfirmSuggestions([id])`) only when the Suggestions filter is active, as
`acceptTargets` already rules; anywhere else Enter on a suggestion only moves on.
On a row that is already OK (reviewed, or never flagged and already accepted)
Enter applies NO op and only moves on, so a fast run of Enters never journals
duplicates. An unflagged row that is not yet accepted IS accepted: that is the
explicit confirmation grading counts.

**"Next" after an action** is computed from the list as it was BEFORE the action:
the row after the acted-on one. Under the Review filter an accepted row leaves the
view, and the reviewer must land on what was below it, not jump back to the top.
After a delete the same rule applies (the deleted row is gone).

**Edit** focuses the nominal cell (`td[data-id][data-field="nominal"]`) and selects
its text. Native Tab / Shift+Tab move through the contentEditable cells (type,
nominal, upper, lower); Enter saves through the existing cell handler, the
reason card opens as today, a digit picks the reason, and the selection STAYS on
the row, so the next Enter accepts it and moves on.

**The view follows.** On every move the table row scrolls into view (existing
`scrollIntoView`, nearest) and the drawing pans to centre the balloon
(`viewer.flashAndCenter(id)`, which already exists and keeps the zoom).

**Status line** in the review bar: `12 / 48 · ↓/J next · Enter accept · E edit ·
Del delete`. The `?` help lists the new keys.

**Untouched:** `Y` (bulk accept), 1–4 (filter pills), `/` (search), Space (pan),
A/H/X/W/F (modes, fit), +/−/0 (zoom), Escape. While the reason card is open its
capture-phase handler takes the digits, exactly as today. Every key above is
ignored while a cell, input or select has focus (`isEditing`).

## 2. Structure

* `app/static/js/reviewloop.js` (new):
  * pure: `navList(rows, isVisible)`, `stepId(list, currentId, dir)` (dir ±1,
    clamps at the ends, picks first/last when nothing is selected),
    `nextAfter(listBefore, actedId)`; and `keyAction(e, editing)` mapping a
    keydown to `next | prev | accept | edit | nudge | null`.
  * glue: `initReviewLoop()` binds one keydown listener, performs the action
    with the existing ops / `openReason`, selects, centres, updates the status.
* `viewer.js`: plain arrows no longer nudge; Alt+arrows do. Its Delete path calls
  the loop's "advance after commit" so delete-then-next works from the keyboard
  and from the balloon alike.
* `shortcuts.js`, `ui.js` (help) and the review bar markup: the status line and
  help text.

**No journal, server or API change.** Every action is an op that already exists,
so undo/redo, the journal, sealing, `replay.py` parity and C2 grading are
untouched, and no `/api` route is added (the campaign-only allowlist in
`test_policy.py` is unaffected). One consequence for grading, intended: Enter on an
unflagged row is an explicit accept, so `confirmed_explicit` rises and the
explicit-only precision bounds tighten.

## 3. Tests

* `tests/js/reviewloop.test.mjs` (node, run inside pytest): list order equals
  `state.rows` filtered; `stepId` at both ends, with nothing selected, on an empty
  list, when the current row is no longer visible (steps from its old position);
  `nextAfter` when the acted row leaves the filter and when it was last;
  `keyAction` for every key, `null` while editing, Alt+arrow = nudge, plain arrow
  = navigate.
* `tests/browser/test_review_loop.py` (Playwright; skips without Chromium):
  on a seeded review, ↓ selects row 1 and centres it; Enter under the Review
  filter accepts it and selects the former row 2; Delete then a digit deletes and
  advances; E, typing, Enter, digit edits the nominal and stays; Alt+→ moves the
  balloon, plain → does not.

## 4. Out of scope

A one-value focus panel, sticky or skippable reasons, auto-zoom to the callout,
and per-field shortcuts. Each can follow if the rehearsal grading asks for it.
