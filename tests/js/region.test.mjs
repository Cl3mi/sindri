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

test('an anchor that overlaps the region but is centred outside is not caught', () => {
  assert.deepEqual(ids(rowsInRegion([r('o', [90, 90, 200, 200], null)], [0, 0, 100, 100])), []);
});

test('a centre exactly on the min corner is caught', () => {
  assert.deepEqual(ids(rowsInRegion([r('c', [-5, -5, 5, 5], null)], [0, 0, 100, 100])), ['c']);
});

test('the phase leaves open before apply runs, so a cancelling listener cannot undo the commit', () => {
  let p;
  const io = { rows: () => [{ id: 'a' }], makeOp: (b, i, why) => ({ i, why }),
               apply: () => { assert.equal(p.phase, 'done'); p.cancel(); } };
  p = createRegionPreview([0, 0, 9, 9], [{ id: 'a' }], io);
  assert.equal(p.commit('other_article'), true);
  assert.equal(p.phase, 'done');
});

test('a read-only session commits nothing and leaves the preview open', () => {
  // apply() refuses silently when another tab holds the writer; a "Removed"
  // toast over a delete that never happened would be a lie.
  const { applied, io } = rig(['a']);
  const p = createRegionPreview([0, 0, 9, 9], [{ id: 'a' }], { ...io, readOnly: () => true });
  assert.equal(p.commit('other_article'), false);
  assert.equal(p.phase, 'open');
  assert.equal(applied.length, 0);
});
