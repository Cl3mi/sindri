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

test('keyAction does not throw on an event with no string key', () => {
  // Chrome autofill, IME and some synthetic keydowns arrive without a key; a
  // throw here would break the document-level handler it is wired into.
  assert.equal(keyAction(key(undefined)), null);
  assert.equal(keyAction(key(null)), null);
});

test('keyAction ignores the Unidentified and Dead key names', () => {
  assert.equal(keyAction(key('Unidentified')), null);
  assert.equal(keyAction(key('Dead')), null);
});

test('keyAction: Shift+Enter does not accept', () => {
  assert.equal(keyAction(key('Enter', { shiftKey: true })), null);
  assert.equal(keyAction(key('Enter')), 'accept');
});

test('keyAction: Alt+Shift+arrow is the x10 nudge (the viewer reads shiftKey)', () => {
  assert.equal(keyAction(key('ArrowLeft', { altKey: true, shiftKey: true })), 'nudge');
});

test('stepId with nothing selected never returns undefined', () => {
  // A visible set that matches no id in the list must give null, not undefined.
  assert.equal(stepId(['a'], new Set(['z']), null, 1), null);
  assert.equal(stepId(['a'], new Set(['z']), null, -1), null);
});

test('statusText shows the position in the list and the keys', () => {
  assert.equal(statusText(['a', 'c', 'd'], 'c'),
               '2 / 3 · ↓/J next · Enter accept · E edit · Del delete');
  assert.ok(statusText(['a'], null).startsWith('– / 1'));
});
