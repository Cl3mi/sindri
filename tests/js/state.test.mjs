// The reviewer UI's suggestion rules, tested in node (no DOM needed):
// docs/plans/2026-10-07-suggestion-tray-design.md §4.
import { test } from 'node:test';
import assert from 'node:assert/strict';

const S = await import('../../app/static/js/state.js');

function load(rows) {
  S.setSession({ session_id: 's', image_url: '', rows, notes: null });
}

function row(id, x, y, extra = {}) {
  return { id, pos: 0, char_type: 'Distance', nominal: '1', upper_tol: '',
           lower_tol: '', needs_review: false, review_reasons: [],
           target_region: [x, y, x + 10, y + 10], suggested: false, ...extra };
}

test('renumber numbers balloons only; suggestions keep 0', () => {
  load([row('a', 0, 0), row('s', 50, 0, { suggested: true }), row('b', 100, 0)]);
  S.renumber();
  const pos = Object.fromEntries(S.state.rows.map((r) => [r.id, r.pos]));
  assert.deepEqual(pos, { a: 1, s: 0, b: 2 });
});

test('the Suggestions filter shows suggestions only; Review and OK hide them', () => {
  load([row('a', 0, 0), row('r', 30, 0, { needs_review: true }),
        row('s', 60, 0, { suggested: true })]);
  const visible = (f) => { S.state.filter = f;
    return S.state.rows.filter(S.isVisibleRow).map((r) => r.id).sort(); };
  assert.deepEqual(visible('suggested'), ['s']);
  assert.deepEqual(visible('review'), ['r']);
  assert.deepEqual(visible('ok'), ['a']);
  assert.deepEqual(visible('all'), ['a', 'r', 's']);
  S.state.filter = 'all';
});

test('counts separate suggestions from review and ok', () => {
  load([row('a', 0, 0), row('r', 30, 0, { needs_review: true }),
        row('s', 60, 0, { suggested: true })]);
  assert.deepEqual(S.counts(), { all: 3, review: 1, ok: 1, suggested: 1 });
});

test('confirming a suggestion makes it a numbered, reviewed balloon; undo restores it', () => {
  load([row('a', 0, 0), row('s', 50, 0, { suggested: true }), row('b', 100, 0)]);
  S.renumber();
  S.apply(S.opConfirmSuggestions(['s']));
  let s = S.state.rows.find((r) => r.id === 's');
  assert.equal(s.suggested, false);
  assert.equal(s.reviewed, true);
  assert.deepEqual(S.state.rows.map((r) => r.pos), [1, 2, 3]);
  S.undo();
  s = S.state.rows.find((r) => r.id === 's');
  assert.equal(s.suggested, true);
  assert.equal(s.reviewed, false);
  assert.equal(s.pos, 0);
});

test('confirm ignores rows that are not suggestions', () => {
  load([row('a', 0, 0)]);
  S.apply(S.opConfirmSuggestions(['a']));
  assert.equal(S.state.rows[0].reviewed, false);
});

test('opBulkReview de-duplicates ids so undo restores the original value, not the applied one', () => {
  // A duplicate id made the op's own prev-map overwrite the captured original
  // with the value JUST applied, so undo "restored" the new value -- making
  // the op unrestorable and a healthy session's replay diverge from export.
  load([row('a', 0, 0, { needs_review: true })]);
  S.apply(S.opBulkReview(['a', 'a'], true));
  S.undo();
  assert.equal(S.state.rows.find((r) => r.id === 'a').reviewed, false);
});

test('opConfirmSuggestions de-duplicates ids in its own logged event', () => {
  load([row('s', 0, 0, { suggested: true })]);
  const op = S.opConfirmSuggestions(['s', 's']);
  S.apply(op);
  assert.deepEqual(op.event().ids, ['s']);
});

// The stale-tab banner (banner.js) is read-only: another tab holds the
// writer, so a further apply()/undo()/redo() here would only be refused the
// same way the next flush is -- and every edit path (table, viewer, the
// keyboard shortcuts) ultimately calls one of these three, so gating them
// here is the single chokepoint that blocks all of them at once.
test('apply() is a no-op while readOnly: no mutation, no op emitted', () => {
  load([row('a', 0, 0)]);
  S.state.readOnly = true;
  let opEmitted = false;
  const off = S.on('op', () => { opEmitted = true; });
  S.apply(S.opDeleteRow('a'));
  off();
  S.state.readOnly = false;
  assert.equal(S.state.rows.length, 1);
  assert.equal(opEmitted, false);
});

test('undo()/redo() are no-ops while readOnly', () => {
  load([row('a', 0, 0)]);
  S.apply(S.opDeleteRow('a'));
  assert.equal(S.state.rows.length, 0);
  S.state.readOnly = true;
  S.undo();
  assert.equal(S.state.rows.length, 0);   // still deleted: undo was refused
  S.state.readOnly = false;
  S.undo();
  assert.equal(S.state.rows.length, 1);   // works again once read-only lifts
  S.state.readOnly = true;
  S.redo();
  assert.equal(S.state.rows.length, 1);   // still restored: redo was refused
  S.state.readOnly = false;
});

test('setSession() and clearSession() reset readOnly: a fresh or closed drawing is never stuck read-only', () => {
  S.state.readOnly = true;
  load([row('a', 0, 0)]);
  assert.equal(S.state.readOnly, false);
  S.state.readOnly = true;
  S.clearSession();
  assert.equal(S.state.readOnly, false);
});

// Campaign C1 (plan Task 8): the journal's move_target / set_note / reasons,
// mirrored op for op so a restored review rebuilds what replay.py seals.
test('opMoveTarget moves the anchor, undoes, and emits move_target', () => {
  load([row('a', 0, 0)]);
  const op = S.opMoveTarget('a', [5, 5, 20, 20]);
  S.apply(op);
  assert.deepEqual(S.state.rows[0].target_region, [5, 5, 20, 20]);
  assert.deepEqual(op.event(), { type: 'move_target', id: 'a', box: [5, 5, 20, 20] });
  S.undo();
  assert.deepEqual(S.state.rows[0].target_region, [0, 0, 10, 10]);
});

test('opSetNote sets the drawing note and undo restores the old one', () => {
  load([row('a', 0, 0)]);
  assert.equal(S.state.note, '');
  const op = S.opSetNote('we never balloon chamfers');
  S.apply(op);
  assert.equal(S.state.note, 'we never balloon chamfers');
  assert.deepEqual(op.event(), { type: 'set_note', text: 'we never balloon chamfers' });
  S.undo();
  assert.equal(S.state.note, '');
});

test('a reason rides on edit_cell and delete_row only when given', () => {
  load([row('a', 0, 0)]);
  assert.equal('reason' in S.opEditCell('a', 'nominal', '2').event(), false);
  const withReason = S.opEditCell('a', 'nominal', '2', 'misread_digit');
  S.apply(withReason);
  assert.equal(withReason.event().reason, 'misread_digit');
  assert.equal('reason' in S.opDeleteRow('a').event(), false);
  assert.equal(S.opDeleteRow('a', 'duplicate').event().reason, 'duplicate');
});

test('opFromEvent restores move_target, set_note and reasons', () => {
  load([row('a', 0, 0)]);
  S.restoreSession({ session_id: 's', image_url: '', rows: [row('a', 0, 0)], notes: null }, [
    { seq: 1, type: 'move_target', id: 'a', box: [1, 1, 9, 9] },
    { seq: 2, type: 'set_note', text: 'n' },
    { seq: 3, type: 'edit_cell', id: 'a', field: 'nominal', old: '1', new: '3', reason: 'other' },
  ]);
  assert.deepEqual(S.state.rows[0].target_region, [1, 1, 9, 9]);
  assert.equal(S.state.note, 'n');
  assert.equal(S.state.rows[0].nominal, '3');
});

test('opFlagRows moves rows to Review as a manual flag and undo restores them exactly', () => {
  load([row('a', 0, 0),
        row('b', 50, 0, { needs_review: true, review_reasons: ['no_tolerance'] }),
        row('s', 90, 0, { suggested: true })]);
  S.apply(S.opBulkReview(['a', 'b'], true));   // setSession resets reviewed; accept for real
  const op = S.opFlagRows(['a', 'b', 's', 'a', 'ghost']);
  S.apply(op);
  const get = (id) => S.state.rows.find((r) => r.id === id);
  assert.equal(get('a').needs_review, true);
  assert.equal(get('a').reviewed, false);
  assert.deepEqual(get('a').review_reasons, ['manual']);
  assert.deepEqual(get('b').review_reasons, ['no_tolerance', 'manual']);
  assert.equal(get('s').needs_review, false);          // a suggestion is not a balloon
  assert.deepEqual(op.event(), { type: 'flag', ids: ['a', 'b', 's', 'ghost'] });
  assert.equal(S.progress().outstanding, 2);          // blocks Approve until resolved
  S.undo();                                            // undoes the flag, not the accept
  assert.equal(get('a').needs_review, false);
  assert.equal(get('a').reviewed, true);
  assert.deepEqual(get('a').review_reasons, []);
  assert.deepEqual(get('b').review_reasons, ['no_tolerance']);
  assert.equal(get('b').reviewed, true);
});

test('a flag event rebuilds the same op after a reload', () => {
  load([row('a', 0, 0)]);
  const op = S.opFromEvent({ type: 'flag', ids: ['a'] });
  S.apply(op);
  assert.equal(S.state.rows[0].needs_review, true);
});

// Review UX round, task 7: a freshly scanned row is selected so the reviewer
// sees what was added, but that selection used to stay forever and drew the
// anchor box and handles around it. Only a click on the balloon asks for the
// handles, and an empty-canvas click or Esc ends the selection.
test('clearSelection drops the selection and the anchor-handle request', () => {
  load([row('a', 0, 0)]);
  S.state.selectedId = 'a';
  S.state.anchorId = 'a';
  let selected = 'unset';
  const off = S.on('select', (id) => { selected = id; });
  S.clearSelection();
  off();
  assert.equal(S.state.selectedId, null);
  assert.equal(S.state.anchorId, null);
  assert.equal(selected, null);
});

test('an added row is selected but does not request anchor handles', () => {
  load([row('a', 0, 0)]);
  S.apply(S.opAddRow(row('n', 50, 0)));
  assert.equal(S.state.selectedId, 'n');
  assert.equal(S.showAnchorFor('n'), false);
  S.state.anchorId = 'n';
  assert.equal(S.showAnchorFor('n'), true);
  S.clearSelection();
  assert.equal(S.showAnchorFor('n'), false);
});

test('a loaded session starts with no anchor request', () => {
  S.state.anchorId = 'x';
  load([row('a', 0, 0)]);
  assert.equal(S.state.anchorId, null);
});

// Review UX round, task 8: the undo and redo buttons say what they will do.
test('undoLabel and redoLabel name the operation and its balloon number', () => {
  load([row('a', 0, 0), row('b', 100, 0), row('c', 200, 0)]);
  S.renumber();
  assert.equal(S.undoLabel(), null);
  assert.equal(S.redoLabel(), null);
  S.apply(S.opDeleteRow('b'));
  assert.equal(S.undoLabel(), 'delete balloon 2');   // the row is gone, its number is not
  S.undo();
  assert.equal(S.undoLabel(), null);
  assert.equal(S.redoLabel(), 'delete balloon 2');
  S.redo();
  S.apply(S.opEditCell('c', 'nominal', '9'));
  assert.equal(S.undoLabel(), 'edit nominal on balloon 2');   // c became number 2
  S.apply(S.opMoveRow('a', [5, 5]));
  assert.equal(S.undoLabel(), 'move balloon 1');
});

test('undoLabel covers bulk and add operations', () => {
  load([row('a', 0, 0), row('b', 100, 0)]);
  S.renumber();
  S.apply(S.opFlagRows(['a', 'b']));
  assert.equal(S.undoLabel(), 'move 2 rows to review');
  S.apply(S.opBulkReview(['a'], true));
  assert.equal(S.undoLabel(), 'accept 1 row');
  S.apply(S.opAddRow(row('n', 300, 0)));
  assert.equal(S.undoLabel(), 'add balloon 3');
});

// ---- replaceTop: a late reason swaps the op it explains (reasons.js) ----------

test('replaceTop swaps the top op for another and the journal sees undo then do', () => {
  load([row('a', 0, 0)]);
  const seen = [];
  const off = S.on('op', (e) => seen.push([e.kind, e.op.event().reason]));
  const first = S.opEditCell('a', 'nominal', '2');
  S.apply(first);
  const second = S.opEditCell('a', 'nominal', '2', 'misread_digit');
  assert.equal(S.replaceTop(first, second), true);
  off();
  assert.equal(S.state.rows[0].nominal, '2');
  assert.deepEqual(seen, [['do', undefined], ['undo', undefined], ['do', 'misread_digit']]);
  // one undo reverts the whole edit, not just the reason
  S.undo();
  assert.equal(S.state.rows[0].nominal, '1');
  assert.equal(S.canUndo(), false);
});

test('replaceTop refuses when the op is no longer on top, and changes nothing', () => {
  load([row('a', 0, 0)]);
  const first = S.opEditCell('a', 'nominal', '2');
  S.apply(first);
  S.apply(S.opEditCell('a', 'upper_tol', '+0,1'));
  assert.equal(S.replaceTop(first, S.opEditCell('a', 'nominal', '2', 'other')), false);
  assert.equal(S.state.rows[0].nominal, '2');
  assert.equal(S.state.rows[0].upper_tol, '+0,1');
});

// Stage-3 policy drops fire on FLAGGED rows too, so a tray row can carry
// needs_review. It is still not a balloon: nothing about it is unresolved.
test('a flagged suggestion is a suggestion: not in Review or OK, not in the review count', () => {
  load([row('r', 0, 0, { needs_review: true }),
        row('fs', 30, 0, { suggested: true, needs_review: true })]);
  const visible = (f) => { S.state.filter = f;
    return S.state.rows.filter(S.isVisibleRow).map((r) => r.id); };
  assert.deepEqual(visible('review'), ['r']);
  assert.deepEqual(visible('ok'), []);
  assert.deepEqual(visible('all'), ['r', 'fs']);
  assert.deepEqual(visible('suggested'), ['fs']);
  assert.deepEqual(S.counts(), { all: 2, review: 1, ok: 0, suggested: 1 });
  S.state.filter = 'all';
});

test('confirming a flagged suggestion resolves it: it never was, and never becomes, an open flag', () => {
  load([row('fs', 0, 0, { suggested: true, needs_review: true })]);
  assert.deepEqual(S.progress(), { resolved: 0, total: 0, outstanding: 0, unchecked: 0 });
  S.apply(S.opConfirmSuggestions(['fs']));
  // Now a balloon that was flagged AND confirmed by the reviewer: resolved.
  assert.deepEqual(S.progress(), { resolved: 1, total: 1, outstanding: 0, unchecked: 0 });
  assert.equal(S.canFinish(), true);
  S.undo();
  assert.deepEqual(S.progress(), { resolved: 0, total: 0, outstanding: 0, unchecked: 0 });
});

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

test('opDeleteRegion clears selection and anchor independently', () => {
  load([row('a', 0, 0), row('k', 400, 0)]);
  S.renumber();
  S.state.selectedId = 'k'; S.state.anchorId = 'a';
  S.apply(S.opDeleteRegion([0, 0, 50, 50], ['a'], 'other_article'));
  assert.equal(S.state.anchorId, null);
  assert.equal(S.state.selectedId, 'k');
});

test('opDeleteRegion describe counts only rows actually removed', () => {
  load([row('k', 400, 0)]);
  const op = S.opDeleteRegion([0, 0, 50, 50], ['gone', 'gone2'], 'other_article');
  S.apply(op);
  assert.equal(op.describe(), 'remove 0 balloons (region)');
});

// F1: the UI numbers by the same rule as the pipeline when the proposal
// carries views, and keeps the banded order when it does not (pre-F1 records).
test('renumber follows the views when the session has them', () => {
  S.setSession({ session_id: 's', image_url: '', notes: null,
                 views: [[0, 0, 100, 100]], title_box: null,
                 rows: [row('br', 98, 98), row('tl', -2, -2), row('tr', 98, -2), row('bl', -2, 98)] });
  S.renumber();
  assert.deepEqual(S.state.rows.map((r) => r.id), ['tl', 'tr', 'br', 'bl']);
  assert.deepEqual(S.state.rows.map((r) => r.pos), [1, 2, 3, 4]);
});

// F1.3a review fix: a stored `view` (ink membership) overrides the box rule,
// so a dragged anchor that kept its old part stayed numbered inside the OLD
// part's spiral while sitting in another one -- a long jump in the client's
// numbering. Moving the anchor forgets the membership (the box rule follows
// the anchor, like a UI-added row); undo restores it.
test('opMoveTarget clears the row view so the box rule follows the anchor; undo restores it', () => {
  S.setSession({ session_id: 's', image_url: '', notes: null, title_box: null,
                 views: [[0, 0, 100, 100], [200, 0, 300, 100]],
                 rows: [row('a', 0, 0, { view: 0 }), row('b', 50, 50, { view: 0 }),
                        row('c', 200, 0, { view: 1 })] });
  S.renumber();
  const get = (id) => S.state.rows.find((r) => r.id === id);
  assert.deepEqual([get('a').pos, get('b').pos, get('c').pos], [1, 2, 3]);
  S.apply(S.opMoveTarget('a', [280, 80, 290, 90]));   // bottom-right of the right part
  assert.equal(get('a').view, null);
  // b alone in the left part, then the right part's spiral: c (top-left), a.
  assert.deepEqual([get('b').pos, get('c').pos, get('a').pos], [1, 2, 3]);
  S.undo();
  assert.equal(get('a').view, 0);
  assert.deepEqual([get('a').pos, get('b').pos, get('c').pos], [1, 2, 3]);
});

test('without views renumber keeps the banded order', () => {
  load([row('b', 100, 0), row('a', 0, 0), row('c', 0, 200)]);
  S.renumber();
  assert.deepEqual(S.state.rows.map((r) => r.id), ['a', 'b', 'c']);
  assert.equal(S.state.views, null);
});

test('renumber reorders state.rows in place', () => {
  load([row('b', 100, 0), row('a', 0, 0)]);
  const same = S.state.rows;
  S.renumber();
  assert.equal(S.state.rows, same);
});

// F1.3b: the proposal's stored outlines make the UI order each view along its
// outline (v4), the same as the pipeline did at extraction.
test('renumber orders by the view outlines the session carries; clearSession forgets them', async () => {
  const N = await import('../../app/static/js/numbering.js');
  const views = [[0, 0, 1000, 1000]];
  const outlines = [[[0, 0], [1000, 0], [1000, 1000], [0, 1000]]];
  const mk = () => [row('r0', 295, 495), row('r1', 95, 5), row('r2', 5, 495)];
  const payload = (extra) => ({ session_id: 's', image_url: '', notes: null,
                                views, title_box: null, rows: mk(), ...extra });
  S.setSession(payload({ view_outlines: outlines }));
  S.renumber();
  const pos = (id) => S.state.rows.find((r) => r.id === id).pos;
  assert.deepEqual([pos('r1'), pos('r2'), pos('r0')], [1, 2, 3]);
  assert.deepEqual(S.state.viewOutlines, outlines);
  // Without outlines: whatever the outline-free rule gives, computed here.
  const rows = mk();
  const want = N.orderIndices(rows.map((r) => [(r.target_region[0] + r.target_region[2]) / 2,
                                               (r.target_region[1] + r.target_region[3]) / 2]),
                              rows.map((r) => r.id), views, null).map((i) => rows[i].id);
  S.setSession(payload({}));
  assert.equal(S.state.viewOutlines, null);
  S.renumber();
  assert.deepEqual(S.state.rows.map((r) => r.id), want);
  S.setSession(payload({ view_outlines: outlines }));
  S.clearSession();
  assert.equal(S.state.viewOutlines, null);
});

test('clearSession forgets the views', () => {
  S.setSession({ session_id: 's', image_url: '', notes: null, views: [[0, 0, 1, 1]],
                 title_box: [0, 0, 1, 1], rows: [] });
  S.clearSession();
  assert.equal(S.state.views, null);
  assert.equal(S.state.titleBox, null);
});

// ---- manual order (set_order) ------------------------------------------
// Operator feedback 2026-12-03: the spiral can number a view wrongly, so the
// reviewer moves a balloon to the number they want. The correction has to
// outlive every later renumber() (an add, a delete, an anchor move) and
// rebuild identically from the journal on reopen.

const order = () => S.state.rows.filter((r) => !r.suggested).map((r) => r.id);

test('set_order moves a balloon, renumbers, and undo restores the spiral', () => {
  load([row('a', 0, 0), row('b', 100, 0), row('c', 200, 0)]);
  S.renumber();
  S.apply(S.opSetOrder('a', 'c'));
  assert.deepEqual(order(), ['b', 'c', 'a']);
  assert.deepEqual(S.state.rows.map((r) => r.pos), [1, 2, 3]);
  S.undo();
  assert.deepEqual(order(), ['a', 'b', 'c']);
  S.redo();
  assert.deepEqual(order(), ['b', 'c', 'a']);
});

test('a manual order survives later renumbers (add, delete, anchor move)', () => {
  load([row('a', 0, 0), row('b', 100, 0), row('c', 200, 0)]);
  S.renumber();
  S.apply(S.opSetOrder('c', null));                 // c a b
  S.apply(S.opAddRow(row('z', 300, 0)));            // spiral puts z last
  assert.deepEqual(order(), ['c', 'a', 'b', 'z']);
  S.apply(S.opDeleteRow('a'));
  assert.deepEqual(order(), ['c', 'b', 'z']);
  S.apply(S.opMoveTarget('b', [101, 1, 111, 11]));
  assert.deepEqual(order(), ['c', 'b', 'z']);
});

test('undoing a delete puts the row back where the manual order had it', () => {
  load([row('a', 0, 0), row('b', 100, 0), row('c', 200, 0)]);
  S.renumber();
  S.apply(S.opSetOrder('a', 'c'));                  // b c a
  S.apply(S.opDeleteRow('a'));
  S.undo();
  assert.deepEqual(order(), ['b', 'c', 'a']);
});

test('set_order journals id and anchor, and rebuilds from its own event', () => {
  load([row('a', 0, 0), row('b', 100, 0)]);
  S.renumber();
  const op = S.opSetOrder('a', 'b');
  assert.deepEqual(op.event(), { type: 'set_order', id: 'a', after: 'b' });
  assert.deepEqual(S.opFromEvent({ type: 'set_order', id: 'a', after: null }).event(),
    { type: 'set_order', id: 'a', after: null });
});

test('a fresh session starts with no manual order', () => {
  load([row('a', 0, 0), row('b', 100, 0)]);
  S.renumber();
  S.apply(S.opSetOrder('a', 'b'));
  load([row('a', 0, 0), row('b', 100, 0)]);
  S.renumber();
  assert.deepEqual(order(), ['a', 'b']);
});

// F1.3b review fix: the pipeline numbers CONFIRMED rows only, so the UI must
// order them without the suggestions. A suggestion just outside the outline
// (depth 0) became its own band and ended where the confirmed band then
// started, so confirmed numbers differed from the export's and jumped on the
// reviewer's first edit. Suggestions are ordered among themselves afterwards.
test('renumber orders confirmed rows without suggestions, which follow with pos 0', async () => {
  const N = await import('../../app/static/js/numbering.js');
  const views = [[0, 0, 1000, 1000]];
  const outlines = [[[0, 0], [1000, 0], [1000, 1000], [0, 1000]]];
  const confirmed = () => [row('c0', 695, 695), row('c1', 295, 295), row('c2', 695, 295),
                           row('c3', 295, 695)];
  const sugg = row('s', 1005, 1005, { suggested: true });
  const want = (() => {
    const rows = confirmed();
    return N.orderIndices(rows.map((r) => [(r.target_region[0] + r.target_region[2]) / 2,
                                           (r.target_region[1] + r.target_region[3]) / 2]),
                          rows.map((r) => r.id), views, null, null, outlines).map((i) => rows[i].id);
  })();
  S.setSession({ session_id: 's', image_url: '', notes: null, views, title_box: null,
                 view_outlines: outlines, rows: [sugg, ...confirmed()] });
  S.renumber();
  const ids = S.state.rows.map((r) => r.id);
  assert.deepEqual(ids.slice(0, 4), want);
  assert.deepEqual(ids.slice(4), ['s']);
  assert.deepEqual(S.state.rows.map((r) => r.pos), [1, 2, 3, 4, 0]);
});
