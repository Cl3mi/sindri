# Review Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Step through the review table's values from the keyboard (↓/↑, J/K) and accept (Enter), edit (E/F2) or delete (Del + one digit) the current value, the view following along.

**Architecture:** A pure module `app/static/js/reviewloop.js` holds every rule (list, stepping, next-after-action, accept plan, key mapping, status text) and is node-tested. DOM glue goes where the keys already live: `shortcuts.js` (navigation, Enter, E, status line) and `viewer.js` (Delete advances; nudge moves to Alt+arrows; a `selectAndCenter` helper). Only existing journal ops are used: no server, API or replay change.

**Tech Stack:** vanilla ES modules, `node --test` (run inside pytest by `tests/test_js_state.py`), Playwright browser tests (`tests/browser/`, skip without Chromium).

Spec: `docs/plans/2026-12-03-review-loop-design.md`. One deviation, for testability: the spec put the glue inside `reviewloop.js`; it goes into `shortcuts.js`/`viewer.js` instead, so `reviewloop.js` imports nothing and node can load it without a DOM.

---

### Task 1: The pure rules (`reviewloop.js`)

**Files:**
- Create: `app/static/js/reviewloop.js`
- Test: `tests/js/reviewloop.test.mjs`

- [ ] **Step 1: Write the failing tests**

```js
// Review loop (docs/plans/2026-12-03-review-loop-design.md): the rules that
// decide which value is next and what a key does, pinned without a DOM.
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { navList, stepId, nextAfter, acceptPlan, keyAction, statusText } =
  await import('../../app/static/js/reviewloop.js');

const ROWS = [
  { id: 'a', vis: true }, { id: 'b', vis: false }, { id: 'c', vis: true },
  { id: 'd', vis: true },
];
const IDS = ROWS.map((r) => r.id);
const VIS = new Set(['a', 'c', 'd']);

test('navList is the visible rows in table (state.rows) order', () => {
  assert.deepEqual(navList(ROWS, (r) => r.vis), ['a', 'c', 'd']);
});

test('stepId walks the visible rows and skips hidden ones', () => {
  assert.equal(stepId(IDS, VIS, 'a', 1), 'c');
  assert.equal(stepId(IDS, VIS, 'c', -1), 'a');
});

test('stepId with nothing selected picks the first (down) or last (up)', () => {
  assert.equal(stepId(IDS, VIS, null, 1), 'a');
  assert.equal(stepId(IDS, VIS, null, -1), 'd');
});

test('stepId stays put at either end', () => {
  assert.equal(stepId(IDS, VIS, 'd', 1), 'd');
  assert.equal(stepId(IDS, VIS, 'a', -1), 'a');
});

test('stepId steps from the old position of a row that left the filter', () => {
  // 'b' is selected but no longer visible (e.g. just accepted under Review).
  assert.equal(stepId(IDS, VIS, 'b', 1), 'c');
  assert.equal(stepId(IDS, VIS, 'b', -1), 'a');
  assert.equal(stepId(IDS, new Set(['a']), 'b', 1), null);
});

test('stepId on an empty list is null', () => {
  assert.equal(stepId(IDS, new Set(), 'a', 1), null);
});

test('nextAfter is the row after the acted one in the list from BEFORE the action', () => {
  assert.equal(nextAfter(['a', 'c', 'd'], 'c'), 'd');
  assert.equal(nextAfter(['a', 'c', 'd'], 'd'), null);
  assert.equal(nextAfter(['a', 'c', 'd'], 'x'), null);
});

test('acceptPlan: open rows are accepted, done rows only move on', () => {
  assert.equal(acceptPlan({ needs_review: true, reviewed: false }, 'all'), 'review');
  assert.equal(acceptPlan({ needs_review: false, reviewed: false }, 'all'), 'review');
  assert.equal(acceptPlan({ reviewed: true }, 'review'), 'skip');
});

test('acceptPlan: a suggestion is confirmed only inside the Suggestions filter', () => {
  assert.equal(acceptPlan({ suggested: true }, 'suggested'), 'confirm');
  assert.equal(acceptPlan({ suggested: true }, 'all'), 'skip');
});

const key = (k, mods = {}) => ({ key: k, ctrlKey: false, metaKey: false, altKey: false,
                                 shiftKey: false, ...mods });

test('keyAction maps arrows and J/K to navigation', () => {
  assert.equal(keyAction(key('ArrowDown')), 'next');
  assert.equal(keyAction(key('ArrowUp')), 'prev');
  assert.equal(keyAction(key('j')), 'next');
  assert.equal(keyAction(key('K', { shiftKey: true })), 'prev');
  assert.equal(keyAction(key('ArrowLeft')), null);
});

test('keyAction: Alt+arrows nudge the balloon, plain arrows never do', () => {
  assert.equal(keyAction(key('ArrowRight', { altKey: true })), 'nudge');
  assert.equal(keyAction(key('ArrowDown', { altKey: true })), 'nudge');
});

test('keyAction maps Enter, E and F2', () => {
  assert.equal(keyAction(key('Enter')), 'accept');
  assert.equal(keyAction(key('e')), 'edit');
  assert.equal(keyAction(key('F2')), 'edit');
});

test('keyAction ignores every key while editing, and modified keys', () => {
  assert.equal(keyAction(key('ArrowDown'), { editing: true }), null);
  assert.equal(keyAction(key('Enter'), { editing: true }), null);
  assert.equal(keyAction(key('k', { ctrlKey: true })), null);   // Ctrl+K = jump palette
  assert.equal(keyAction(key('j', { altKey: true })), null);
});

test('keyAction leaves Enter to a focused button', () => {
  assert.equal(keyAction(key('Enter'), { onButton: true }), null);
  assert.equal(keyAction(key('j'), { onButton: true }), 'next');
});

test('statusText shows the position in the list and the keys', () => {
  assert.equal(statusText(['a', 'c', 'd'], 'c'),
               '2 / 3 · ↓/J next · Enter accept · E edit · Del delete');
  assert.ok(statusText(['a'], null).startsWith('– / 1'));
});
```

- [ ] **Step 2: Run them to verify they fail**

Run: `node --test tests/js/reviewloop.test.mjs`
Expected: FAIL, `Cannot find module .../app/static/js/reviewloop.js`.

- [ ] **Step 3: Write the module**

```js
// Review loop (docs/plans/2026-12-03-review-loop-design.md): step through the
// values the table shows and act on the current one from the keyboard. Pure,
// and importing nothing, so node pins every rule; the DOM glue lives in
// shortcuts.js (navigation, Enter, E) and viewer.js (Delete, Alt+arrow nudge).

// The ids the table shows, in its own order (state.rows), by the predicate the
// table itself uses -- so the loop can never disagree with what is on screen.
export function navList(rows, isVisible) {
  return rows.filter(isVisible).map((r) => r.id);
}

// The id one step (`dir` = +1 / -1) from `currentId`. It walks the FULL row
// order, so a current row that has just left the filter still steps from where
// it was instead of jumping to the top. Nothing (or an unknown id) selected:
// the first visible row going down, the last going up. At an end: the current
// id if it is still visible, else null.
export function stepId(allIds, visible, currentId, dir) {
  if (!visible.size) return null;
  const i = currentId == null ? -1 : allIds.indexOf(currentId);
  if (i < 0) {
    const vis = allIds.filter((id) => visible.has(id));
    return dir > 0 ? vis[0] : vis[vis.length - 1];
  }
  for (let j = i + dir; j >= 0 && j < allIds.length; j += dir) {
    if (visible.has(allIds[j])) return allIds[j];
  }
  return visible.has(currentId) ? currentId : null;
}

// Where to land after acting on `actedId`: the row after it in the list as it
// was BEFORE the action. Under the Review filter an accepted row leaves the
// view, and the reviewer must land on what was below it, not back at the top.
export function nextAfter(listBefore, actedId) {
  const i = listBefore.indexOf(actedId);
  return i >= 0 && i + 1 < listBefore.length ? listBefore[i + 1] : null;
}

// What Enter does to `row`: 'review' (accept it), 'confirm' (a suggestion,
// only inside the Suggestions filter -- the rule acceptTargets already
// enforces) or 'skip' (already done: move on, journal nothing, so a fast run of
// Enters never records duplicates).
export function acceptPlan(row, filter) {
  if (row.suggested) return filter === 'suggested' ? 'confirm' : 'skip';
  return row.reviewed ? 'skip' : 'review';
}

const NAV = { ArrowDown: 'next', ArrowUp: 'prev', j: 'next', J: 'next', k: 'prev', K: 'prev' };

// 'next' | 'prev' | 'accept' | 'edit' | 'nudge' | null. Nothing while a cell,
// input or select is being edited (its own keys win), nothing with Ctrl/Cmd
// (Ctrl+K is the jump palette, Ctrl+Z undo). Plain arrows navigate; Alt+arrows
// nudge the selected balloon, which plain arrows used to do. Enter is left to
// a focused button, which it would otherwise click AND accept a row.
export function keyAction(e, { editing = false, onButton = false } = {}) {
  if (editing || e.ctrlKey || e.metaKey) return null;
  if (e.key.startsWith('Arrow')) return e.altKey ? 'nudge' : (NAV[e.key] ?? null);
  if (e.altKey) return null;
  if (NAV[e.key]) return NAV[e.key];
  if (e.key === 'Enter') return onButton ? null : 'accept';
  if (e.key === 'e' || e.key === 'E' || e.key === 'F2') return 'edit';
  return null;
}

export function statusText(list, currentId) {
  const i = list.indexOf(currentId);
  const pos = i < 0 ? `– / ${list.length}` : `${i + 1} / ${list.length}`;
  return `${pos} · ↓/J next · Enter accept · E edit · Del delete`;
}
```

- [ ] **Step 4: Run them to verify they pass**

Run: `node --test tests/js/reviewloop.test.mjs`
Expected: PASS, 15 tests.

- [ ] **Step 5: Commit**

```bash
git add app/static/js/reviewloop.js tests/js/reviewloop.test.mjs
git commit -m "Add the review loop's pure rules"
```
(body: why; trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`)

### Task 2: Viewer — `selectAndCenter`, Alt+arrow nudge, Delete advances

**Files:**
- Modify: `app/static/js/viewer.js` (imports at the top; `bindKeys()` Delete branch and nudge branch, ~lines 436-457; new export after `flashAndCenter`, ~line 775)

There is no node test for viewer.js (it needs a layout engine); Task 4's browser
tests cover this task, and Task 1 already pins the key mapping it uses.

- [ ] **Step 1: Add the imports**

```js
import { navList, nextAfter, keyAction } from './reviewloop.js';
```
and add `isVisibleRow, clearSelection` to the existing `./state.js` import if not
already imported (check the import block; `clearSelection` is exported by state.js).

- [ ] **Step 2: Nudge only on Alt+arrows** — replace the nudge block

```js
    // nudge selected: Alt+arrows (Shift = x10). Plain arrows step through the
    // values now (review loop, shortcuts.js).
    if (state.selectedId && keyAction(e) === 'nudge') {
      e.preventDefault();
      const step = (e.shiftKey ? 10 : 1) / zoom;     // step in plan pixels
      const row = state.rows.find((r) => r.id === state.selectedId);
      if (!row || !row.balloon_xy) return;
      const [x, y] = row.balloon_xy;
      const nx = x + (e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0);
      const ny = y + (e.key === 'ArrowUp'   ? -step : e.key === 'ArrowDown'  ? step : 0);
      apply(opMoveRow(state.selectedId, [nx, ny]));
    }
```

- [ ] **Step 3: Delete moves on to the next value** — replace the Delete branch

```js
    if (e.key === 'Delete' || e.key === 'Backspace') {
      if (state.selectedId) {
        // Captured now: the selection can move while the prompt is open.
        const id = state.selectedId;
        // The list BEFORE the delete decides where to land (review loop).
        const before = navList(state.rows, isVisibleRow);
        // Anchored on the balloon being deleted, so the prompt sits next to
        // what it asks about rather than in a corner of the window.
        const marker = markerLayer.querySelector(`.marker[data-id="${cssEsc(id)}"]`);
        openReason('delete', (reason) => opDeleteRow(id, reason), marker, reasonIO).commit();
        // The delete is journaled at commit; a digit then labels it through
        // the open card (selection is not an op, so the card stays open).
        selectAndCenter(nextAfter(before, id));
        e.preventDefault();
      }
    }
```

- [ ] **Step 4: Add the helper** after `flashAndCenter`

```js
// Select a value the way a balloon click does, scroll its table row into view
// and centre the drawing on it (review loop). null clears the selection.
export function selectAndCenter(id) {
  if (!id) { clearSelection(); return; }
  state.selectedId = id;
  state.anchorId = id;
  emit('select', id);
  emit('change');
  const tr = document.querySelector(`tr[data-id="${cssEsc(id)}"]`);
  tr?.scrollIntoView({ block: 'nearest' });
  flashAndCenter(id);
}
```
(`emit` is already imported by viewer.js; check and add to the state.js import if not.)

- [ ] **Step 5: Run the JS suite** (nothing should break)

Run: `.venv/bin/python -m pytest -q tests/test_js_state.py`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add app/static/js/viewer.js
git commit -m "Nudge balloons with Alt+arrows and move on after a delete"
```

### Task 3: Shortcuts — navigation, Enter, E, status line, help

**Files:**
- Modify: `app/static/js/shortcuts.js`
- Modify: `app/static/index.html` (toolbar ~line 313; help rows ~lines 461-464)

- [ ] **Step 1: Imports in shortcuts.js**

```js
import { state, apply, on, opBulkReview, opConfirmSuggestions, isVisibleRow } from './state.js';
import { selectAndCenter } from './viewer.js';
import { navList, stepId, nextAfter, acceptPlan, keyAction, statusText } from './reviewloop.js';
```
(merge with the existing `import { undo, redo } from './state.js';`)

- [ ] **Step 2: Call the loop from `initShortcuts()`** — first line inside it:

```js
  initReviewLoop();
```

- [ ] **Step 3: Add the loop** (bottom of shortcuts.js)

```js
// Review loop (docs/plans/2026-12-03-review-loop-design.md): ↓/↑ and J/K step
// through the rows the table shows, Enter accepts and moves on, E/F2 edits the
// nominal. Delete lives in viewer.js, Alt+arrow nudging too.
function initReviewLoop() {
  window.addEventListener('keydown', (e) => {
    const act = keyAction(e, { editing: isEditing(e.target),
                               onButton: e.target?.tagName === 'BUTTON' });
    if (!act || act === 'nudge' || !state.rows.length) return;
    e.preventDefault();
    if (act === 'next' || act === 'prev') return step(act === 'next' ? 1 : -1);
    const row = state.rows.find((r) => r.id === state.selectedId);
    if (!row) return step(1);              // nothing selected: start the loop
    if (act === 'edit') return editNominal(row.id);
    acceptAndAdvance(row);
  });
  on('select', updateLoopStatus);
  on('change', updateLoopStatus);
}

function step(dir) {
  const visible = new Set(navList(state.rows, isVisibleRow));
  const to = stepId(state.rows.map((r) => r.id), visible, state.selectedId, dir);
  if (to && to !== state.selectedId) selectAndCenter(to);
  else updateLoopStatus(dir > 0 ? ' · last' : ' · first');
}

function acceptAndAdvance(row) {
  const before = navList(state.rows, isVisibleRow);
  const plan = acceptPlan(row, state.filter);
  if (plan === 'confirm') apply(opConfirmSuggestions([row.id]));
  if (plan === 'review') apply(opBulkReview([row.id], true));
  const now = state.rows.find((r) => r.id === row.id);
  selectAndCenter(nextAfter(before, row.id) ?? (now && isVisibleRow(now) ? row.id : null));
}

function editNominal(id) {
  const td = document.querySelector(`td[data-id="${CSS.escape(id)}"][data-field="nominal"]`);
  if (!td) return;
  td.focus();
  const range = document.createRange();
  range.selectNodeContents(td);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
}

function updateLoopStatus(suffix) {
  const el = document.getElementById('loop-status');
  if (!el) return;
  const tail = typeof suffix === 'string' ? suffix : '';
  el.textContent = statusText(navList(state.rows, isVisibleRow), state.selectedId) + tail;
}
```

- [ ] **Step 4: Status line in index.html** — directly after `<div class="spacer"></div>` in the right-pane toolbar:

```html
        <span id="loop-status" class="mono" title="Review loop: ↓/↑ or J/K step, Enter accept, E edit, Del delete"></span>
```

- [ ] **Step 5: Help rows in index.html** — replace the nudge row and add the loop rows above "Delete selected":

```html
        <div class="row"><span>Next / previous value (current filter)</span><span><kbd>↓</kbd><kbd>↑</kbd> · <kbd>J</kbd><kbd>K</kbd></span></div>
        <div class="row"><span>Accept value and go to next</span><span><kbd>Enter</kbd></span></div>
        <div class="row"><span>Edit value (Tab: next field)</span><span><kbd>E</kbd> · <kbd>F2</kbd></span></div>
        <div class="row"><span>Nudge selected marker</span><span><kbd>Alt</kbd> + <kbd>←</kbd><kbd>↑</kbd><kbd>↓</kbd><kbd>→</kbd> · <kbd>Shift</kbd> ×10</span></div>
        <div class="row"><span>Delete selected, then next (digit = reason)</span><span><kbd>Del</kbd></span></div>
```
(removing the old `Nudge selected marker` and `Delete selected` rows)

- [ ] **Step 6: Run the JS suite and the UI-facing Python tests**

Run: `.venv/bin/python -m pytest -q tests/test_js_state.py tests/test_api_review.py`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add app/static/js/shortcuts.js app/static/index.html
git commit -m "Step through values with arrows/J/K, accept with Enter, edit with E"
```

### Task 4: Browser tests (skip without Chromium)

**Files:**
- Create: `tests/browser/test_review_loop.py`

- [ ] **Step 1: Write the tests**

```python
"""Real-browser checks for the review loop (docs/plans/2026-12-03-review-loop-design.md).

Reuses test_review_ui.py's live campaign-only server over the synthetic bundle
(8 flagged rows r1..r8, never client data). This module gets its own server, so
its rows start fresh; each test still uses its own rows, because every action is
journaled and survives into the next test. SKIPS without Chromium.
"""
from tests.browser.test_review_ui import _center, page, server  # noqa: F401  (fixtures)


def _selected(page):
    return page.evaluate("() => document.querySelector('tr.selected[data-id]')?.dataset.id ?? null")


def _select(page, row):
    page.locator(f'.marker[data-id="{row}"]').click()
    page.wait_for_timeout(200)
    assert _selected(page) == row


def test_arrows_and_jk_step_through_the_table(page):
    url = page.url
    _select(page, "r3")
    page.keyboard.press("ArrowDown")
    assert _selected(page) == "r4"
    page.keyboard.press("k")
    assert _selected(page) == "r3"
    page.keyboard.press("j")
    assert _selected(page) == "r4"
    assert page.url == url


def test_enter_accepts_and_moves_to_the_next(page):
    _select(page, "r5")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    assert _selected(page) == "r6"
    assert "reviewed" in page.locator('tr[data-id="r5"]').get_attribute("class")


def test_under_review_filter_enter_lands_on_the_row_below(page):
    assert "review" in page.locator('tr[data-id="r7"]').get_attribute("class")
    page.keyboard.press("2")                      # Review filter
    _select(page, "r7")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    assert _selected(page) == "r8"
    assert "hidden" in page.locator('tr[data-id="r7"]').get_attribute("class")
    page.keyboard.press("1")                      # back to All for later tests


def test_delete_then_digit_deletes_and_advances(page):
    _select(page, "r2")
    page.keyboard.press("Delete")
    page.wait_for_timeout(200)
    assert page.locator('.marker[data-id="r2"]').count() == 0
    assert _selected(page) == "r3"
    page.keyboard.press("1")                      # reason for the delete
    page.wait_for_timeout(200)
    assert page.locator(".reason-popover").count() == 0
    assert _selected(page) == "r3"


def test_e_edits_the_nominal_and_stays(page):
    _select(page, "r1")
    page.keyboard.press("e")
    focused = page.evaluate("() => [document.activeElement.dataset.id,"
                            " document.activeElement.dataset.field]")
    assert focused == ["r1", "nominal"]
    page.keyboard.type("42")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    page.keyboard.press("2")                      # reason for the edit
    page.wait_for_timeout(200)
    assert page.locator('td[data-id="r1"][data-field="nominal"]').inner_text() == "42"
    assert _selected(page) == "r1"


def test_alt_arrow_nudges_and_plain_arrow_does_not(page):
    url = page.url
    _select(page, "r8")
    x0, _ = _center(page, "r8")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(150)
    assert abs(_center(page, "r8")[0] - x0) < 0.5
    page.keyboard.press("Alt+ArrowRight")
    page.wait_for_timeout(150)
    assert _center(page, "r8")[0] > x0
    assert page.url == url                        # Alt+→ is not browser "forward"
```

- [ ] **Step 2: Run them**

Run: `.venv/bin/python -m pytest -q tests/browser/test_review_loop.py -rs`
Expected: PASS where Chromium exists; otherwise every test SKIPPED with "no Chromium build". Report which.

- [ ] **Step 3: Commit**

```bash
git add tests/browser/test_review_loop.py
git commit -m "Browser-test the review loop"
```

### Task 5: Full suite, CLAUDE.md note

**Files:**
- Modify: `CLAUDE.md` (§2, the REVIEW CAMPAIGN C1 paragraph, one sentence)

- [ ] **Step 1: Full suite**

Run: `NO_PROXY=127.0.0.1,localhost .venv/bin/python -m pytest -q -p no:warnings --ignore=tests/test_vlm_verify_region.py`
Expected: only the known environment failures (campaign_deck / review_server 502s, campaign_ops smoke); report the count.

- [ ] **Step 2: CLAUDE.md** — append to the C1 paragraph, after the sentence ending "a click is never graded as a correction.":

```
**Review loop (2026-12-03, `docs/plans/2026-12-03-review-loop-design.md`):** ↓/↑ and J/K step
through the table's rows under the current filter, Enter accepts and moves on, E/F2 edits the
nominal, Delete moves on (a digit labels it); balloon nudging is Alt+arrows. Rules in
`reviewloop.js` (pure, node-tested); existing ops only, so journal/replay/grading are unchanged.
```

- [ ] **Step 3: Commit**

```bash
git add CLAUDE.md
git commit -m "Record the review loop in CLAUDE.md"
```
