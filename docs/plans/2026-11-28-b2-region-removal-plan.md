# B2 Region Removal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A reviewer draws a rectangle and every balloon and suggestion whose anchor sits inside it goes, after they pick why, in one journal event and one undo.

**Architecture:** A new journal event `delete_region {box, ids, reason}` with its own closed reason set (`other_article`, `excluded_table`). The browser decides membership once, at preview time (`region.js`). Replay pops exactly those ids, so it never recomputes geometry. `state.js` gets `opDeleteRegion`. The viewer gets a third exclusive mode (X) that shows a preview card (`regioncard.js`) and journals nothing until a reason is picked. Grading keeps `phantom` / `suggestion_deleted` and adds a `region` flag. The C2 digest counts region rows apart and adds `*_excl_region` precision beside the unchanged figures.

**Tech Stack:** Python 3 (pytest), vanilla ES modules (node `--test`, run inside pytest by `tests/test_js_state.py`), Playwright (optional browser test).

**Spec:** `docs/plans/2026-11-28-b2-region-removal-design.md`. Read it first.

---

## Working rules (every task)

- Work in the worktree, never on `main`. The worktree has no `.venv`, so run Python as
  `/home/clemi/mci/sindri/.venv/bin/python -m pytest <paths> -q -p no:cacheprovider`.
- Full suite (run in the FOREGROUND; it takes about 2.5 minutes):
  `no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost /home/clemi/mci/sindri/.venv/bin/python -m pytest -q --ignore=tests/test_vlm_verify_region.py --deselect tests/test_campaign_ops_smoke.py -p no:cacheprovider`.
  The two `tests/test_title_block.py` failures in a worktree are environmental.
- Node tests on their own: `node --test tests/js/<file>.test.mjs`.
- `git add` and `git commit` are SEPARATE Bash calls. Commit trailer:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Never put a bare PDF-extension filename in a Bash command. Never name the client-data root.
- **Synthetic values only** in tests and docs. Nothing from `feedback/` goes anywhere.
- TDD: write the test, run it and SEE it fail for the stated reason, implement, see it pass, commit.

## File map

| File | Change |
| --- | --- |
| `app/review/journal.py` | `REGION_REASONS`, `delete_region` in `EVENT_TYPES` and `validate_event` |
| `app/review/replay.py` | `delete_region` branch |
| `app/review/grading.py` | `region` flag and reason per row, scan outcome, `regions` list |
| `app/eval/campaign_grade.py` | reason buckets, levers, region counts, `*_excl_region`, reconcile check |
| `app/static/js/reasons.js` | `REGION_REASONS`, `REGION_LABELS` |
| `app/static/js/state.js` | `opDeleteRegion`, `opFromEvent` case |
| `app/static/js/region.js` (new) | `rowsInRegion`, `regionSummary`, `regionTitle`, `createRegionPreview` |
| `app/static/js/regioncard.js` (new) | the preview card DOM |
| `app/static/js/viewer.js` | `setMode`, region mode, preview wiring, `region-doomed`, `.region-box` |
| `app/static/js/main.js` | disable `#region-btn` while read-only |
| `app/static/index.html` | toolbar button, help row |
| `app/static/styles/components.css` | region styles |
| tests | `tests/review/test_journal.py`, `test_replay.py`, `test_store.py`, `test_grading.py`, `tests/eval/test_campaign_grade.py`, `tests/js/reasons.test.mjs`, `state.test.mjs`, `region.test.mjs` (new), `fuzz_journal.mjs`, `tests/browser/test_region_ui.py` (new) |

Batches for review: **A** = Tasks 1-3 (contract), **B** = Tasks 4-6 (membership, fuzzer, UI), **C** = Tasks 7-9 (grading, digest, browser test and docs).

---

### Task 1: Journal vocabulary and validation

**Files:**
- Modify: `app/review/journal.py` (`EVENT_TYPES` at line 13, after `DELETE_REASONS` at line 45, `validate_event` after the `delete_row` branch at line 109)
- Test: `tests/review/test_journal.py`

- [ ] **Step 1: Write the failing tests**

In `tests/review/test_journal.py`, change the import to:

```python
from app.review.journal import (
    DELETE_REASONS, EVENT_TYPES, REGION_REASONS, JournalError, contiguous_seq,
    net_events, validate_event)
```

Add `"delete_region"` to the set in `test_vocabulary_is_exactly_the_known_operations`. Then append:

```python
# B2 (docs/plans/2026-11-28-b2-region-removal-design.md §3): one event removes
# every row a drawn region caught. The ids are explicit -- replay never
# recomputes them from the box -- and the reason is required, from its own set.
GOOD_REGION = {"seq": 1, "type": "delete_region", "box": [10, 20, 300, 400],
               "ids": ["a", "s1"], "reason": "other_article"}


def test_region_reasons_are_their_own_vocabulary():
    """The single-balloon card must never offer 'Second article', and a
    delete_row must never carry a region reason: the sets are disjoint."""
    assert REGION_REASONS == {"other_article", "excluded_table"}
    assert not REGION_REASONS & DELETE_REASONS


def test_a_wellformed_region_delete_validates():
    validate_event(GOOD_REGION)
    validate_event({**GOOD_REGION, "reason": "excluded_table"})


@pytest.mark.parametrize("patch", [
    {"ids": []},                                # an empty region journals nothing
    {"ids": "a"},                               # not a list
    {"ids": ["a", 5]},                          # element not a string
    {"box": [300, 20, 10, 400]},                # inverted
    {"box": [10, 20, 300]},                     # three numbers
    {"box": [10, 20, 300, float("inf")]},       # non-finite breaks /open forever
    {"box": [True, 20, 300, 400]},              # bool is not a coordinate
    {"reason": None},                           # the reason is required
    {"reason": "duplicate"},                    # a single-delete reason
    {"reason": "second_article"},               # not in the set
])
def test_a_malformed_region_delete_is_refused(patch):
    with pytest.raises(JournalError):
        validate_event({**GOOD_REGION, **patch})


def test_a_region_delete_without_a_reason_key_is_refused():
    bad = {k: v for k, v in GOOD_REGION.items() if k != "reason"}
    with pytest.raises(JournalError):
        validate_event(bad)


def test_a_region_reason_on_a_single_delete_is_refused():
    with pytest.raises(JournalError):
        validate_event({"seq": 1, "type": "delete_row", "id": "a", "reason": "other_article"})
```

- [ ] **Step 2: Run them and watch them fail**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/review/test_journal.py -q -p no:cacheprovider`
Expected: collection error `ImportError: cannot import name 'REGION_REASONS'`.

- [ ] **Step 3: Implement**

In `app/review/journal.py`, add `"delete_region"` to `EVENT_TYPES`:

```python
EVENT_TYPES = frozenset({
    "add_row", "delete_row", "move_row", "edit_cell",
    "accept", "unaccept", "confirm_suggestions", "retract",
    "move_target", "set_note", "flag", "scan_read", "delete_region",
})
```

Below `DELETE_REASONS`:

```python
# Why a whole drawn region lost its balloons (B2 design §3): a second article
# on the sheet that is not inspected, or a table only a few cells of which may
# be ballooned. Separate from DELETE_REASONS on purpose: the single-balloon
# card must never offer these, and a delete_row must never carry one.
# app/static/js/reasons.js mirrors them (REGION_REASONS).
REGION_REASONS = frozenset({"other_article", "excluded_table"})
```

In `validate_event`, after the `delete_row` branch:

```python
    elif type_ == "delete_region":
        box = e.get("box")
        if (not isinstance(box, list) or len(box) != 4
                or not all(_is_number(v) for v in box)
                or not (box[0] < box[2] and box[1] < box[3])):
            raise JournalError("delete_region needs box as [x0, y0, x1, y1] with x0<x1, y0<y1")
        ids = e.get("ids")
        # Never empty: the UI journals nothing for a region that caught
        # nothing, so an empty one is a broken client, not a reviewer act.
        if not isinstance(ids, list) or not ids or not all(_is_str(i) for i in ids):
            raise JournalError("delete_region needs ids as a non-empty list of strings")
        # Required, unlike delete_row's: the preview card only commits on a
        # pick, so a region without a reason never came from the UI.
        if e.get("reason") not in REGION_REASONS:
            raise JournalError(f"delete_region reason must be one of {sorted(REGION_REASONS)}")
```

- [ ] **Step 4: Run them and watch them pass**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/review/test_journal.py -q -p no:cacheprovider`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add app/review/journal.py tests/review/test_journal.py
```
```bash
git commit -m "Add the delete_region journal event and its reason set

B2: one event removes every row a drawn region caught. Explicit ids, a
required reason from REGION_REASONS (disjoint from DELETE_REASONS so the
single-balloon card never offers them), and a box checked like
move_target's.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Replay, seal and progress

**Files:**
- Modify: `app/review/replay.py` (the `replay` loop, after the `delete_row` branch at line 24)
- Test: `tests/review/test_replay.py`, `tests/review/test_store.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/review/test_replay.py`:

```python
def test_delete_region_removes_exactly_its_ids_balloons_and_suggestions():
    """The ids were decided in the browser at preview time; replay pops them
    and never looks at the box, so it cannot disagree with what the reviewer
    saw. An id already gone is a no-op, as for delete_row."""
    proposal = [row("a"), row("b"), row("s", suggested=True), row("keep")]
    out = replay(proposal, [
        ev(1, "delete_region", box=[0, 0, 9, 9], ids=["a", "s", "gone"], reason="other_article"),
        ev(2, "delete_region", box=[0, 0, 9, 9], ids=["b"], reason="excluded_table"),
    ])
    assert set(out) == {"keep"}
```

Append to `tests/review/test_store.py`:

```python
def _region_store(tmp_path):
    store = ReviewStore(tmp_path)
    writer = store.create("s1", {}, {"rows": [
        {"id": "a", "needs_review": True, "suggested": False},
        {"id": "b", "needs_review": False, "suggested": False},
        {"id": "c", "needs_review": True, "suggested": False},
        {"id": "s", "needs_review": False, "suggested": True},
    ]})
    store.append("s1", writer, [{"seq": 1, "type": "delete_region", "box": [0, 0, 50, 50],
                                 "ids": ["a", "b", "s"], "reason": "other_article"}])
    return store, writer


def test_a_region_delete_counts_in_progress_and_seals_cleanly(tmp_path):
    """Progress and seal both replay the journal, so a region delete moves the
    work list's counts and seals without a mismatch."""
    store, writer = _region_store(tmp_path)
    assert store.progress("s1") == {"flagged_total": 1, "flagged_open": 1, "unchecked": 0}
    out = store.seal("s1", writer, 1, [{"id": "c", "needs_review": True, "suggested": False}], [])
    assert out == {"revision": 1, "replay_ok": True}


def test_an_undone_region_delete_restores_progress(tmp_path):
    store, writer = _region_store(tmp_path)
    store.append("s1", writer, [{"seq": 2, "type": "retract", "target": 1}])
    assert store.progress("s1") == {"flagged_total": 2, "flagged_open": 2, "unchecked": 1}
```

- [ ] **Step 2: Run them and watch them fail**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/review/test_replay.py tests/review/test_store.py -q -p no:cacheprovider -k "region"`
Expected: the replay test fails with `JournalError: cannot replay event type 'delete_region'`. The store tests fail the same way, or with a progress mismatch.

- [ ] **Step 3: Implement**

In `app/review/replay.py`, after the `delete_row` branch:

```python
        elif t == "delete_region":
            # B2: the ids were decided in the browser at preview time and are
            # never recomputed from the box, so replay cannot drift from what
            # the reviewer saw. Mirrors opDeleteRegion in state.js.
            for i in e["ids"]:
                rows.pop(i, None)
```

- [ ] **Step 4: Run them and watch them pass**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/review -q -p no:cacheprovider`
Expected: all pass. (`test_journal_replay_parity.py` stays green; the fuzzer does not emit the type yet. That is Task 5.)

- [ ] **Step 5: Commit**

```bash
git add app/review/replay.py tests/review/test_replay.py tests/review/test_store.py
```
```bash
git commit -m "Replay delete_region by its explicit ids

Seal and progress both go through replay, so a region delete seals
without a mismatch and moves the work list's counts; its undo restores
them.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: JS vocabulary and `opDeleteRegion`

**Files:**
- Modify: `app/static/js/reasons.js` (after `DELETE_REASONS`, line 15)
- Modify: `app/static/js/state.js` (new op after `opDeleteRow`, line 226; `opFromEvent` at line 407)
- Test: `tests/js/reasons.test.mjs`, `tests/js/state.test.mjs`

- [ ] **Step 1: Write the failing tests**

In `tests/js/reasons.test.mjs`, extend the import to
`import { EDIT_REASONS, DELETE_REASONS, REGION_REASONS, REGION_LABELS, REASON_LABELS, createReasonSession, classifyKey, openReason, settleReasonPrompt } from '../../app/static/js/reasons.js';`
and add:

```js
test('region reasons mirror journal.py and never mix with delete reasons', () => {
  assert.deepEqual([...REGION_REASONS].sort(), ['excluded_table', 'other_article']);
  assert.deepEqual(REGION_LABELS.map(([k]) => k).sort(), [...REGION_REASONS].sort());
  assert.ok([...REGION_REASONS].every((k) => !DELETE_REASONS.has(k)));
  assert.ok(REASON_LABELS.delete.every(([k]) => !REGION_REASONS.has(k)));
});
```

Append to `tests/js/state.test.mjs`:

```js
// B2: one op removes every row a region caught, balloons and suggestions
// alike, and one undo restores them all.
test('opDeleteRegion removes balloons and suggestions in one undoable op', () => {
  load([row('a', 0, 0), row('s', 50, 0, { suggested: true }), row('b', 100, 0), row('k', 400, 0)]);
  S.renumber();
  S.state.selectedId = 'a'; S.state.anchorId = 'a';
  const op = S.opDeleteRegion([0, 0, 200, 50], ['a', 's', 'b', 'a'], 'other_article');
  S.apply(op);
  assert.deepEqual(S.state.rows.map((r) => r.id), ['k']);
  assert.equal(S.state.rows[0].pos, 1);
  assert.equal(S.state.selectedId, null);
  assert.equal(S.state.anchorId, null);
  assert.deepEqual(op.event(), { type: 'delete_region', box: [0, 0, 200, 50],
                                 ids: ['a', 's', 'b'], reason: 'other_article' });
  S.undo();
  assert.deepEqual(Object.fromEntries(S.state.rows.map((r) => [r.id, r.pos])),
                   { a: 1, s: 0, b: 2, k: 3 });
});

test('a delete_region event restores through opFromEvent and undoes', () => {
  const rows = [row('a', 0, 0), row('b', 100, 0)];
  S.restoreSession({ session_id: 's', image_url: '', rows, notes: null },
    [{ seq: 1, type: 'delete_region', box: [0, 0, 50, 50], ids: ['a'], reason: 'excluded_table' }]);
  assert.deepEqual(S.state.rows.map((r) => r.id), ['b']);
  S.undo();
  assert.deepEqual(S.state.rows.map((r) => r.id).sort(), ['a', 'b']);
});
```

- [ ] **Step 2: Run them and watch them fail**

Run: `node --test tests/js/reasons.test.mjs tests/js/state.test.mjs`
Expected: a SyntaxError on the missing exports (`REGION_REASONS` / `REGION_LABELS`), or `S.opDeleteRegion is not a function`.

- [ ] **Step 3: Implement**

In `app/static/js/reasons.js`, after `DELETE_REASONS`:

```js
// Why a whole drawn region lost its balloons (B2 design §3). Mirrors
// journal.py's REGION_REASONS; never offered on the single-balloon card, and
// read by regioncard.js only.
export const REGION_REASONS = new Set(['other_article', 'excluded_table']);
export const REGION_LABELS = [
  ['other_article', 'Second article'],
  ['excluded_table', 'Table · not inspected'],
];
```

In `app/static/js/state.js`, after `opDeleteRow`:

```js
// Remove every row a drawn region caught (B2 design §3): balloons and
// suggestions alike, one op so one undo restores the whole region. The ids
// were decided at preview time (region.js) and are never recomputed from the
// box; replay.py pops exactly these ids, so the two cannot drift.
export function opDeleteRegion(box, ids, reason) {
  ids = [...new Set(ids)];   // a dup made replay diverge from export; see opBulkReview
  const drop = new Set(ids);
  let removed = [];
  return {
    label: 'remove region',
    describe: () => `remove ${plural(removed.length || ids.length, 'balloon')} (region)`,
    do() {
      removed = state.rows.filter((r) => drop.has(r.id));
      state.rows = state.rows.filter((r) => !drop.has(r.id));
      renumber();
      if (drop.has(state.selectedId)) { state.selectedId = null; state.anchorId = null; }
    },
    undo() {
      state.rows.push(...removed);
      renumber();
    },
    event: () => ({ type: 'delete_region', box: [...box], ids: [...ids], reason }),
  };
}
```

In `opFromEvent`, after the `delete_row` case:

```js
    case 'delete_region': return opDeleteRegion(e.box, e.ids, e.reason);
```

- [ ] **Step 4: Run them and watch them pass**

Run: `node --test tests/js/reasons.test.mjs tests/js/state.test.mjs`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add app/static/js/reasons.js app/static/js/state.js tests/js/reasons.test.mjs tests/js/state.test.mjs
```
```bash
git commit -m "Add opDeleteRegion and the region reason labels

One op removes every caught row and one undo restores them; a reloaded
journal rebuilds it through opFromEvent. The reason vocabulary mirrors
journal.py and stays out of the single-delete card.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Membership and the preview session (`region.js`)

**Files:**
- Create: `app/static/js/region.js`
- Test: `tests/js/region.test.mjs` (new; picked up by `tests/test_js_state.py`'s glob)

- [ ] **Step 1: Write the failing tests**

Create `tests/js/region.test.mjs`:

```js
// The remove-region tool's pure rules (docs/plans/2026-11-28-b2-region-removal-design.md
// §2-4): which rows a region catches, and a preview that journals nothing
// until the reviewer says why.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { rowsInRegion, regionSummary, regionTitle, createRegionPreview }
  from '../../app/static/js/region.js';

const r = (id, t, b, extra = {}) => ({ id, target_region: t, balloon_xy: b, suggested: false, ...extra });
const ids = (rows) => rows.map((x) => x.id);

test('the anchor centre decides, not the bubble', () => {
  // The anchor is what the article or table owns: a bubble parked outside the
  // frame still goes; a neighbour whose bubble sits inside does not.
  const rows = [r('in', [10, 10, 30, 30], [500, 500]),
                r('out', [400, 400, 420, 420], [50, 50])];
  assert.deepEqual(ids(rowsInRegion(rows, [0, 0, 100, 100])), ['in']);
});

test('without an anchor the bubble decides; with neither the row is never inside', () => {
  const rows = [r('bub', null, [50, 50]), r('bubout', null, [150, 50]), r('none', null, null)];
  assert.deepEqual(ids(rowsInRegion(rows, [0, 0, 100, 100])), ['bub']);
});

test('edges are inclusive', () => {
  const rows = [r('edge', [90, 90, 110, 110], null)];      // centre exactly at (100, 100)
  assert.deepEqual(ids(rowsInRegion(rows, [0, 0, 100, 100])), ['edge']);
});

test('suggestions are caught like balloons', () => {
  const rows = [r('s', [10, 10, 20, 20], null, { suggested: true }), r('b', [30, 30, 40, 40], null)];
  const caught = rowsInRegion(rows, [0, 0, 100, 100]);
  assert.deepEqual(ids(caught), ['s', 'b']);
  assert.deepEqual(regionSummary(caught), { balloons: 1, suggestions: 1 });
});

test('the card title names balloons, and suggestions only when there are some', () => {
  assert.equal(regionTitle({ balloons: 30, suggestions: 4 }), 'Remove 30 balloons + 4 suggestions');
  assert.equal(regionTitle({ balloons: 1, suggestions: 0 }), 'Remove 1 balloon');
  assert.equal(regionTitle({ balloons: 2, suggestions: 1 }), 'Remove 2 balloons + 1 suggestion');
});

function rig(present) {
  const applied = [];
  const io = { rows: () => present.map((id) => ({ id })), apply: (op) => applied.push(op),
               makeOp: (box, idList, reason) => ({ box, ids: idList, reason }) };
  return { applied, io };
}

test('a preview commits once, on a region reason, with the rows still present', () => {
  const { applied, io } = rig(['a', 'c']);
  const p = createRegionPreview([0, 0, 9, 9], [{ id: 'a' }, { id: 'b' }, { id: 'c', suggested: true }], io);
  assert.deepEqual(p.summary, { balloons: 2, suggestions: 1 });
  assert.equal(p.commit('duplicate'), false);               // a single-delete reason
  assert.equal(applied.length, 0);
  assert.equal(p.phase, 'open');
  assert.equal(p.commit('other_article'), true);
  assert.deepEqual(applied, [{ box: [0, 0, 9, 9], ids: ['a', 'c'], reason: 'other_article' }]);
  assert.equal(p.phase, 'done');
  assert.equal(p.commit('excluded_table'), false);          // never twice
  assert.equal(applied.length, 1);
});

test('cancel leaves no trace and blocks a later commit', () => {
  const { applied, io } = rig(['a']);
  const p = createRegionPreview([0, 0, 9, 9], [{ id: 'a' }], io);
  p.cancel();
  assert.equal(p.phase, 'cancelled');
  assert.equal(p.commit('other_article'), false);
  assert.equal(applied.length, 0);
});

test('a commit whose rows have all vanished applies nothing', () => {
  const { applied, io } = rig([]);
  const p = createRegionPreview([0, 0, 9, 9], [{ id: 'a' }], io);
  assert.equal(p.commit('excluded_table'), false);
  assert.equal(applied.length, 0);
});
```

- [ ] **Step 2: Run them and watch them fail**

Run: `node --test tests/js/region.test.mjs`
Expected: `ERR_MODULE_NOT_FOUND` for `region.js`.

- [ ] **Step 3: Implement**

Create `app/static/js/region.js`:

```js
// The remove-region tool (B2, docs/plans/2026-11-28-b2-region-removal-design.md
// §2-4): which rows a drawn region catches, and the preview that holds them
// until the reviewer says why. Pure, so node tests cover it; the viewer and
// regioncard.js own the DOM.
import { REGION_REASONS } from './reasons.js';

// The anchor is what the article or table owns: a bubble parked outside the
// frame still goes, and a neighbour's long leader into the frame does not
// drag it in. A row with no anchor falls back to its bubble. Edges inclusive.
export function rowsInRegion(rows, box) {
  const [x0, y0, x1, y1] = box;
  const inside = (x, y) => x >= x0 && x <= x1 && y >= y0 && y <= y1;
  return rows.filter((r) => {
    const t = r.target_region;
    if (t) return inside((t[0] + t[2]) / 2, (t[1] + t[3]) / 2);
    const b = r.balloon_xy;
    return !!b && inside(b[0], b[1]);
  });
}

export function regionSummary(rows) {
  const suggestions = rows.filter((r) => r.suggested).length;
  return { balloons: rows.length - suggestions, suggestions };
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
export function regionTitle({ balloons, suggestions }) {
  const head = `Remove ${plural(balloons, 'balloon')}`;
  return suggestions ? `${head} + ${plural(suggestions, 'suggestion')}` : head;
}

// One pending region. Nothing is journaled until commit(reason); cancel()
// (Esc, an outside click, another op, a session switch) leaves no trace.
// The phase leaves 'open' BEFORE io.apply runs, so a listener on the op bus
// that cancels open previews never cancels the one being committed.
// `io` = { rows() -> current state.rows, apply(op), makeOp(box, ids, reason) }.
export function createRegionPreview(box, caught, io) {
  const ids = caught.map((r) => r.id);
  let phase = 'open';
  return {
    box,
    ids,
    summary: regionSummary(caught),
    get phase() { return phase; },
    commit(reason) {
      if (phase !== 'open' || !REGION_REASONS.has(reason)) return false;
      phase = 'done';
      // Rows can vanish between preview and pick only through another op,
      // which cancels the preview, but a stale id must still never reach the
      // journal as if the reviewer had seen it removed.
      const present = new Set(io.rows().map((r) => r.id));
      const still = ids.filter((i) => present.has(i));
      if (!still.length) return false;
      io.apply(io.makeOp(box, still, reason));
      return true;
    },
    cancel() { if (phase === 'open') phase = 'cancelled'; },
  };
}
```

- [ ] **Step 4: Run them and watch them pass**

Run: `node --test tests/js/region.test.mjs`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add app/static/js/region.js tests/js/region.test.mjs
```
```bash
git commit -m "Decide region membership by anchor centre and hold it in a preview

The anchor is what a second article or a table owns, so its centre
decides; the bubble only when there is no anchor. The preview journals
nothing until a region reason is picked and never commits twice.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: The parity fuzzer emits region deletes

**Files:**
- Modify: `tests/js/fuzz_journal.mjs` (`randomSteps`, the `flag` branch at line 82)
- Test: `tests/review/test_journal_replay_parity.py` (unchanged; it runs the fuzzer and validates every event)

- [ ] **Step 1: Add the step**

In `randomSteps`, change the flag band's upper bound from `0.90` to `0.87` and insert a new branch right after it:

```js
    } else if (r < 0.87) {
      const sel = anyIds.filter(() => rnd() < 0.4); S.apply(S.opFlagRows(sel)); label = `flag ${sel}`;
    } else if (r < 0.90) {
      // A region delete (B2): explicit ids, never empty (the server refuses an
      // empty one), possibly naming rows already gone, as the UI never does.
      const sel = anyIds.filter(() => rnd() < 0.4);
      if (!sel.length) sel.push(pick(anyIds));
      S.apply(S.opDeleteRegion([0, 0, 300, 300], sel, pick(['other_article', 'excluded_table'])));
      label = `region ${sel}`;
    } else if (r < 0.94) {
```

(The `else if (r < 0.94)` scan branch and everything after it stay as they are.)

- [ ] **Step 2: Run the parity test and watch it pass**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/review/test_journal_replay_parity.py -q -p no:cacheprovider`
Expected: pass.

- [ ] **Step 3: Prove it bites**

Temporarily replace the body of the `delete_region` branch in `app/review/replay.py` with `pass`. Re-run the parity test and expect FAIL with replay mismatches. Then restore it with `git checkout app/review/replay.py` and re-run to expect a pass. Do not commit the sabotage.

- [ ] **Step 4: Commit**

```bash
git add tests/js/fuzz_journal.mjs
```
```bash
git commit -m "Fuzz delete_region across the JS/Python replay contract

The parity fuzzer now emits region deletes (never empty, sometimes naming
gone rows); breaking replay's branch makes the parity test fail.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: The viewer: mode, preview card, highlight

No node test can reach this DOM code. Its pure logic is Tasks 3-4, and Task 9's browser test drives it. Verify by hand as described in Step 7.

**Files:**
- Create: `app/static/js/regioncard.js`
- Modify: `app/static/js/viewer.js`, `app/static/js/main.js`, `app/static/index.html`, `app/static/styles/components.css`

- [ ] **Step 1: Toolbar button and help row**

In `app/static/index.html`, right after the `add-btn` button (line 216-219):

```html
          <button id="region-btn" title="Remove every balloon in a region: drag a box (X)">
            <svg class="icon" width="14" height="14"><use href="#i-x"/></svg>
            <span>Remove region</span>
          </button>
```

In the help overlay, after the "Toggle add-balloon mode" row (line 452):

```html
        <div class="row"><span>Remove balloons in a region</span><span><kbd>X</kbd></span></div>
```

- [ ] **Step 2: The card**

Create `app/static/js/regioncard.js`:

```js
// The remove-region card (B2 design §4): what the region caught and why it
// goes. Unlike reasons.js's card, nothing is applied until a reason is picked,
// so it borrows that card's look and digit keys but not its session.
import { REGION_LABELS, classifyKey } from './reasons.js';
import { regionTitle } from './region.js';

// Returns close(). onClose(committed) runs exactly once.
export function openRegionCard(preview, anchorRect, onClose) {
  const el = document.createElement('div');
  el.className = 'reason-popover region-card';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', 'Remove balloons in region');
  const title = document.createElement('div');
  title.className = 'reason-title';
  title.textContent = regionTitle(preview.summary);
  el.appendChild(title);

  const pick = (key) => close(preview.commit(key));
  REGION_LABELS.forEach(([key, label], i) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip';
    b.textContent = `${i + 1} ${label}`;
    b.addEventListener('click', (e) => { e.stopPropagation(); pick(key); });
    el.appendChild(b);
  });
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.className = 'chip region-cancel';
  cancel.textContent = 'Esc Cancel';
  cancel.addEventListener('click', (e) => { e.stopPropagation(); close(false); });
  el.appendChild(cancel);

  Object.assign(el.style, { position: 'fixed',
    left: `${Math.max(8, anchorRect.left)}px`, top: `${anchorRect.bottom + 4}px` });
  document.body.appendChild(el);
  // Flip above the region when it would overflow the bottom; keep it inside
  // the right edge (same placement rule as reasons.js's card).
  const box = el.getBoundingClientRect();
  if (box.bottom > window.innerHeight - 8) {
    el.style.top = `${Math.max(8, anchorRect.top - box.height - 4)}px`;
  }
  if (box.right > window.innerWidth - 8) {
    el.style.left = `${Math.max(8, window.innerWidth - box.width - 8)}px`;
  }

  function onKey(e) {
    const c = classifyKey(e, REGION_LABELS.length);
    if (c === 'ignore') return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (c === 'swallow-dismiss') close(false);
    else pick(REGION_LABELS[c.reason][0]);
  }
  // Any press outside the card is a way out, never a silent commit.
  function onOutside(e) { if (!el.contains(e.target)) close(false); }
  let closed = false;
  function close(committed = false) {
    if (closed) return;
    closed = true;
    preview.cancel();              // a no-op once committed
    document.removeEventListener('keydown', onKey, true);
    document.removeEventListener('mousedown', onOutside, true);
    el.remove();
    onClose(committed);
  }
  document.addEventListener('keydown', onKey, true);
  document.addEventListener('mousedown', onOutside, true);
  return () => close(false);
}
```

- [ ] **Step 3: Viewer state and one exclusive mode**

In `app/static/js/viewer.js`:

Imports: add `opDeleteRegion` and `apply` to the existing `./state.js` import if they are not already there (check the import block at line 14), plus:

```js
import { rowsInRegion, createRegionPreview, regionTitle } from './region.js';
import { openRegionCard } from './regioncard.js';
```

Replace `let addMode = false, panMode = false;` (line 33) with:

```js
let addMode = false, panMode = false, regionMode = false;
// The remove-region preview (B2): the caught ids, the card's close(), and the
// ids drawn red. Null/empty whenever no preview is open.
let regionPreview = null, closeRegionCard = null, doomed = new Set();
```

In `bindZoomControls` (line 74-75), add after the add-btn line:

```js
  document.getElementById('region-btn').addEventListener('click', toggleRegion);
```

Replace `toggleAdd`, `togglePan` and `setPan` (lines 452-469) with:

```js
// Add, Pan and Remove-region are one exclusive mode (B2): with two at once a
// drag would mean two things.
function setMode(mode) {
  addMode = mode === 'add';
  panMode = mode === 'pan';
  regionMode = mode === 'region';
  document.getElementById('add-btn').classList.toggle('active', addMode);
  document.getElementById('pan-btn').classList.toggle('active', panMode);
  document.getElementById('region-btn').classList.toggle('active', regionMode);
  viewport.classList.toggle('adding', addMode);
  viewport.classList.toggle('panmode', panMode);
  viewport.classList.toggle('removing', regionMode);
}
function toggleAdd() { setMode(addMode ? null : 'add'); }
function togglePan() { setMode(panMode ? null : 'pan'); }
function toggleRegion() {
  // Read-only: apply() would refuse the delete, so the mode would only
  // preview a removal that can never happen.
  if (state.readOnly) return;
  closeRegionCard?.();
  setMode(regionMode ? null : 'region');
}
```

Before replacing them, grep for any other `setPan(` caller (`grep -n "setPan" app/static/js/*.js`). At the time of writing the only callers are `toggleAdd`/`togglePan`.

- [ ] **Step 4: Draw the region**

In the `mousedown` handler, right after the ADD block (after line 211):

```js
    // REMOVE REGION (B2): the add rubber band, read as a region. Also on top
    // of a marker: a region is usually drawn over a crowd of them.
    if (regionMode && !regionPreview && e.button === 0 && !state.readOnly) {
      const v = viewportPoint(e.clientX, e.clientY);
      drawing = { startView: v, region: true };
      rubber.classList.add('region');
      rubber.style.display = 'block';
      Object.assign(rubber.style, { left: v.x + 'px', top: v.y + 'px', width: '0px', height: '0px' });
      e.preventDefault();
      return;
    }
```

Replace the `if (drawing) { ... }` block in the `mouseup` handler (lines 316-326) with:

```js
    if (drawing) {
      const { startView: start, region } = drawing;
      const v = viewportPoint(e.clientX, e.clientY);
      const p0 = viewToPlan(Math.min(start.x, v.x), Math.min(start.y, v.y));
      const p1 = viewToPlan(Math.max(start.x, v.x), Math.max(start.y, v.y));
      rubber.style.display = 'none';
      rubber.classList.remove('region');
      drawing = null;
      const big = (p1.x - p0.x) >= 4 && (p1.y - p0.y) >= 4;
      if (big && region) openRegionPreview([p0.x, p0.y, p1.x, p1.y]);
      else if (big) await runReadRegion([p0.x, p0.y, p1.x, p1.y]);
    }
```

- [ ] **Step 5: Preview, highlight, commit**

Add after `runReadRegion`:

```js
// ----- remove region (B2 design §4) -----------------------------------
function openRegionPreview(planBox) {
  const caught = rowsInRegion(state.rows, planBox);
  if (!caught.length) {
    // Nothing journaled; the mode stays on so the reviewer can redraw.
    toast({ kind: 'info', title: 'No balloons in this region' });
    return;
  }
  regionPreview = createRegionPreview(planBox, caught,
    { rows: () => state.rows, apply, makeOp: opDeleteRegion });
  doomed = new Set(regionPreview.ids);
  renderMarkers();
  const rect = markerLayer.querySelector('.region-box').getBoundingClientRect();
  const summary = regionPreview.summary;
  closeRegionCard = openRegionCard(regionPreview, rect, (committed) => {
    regionPreview = null;
    closeRegionCard = null;
    doomed = new Set();
    setMode(null);                 // one-shot: it is destructive
    renderMarkers();
    if (committed) {
      toast({ kind: 'ok', title: regionTitle(summary).replace(/^Remove/, 'Removed'),
              msg: 'Ctrl+Z restores them' });
    }
  });
}

// The region stays drawn while its card is open, in plan coordinates so a
// zoom or pan keeps it on the drawing.
function syncRegionBox() {
  let el = markerLayer.querySelector('.region-box');
  if (!regionPreview) { el?.remove(); return; }
  if (!el) {
    el = document.createElement('div');
    el.className = 'region-box';
    markerLayer.appendChild(el);
  }
  const [x0, y0, x1, y1] = regionPreview.box;
  const a = planToView(x0, y0), b = planToView(x1, y1);
  Object.assign(el.style, { left: a.x + 'px', top: a.y + 'px',
                            width: (b.x - a.x) + 'px', height: (b.y - a.y) + 'px' });
}
```

The toast's `kind: 'info'` falls through to `ui.js`'s info icon (line 18-20). No new kind is needed.

In `renderMarkers`, add after the `linked` class toggle:

```js
    m.classList.toggle('region-doomed', doomed.has(r.id));
```

and add `syncRegionBox();` next to `syncAnchorBox();` at the end of `renderMarkers`.

Close an open preview on any other op or a session switch. In `initViewer` (line 46), after the existing subscriptions:

```js
  // Another op (an undo, an edit in the table) or a new drawing makes the
  // caught set stale: drop the preview. The commit's own op is not "another
  // op" -- createRegionPreview leaves 'open' before it applies.
  const dropPreview = () => { if (regionPreview?.phase === 'open') closeRegionCard?.(); };
  on('op', dropPreview);
  on('session', dropPreview);
```

(Add `on` to the `./state.js` import if it is not already there.)

In `bindKeys`, next to the `a` / `h` lines:

```js
    if (e.key.toLowerCase() === 'x') { toggleRegion(); }
    if (e.key === 'Escape' && regionMode && !regionPreview) { setMode(null); }
```

(While the card is open, its capture-phase key handler takes Esc and the digits first.)

- [ ] **Step 6: Read-only and styles**

In `app/static/js/main.js`, `showStaleBanner`: after `document.getElementById('finish-btn').disabled = true;` add

```js
  const regionBtn = document.getElementById('region-btn');
  if (regionBtn) regionBtn.disabled = true;
```

and in `hideStaleBanner`, after `state.readOnly = false;`:

```js
  const regionBtn = document.getElementById('region-btn');
  if (regionBtn) regionBtn.disabled = false;
```

Append to `app/static/styles/components.css`:

```css
/* Remove region (B2): red where add is amber, so the two modes never look alike. */
#plan-viewport.removing { cursor: crosshair; }
#rubber-band.region { border-color: var(--err); background: var(--err-bg); }
#marker-layer .region-box { position: absolute; border: 1.5px dashed var(--err);
  background: var(--err-bg); pointer-events: none; }
#marker-layer .marker.region-doomed { box-shadow: 0 0 0 3px var(--err); }
/* The reason card lets the pointer through (H8); this one must not, or a click
   on its body would read as "outside" and cancel it. */
.reason-popover.region-card { pointer-events: auto; }
```

- [ ] **Step 7: Check it by hand and run the suite**

Run the full suite (see Working rules). Expected: green apart from the known environmental failures. Then run the app locally (`SINDRI_DATA_DIR=<scratch dir> /home/clemi/mci/sindri/.venv/bin/python -m uvicorn app.main:app --port 8765`) with a synthetic drawing, or rely on Task 9's browser test.
- X turns the mode on, and A or H switches it over.
- A drag over balloons shows the red box, red rings and the card with the right count.
- Press 2: the balloons go and the toast appears. Ctrl+Z brings them all back.
- Esc and an outside click cancel without a trace (the undo label is unchanged).
- A drag over empty paper shows the toast, and the mode stays on.

- [ ] **Step 8: Commit**

```bash
git add app/static/js/regioncard.js app/static/js/viewer.js app/static/js/main.js app/static/index.html app/static/styles/components.css
```
```bash
git commit -m "Add the remove-region tool to the reviewer UI

X (or the toolbar button) draws a region; the caught balloons ring red and
a card asks why. Nothing is journaled until a reason is picked, Esc or an
outside click cancels, one undo restores the region, and the mode is
one-shot. Add, Pan and Remove-region are now one exclusive mode.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Grading

**Files:**
- Modify: `app/review/grading.py` (`_last_reasons` line 26, `_grade_scans` line 124, `grade_session` line 155)
- Test: `tests/review/test_grading.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/review/test_grading.py`:

```python
REGION = {"seq": 1, "type": "delete_region", "box": [0.0, 0.0, 60.0, 40.0],
          "ids": ["a", "b", "s"], "reason": "other_article"}


def test_a_region_delete_grades_each_row_with_the_region_reason():
    """B2: a region-removed balloon is still a phantom (it was delivered and
    the client had to remove it), a region-removed suggestion still a
    suggestion_deleted; `region` lets the digest count them apart."""
    prop = [row("a"), row("b", needs_review=True), row("s", suggested=True, pos=0),
            row("k"), row("c")]
    ev = [REGION, {"seq": 2, "type": "delete_row", "id": "c", "reason": "duplicate"}]
    g = grade_session(prop, sealed([row("k")], ev))
    by = {r["id"]: r for r in g["rows"]}
    assert g["ungradable"] is None
    assert [by[i]["grade"] for i in "absk" + "c"] == [
        "phantom", "phantom", "suggestion_deleted", "confirmed", "phantom"]
    assert {by[i]["reason"] for i in "abs"} == {"other_article"}
    assert by["c"]["reason"] == "duplicate"
    assert [by[i]["region"] for i in "absk" + "c"] == [True, True, True, False, False]
    assert g["regions"] == ["other_article"]


def test_a_session_without_regions_lists_none():
    g = grade_session([row("a")], sealed([row("a")], []))
    assert g["regions"] == []
    assert g["rows"][0]["region"] is False


def test_a_scanned_row_removed_by_a_region_is_a_deleted_scan():
    added = row("m1", source="manual")
    ev = [{"seq": 1, "type": "scan_read", "row_id": "m1", "box": [1.0, 2.0, 3.0, 4.0],
           "text": "", "conf": None, "ms": 10, "empty": True},
          {"seq": 2, "type": "add_row", "row": added},
          {"seq": 3, "type": "delete_region", "box": [0.0, 0.0, 9.0, 9.0],
           "ids": ["m1"], "reason": "excluded_table"}]
    g = grade_session([row("a")], sealed([row("a")], ev))
    [s] = g["scans"]
    assert s["outcome"] == "deleted" and s["reason"] == "excluded_table"
```

- [ ] **Step 2: Run them and watch them fail**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/review/test_grading.py -q -p no:cacheprovider -k "region"`
Expected: FAIL. `KeyError: 'region'` or `'regions'`; the scan test fails on `s["reason"]` being `None`.

- [ ] **Step 3: Implement**

At the top of `app/review/grading.py`, change the journal import to:

```python
from app.review.journal import JournalError, REGION_REASONS, VALUE_FIELDS
```

In `_last_reasons`, add a branch after the `delete_row` one:

```python
        elif e["type"] == "delete_region":
            # B2: every row the region caught carries its reason, marked so
            # the digest can count region removals apart from single deletes.
            for i in e["ids"]:
                out.setdefault(i, {}).update(delete=e["reason"], region=True)
```

In `_grade_scans`, replace the `deleted = ...` line with:

```python
    deleted = {e["id"] for e in events if e["type"] == "delete_row"}
    deleted |= {i for e in events if e["type"] == "delete_region" for i in e["ids"]}
```

In `grade_session`, add `"region": bool(r.get("region")),` to the `rec = {...}` literal (`r` is already bound on the line above it). After the `manual = ...` try block add:

```python
    # One closed word per region event, for the digest's `regions` count; a
    # word outside REGION_REASONS (replay does not check reasons) is "other".
    try:
        regions = [e.get("reason") if e.get("reason") in REGION_REASONS else "other"
                   for e in sealed.get("net_events", []) if e["type"] == "delete_region"]
    except (KeyError, TypeError, AttributeError):
        regions, ungradable = [], ungradable or "replay_error"
```

and return it: `return {"rows": graded, "missed": missed, "scans": scans, "regions": regions, "ungradable": ungradable}`.

Grep `tests/` for any assertion on the exact key set of `grade_session`'s result or of a graded row (`grep -rn "\"ungradable\"}" tests/` and `grep -rn "set(g)" tests/`), and add the new keys there if one exists.

- [ ] **Step 4: Run them and watch them pass**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/review tests/eval/test_campaign_grade.py tests/eval/test_campaign_c2_seam.py -q -p no:cacheprovider`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add app/review/grading.py tests/review/test_grading.py
```
```bash
git commit -m "Grade region-removed rows with their region reason

They keep their phantom / suggestion_deleted grade and gain region=True;
a scanned row removed by a region is a deleted scan; the session lists
one closed word per region event for the digest.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: The C2 digest

**Files:**
- Modify: `app/eval/campaign_grade.py` (`_phantom_reason` line 471, `EXACT_LEVERS` line 485, `group_metrics` line 140, `POOLED_METRICS` line 598, `_grade_one` line 655, the reconcile loop around line 834)
- Test: `tests/eval/test_campaign_grade.py`

- [ ] **Step 1: Write the failing tests**

Make sure `tests/eval/test_campaign_grade.py` imports `group_metrics`, `ranked_findings` and `DIGEST_KIND` from `app.eval.campaign_grade`, and `scan_grade_digest` from `app.eval.digest_scan` (add whichever is missing). Then append:

```python
def _region(grade, reason="other_article", **kw):
    return {**graded(grade, **kw), "region": True, "reason": reason}


def test_region_removed_rows_are_counted_apart_and_excluded_beside_precision():
    """B2 design §5: precision keeps its definition (a region-removed balloon
    was delivered and removed), and *_excl_region drops those balloons from
    the denominator, so both can be quoted from counts in the digest."""
    rows = [graded("confirmed"), graded("confirmed"), graded("phantom"),
            _region("phantom"), _region("phantom", flagged=True), _region("suggestion_deleted")]
    m = group_metrics([{"rows": rows, "missed": [], "scale": 300 / 72.0, "time_ms": 0,
                        "regions": ["other_article"]}])
    c = m["counts"]
    assert (c["region_phantom"], c["unflagged_region_phantom"],
            c["region_suggestion_deleted"]) == (2, 1, 1)
    assert math.isclose(m["precision"], 2 / 5)
    assert math.isclose(m["precision_excl_region"], 2 / 3)
    assert math.isclose(m["unflagged_precision"], 2 / 4)
    assert math.isclose(m["unflagged_precision_excl_region"], 2 / 3)
    assert m["regions"] == {"n": 1, "by_reason": {"other_article": 1},
                            "balloons": 2, "suggestions": 1}
    assert scan_grade_digest({"kind": DIGEST_KIND, "groups": {"great": m}}) == []


def test_a_group_without_regions_reports_zeros_and_equal_precisions():
    m = group_metrics([{"rows": [graded("confirmed"), graded("phantom")], "missed": [],
                        "scale": 300 / 72.0, "time_ms": 0}])
    assert m["regions"] == {"n": 0, "by_reason": {}, "balloons": 0, "suggestions": 0}
    assert m["precision_excl_region"] == m["precision"]


def test_region_reasons_are_their_own_phantom_buckets_with_levers():
    f = ranked_findings([{"rows": [_region("phantom"), _region("phantom", "excluded_table")],
                          "missed": [], "scale": 300 / 72.0}])
    by = {b["bucket"]: b for b in f["value"]}
    assert set(by) == {"phantom:other_article", "phantom:excluded_table"}
    assert by["phantom:other_article"]["lever"].startswith("article boundary")
    assert by["phantom:excluded_table"]["lever"].startswith("ballooning policy: table")
```

- [ ] **Step 2: Run them and watch them fail**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval/test_campaign_grade.py -q -p no:cacheprovider -k "region"`
Expected: FAIL with `KeyError: 'region_phantom'`. The lever test fails because the buckets read `phantom:other`.

- [ ] **Step 3: Implement**

Import: `from app.review.journal import DELETE_REASONS, REGION_REASONS`.

`_phantom_reason`:

```python
    return (reason if isinstance(reason, str)
            and (reason in DELETE_REASONS or reason in REGION_REASONS) else "other")
```

Add to `EXACT_LEVERS`:

```python
    # B2 region removals: a second article on the sheet, and a table only some
    # cells of which may be ballooned. Both could later be proposed by the
    # pipeline (a priced arm), not fixed in the review.
    "phantom:other_article": ("article boundary (future auto-region arm)", "open"),
    "phantom:excluded_table": ("ballooning policy: table regions", "open"),
```

In `group_metrics`, after `counts["confirmed_explicit"] = ... = 0`:

```python
    counts["region_phantom"] = counts["unflagged_region_phantom"] = 0
    counts["region_suggestion_deleted"] = 0
    region_events: Dict[str, int] = {}
```

At the top of the `for d in drawings:` loop body:

```python
        for word in d.get("regions") or []:
            region_events[word] = region_events.get(word, 0) + 1
```

Inside the `for r in d["rows"]:` loop, after `counts[g] += 1`:

```python
            # .get: a row graded before B2 was never removed by a region.
            if r.get("region"):
                if g == "phantom":
                    counts["region_phantom"] += 1
                    counts["unflagged_region_phantom"] += not r["flagged"]
                elif g == "suggestion_deleted":
                    counts["region_suggestion_deleted"] += 1
```

In the returned dict, after `"unflagged_precision_explicit_only": ...`:

```python
        # B2: the same ratios with region-removed balloons out of the
        # denominator -- a second article read perfectly but not inspected
        # would otherwise sink precision. Quote beside, never instead of.
        "precision_excl_region": _ratio(counts["confirmed"],
                                        graded_balloons - counts["region_phantom"]),
        "unflagged_precision_excl_region": _ratio(
            unflagged["confirmed"], sum(unflagged.values()) - counts["unflagged_region_phantom"]),
        "regions": {"n": sum(region_events.values()),
                    "by_reason": dict(sorted(region_events.items())),
                    "balloons": counts["region_phantom"],
                    "suggestions": counts["region_suggestion_deleted"]},
```

`POOLED_METRICS`: add `"precision_excl_region", "unflagged_precision_excl_region"`.

`_grade_one`: add `"regions": g["regions"]` to the approved dict.

In `grade_campaign`'s per-group reconcile loop, after the `group_explicit` check:

```python
        # Region removals are a subset of what they are counted beside.
        if not (c["unflagged_region_phantom"] <= c["region_phantom"] <= c["phantom"]
                and c["unflagged_region_phantom"] <= c["unflagged_phantom"]
                and c["region_suggestion_deleted"] <= c["suggestion_deleted"]):
            problems.append(f"group_region:{grp}")
```

- [ ] **Step 4: Run them and watch them pass**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval/test_campaign_grade.py tests/eval/test_digest_scan.py tests/eval/test_campaign_c2_seam.py -q -p no:cacheprovider`
Expected: all pass. If a test pins the exact `POOLED_METRICS` tuple or the exact metric key set, extend it with the new names; never loosen it.

- [ ] **Step 5: Commit**

```bash
git add app/eval/campaign_grade.py tests/eval/test_campaign_grade.py
```
```bash
git commit -m "Count region removals apart in the C2 digest

phantom:other_article and phantom:excluded_table get their own buckets
and levers; group metrics count region-removed balloons and suggestions,
add precision_excl_region and unflagged_precision_excl_region beside the
unchanged figures, and the reconcile loop checks the subsets.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Browser test and docs

**Files:**
- Create: `tests/browser/test_region_ui.py`
- Modify: `CLAUDE.md` (§2, a new paragraph after the B1 paragraph), `docs/plans/2026-11-28-b2-region-removal-design.md` (an "As built" note at the end, only if something deviated)

- [ ] **Step 1: Write the browser test**

It uses its own module so the shared module-scoped server in `test_review_ui.py` is not left with rows removed. Importing the fixtures makes pytest build a separate module-scoped instance here.

```python
"""The remove-region tool in a real browser (B2 design §4): draw, preview,
pick, and one undo restores. Skips without Playwright or a Chromium build,
like test_review_ui.py, whose server and page fixtures it reuses."""
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.browser.test_review_ui import page, server  # noqa: E402,F401  (fixtures)


def _markers(pg):
    return pg.locator("#marker-layer .marker").count()


def test_a_region_preview_commits_on_a_reason_and_one_undo_restores(page):
    before = _markers(page)
    a = page.locator('.marker[data-id="r1"]').bounding_box()
    b = page.locator('.marker[data-id="r2"]').bounding_box()
    page.keyboard.press("x")
    # The anchors sit just below their bubbles in this fixture, so a box from
    # above r1's bubble to well below r2's covers both anchor centres.
    page.mouse.move(a["x"] - 5, a["y"] - 5)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] + 5, b["y"] + 150, steps=8)
    page.mouse.up()
    card = page.locator(".region-card")
    card.wait_for(timeout=5000)
    assert card.locator(".reason-title").inner_text().startswith("Remove 2 balloons")
    assert page.locator(".marker.region-doomed").count() == 2
    page.keyboard.press("2")
    page.wait_for_timeout(300)
    assert _markers(page) == before - 2
    assert page.locator(".region-card").count() == 0
    page.keyboard.press("Control+z")
    page.wait_for_timeout(300)
    assert _markers(page) == before


def test_escape_cancels_a_region_preview_without_a_trace(page):
    before = _markers(page)
    a = page.locator('.marker[data-id="r1"]').bounding_box()
    page.keyboard.press("x")
    page.mouse.move(a["x"] - 5, a["y"] - 5)
    page.mouse.down()
    page.mouse.move(a["x"] + a["width"] + 5, a["y"] + 150, steps=8)
    page.mouse.up()
    page.locator(".region-card").wait_for(timeout=5000)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert page.locator(".region-card").count() == 0
    assert page.locator(".marker.region-doomed").count() == 0
    assert _markers(page) == before
```

If the drag geometry does not catch exactly r1 and r2 at the fixture's zoom, adjust only the drag end point (the `+ 150` and the x margins). Keep every assertion. If Playwright or Chromium is absent the tests skip, so say so in the report rather than claiming they pass.

- [ ] **Step 2: Run it**

Run: `no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost /home/clemi/mci/sindri/.venv/bin/python -m pytest tests/browser/test_region_ui.py -q -p no:cacheprovider`
Expected: 2 passed, or 2 skipped (state which).

- [ ] **Step 3: CLAUDE.md**

Add to `CLAUDE.md` §2, after the "BALLOONING POLICY B1 STAGE 3 SHIPPED" paragraph:

```markdown
**REGION REMOVAL B2 SHIPPED (2026-11-28, feedback sub-project B2,
`docs/plans/2026-11-28-b2-region-removal-design.md`).** The reviewer UI's
X tool removes every balloon AND suggestion whose anchor-box centre (bubble if
no anchor) lies in a drawn region — for a second, uninspected article or the
material table. The preview journals nothing until a reason is picked from
`REGION_REASONS` (`other_article`, `excluded_table`; disjoint from
`DELETE_REASONS`, mirrored in `reasons.js`); one journal event
`delete_region {box, ids, reason}` carries the ids decided at preview time and
replay never recomputes them from the box. Grading keeps `phantom` /
`suggestion_deleted` with `region: True`; the C2 digest counts them apart
(`regions`, `region_phantom`, ...) and quotes `precision_excl_region` /
`unflagged_precision_excl_region` BESIDE the unchanged precision figures. No
pipeline output changed; not priced. Suggesting the region automatically
(`boxes.find_plain_rectangles`) is a separate, priceable arm.
```

- [ ] **Step 4: Full suite**

Run the full suite (Working rules). Expected: green apart from the known environmental failures. Report the counts.

- [ ] **Step 5: Commit**

```bash
git add tests/browser/test_region_ui.py CLAUDE.md
```
```bash
git commit -m "Pin the remove-region tool in a real browser and record B2

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

(Add the design doc to the `git add` if an "As built" note was written.)
