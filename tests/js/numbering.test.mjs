// The F1 numbering rule's JS mirror (docs/plans/2026-11-29-f1-numbering-design.md §3).
// Same cases as tests/test_numbering.py; tests/test_numbering_parity.py fuzzes both.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { orderIndices, orderRows, pointOf } from '../../app/static/js/numbering.js';

const V = [0, 0, 100, 100];
const ids = (n) => Array.from({ length: n }, (_, i) => `r${i}`);

test('no views is the banded order', () => {
  const pts = [[50, 100], [10, 100], [500, 10], [5, 200]];
  assert.deepEqual(orderIndices(pts, ids(4), null, null), [2, 1, 0, 3]);
  assert.deepEqual(orderIndices(pts, ids(4), [], null), [2, 1, 0, 3]);
});

test('half band rounds up', () => {
  assert.deepEqual(orderIndices([[0, 30], [100, 0]], ids(2), null, null), [1, 0]);
});

test('outer ring runs clockwise from the top-left', () => {
  const pts = [[100, 100], [0, 0], [0, 100], [100, 0], [50, 0], [100, 50]];
  assert.deepEqual(orderIndices(pts, ids(6), [V], null), [1, 4, 3, 5, 0, 2]);
});

test('outer ring before inner rings', () => {
  assert.deepEqual(orderIndices([[50, 50], [100, 50]], ids(2), [V], null), [1, 0]);
});

test('views in reading order, title block last', () => {
  const left = [0, 0, 100, 100], right = [200, 5, 300, 100], below = [0, 300, 100, 400];
  const title = [200, 300, 300, 400];
  const pts = [[250, 350], [50, 350], [250, 50], [50, 50]];
  assert.deepEqual(orderIndices(pts, ids(4), [below, right, left], title), [3, 2, 1, 0]);
});

test('smallest containing view wins, outsiders go to the nearest', () => {
  const big = [0, 0, 1000, 1000], small = [400, 400, 600, 600], far = [2000, 0, 2100, 100];
  assert.deepEqual(orderIndices([[1900, 50], [500, 500], [10, 10]], ids(3), [big, small, far], null),
                   [2, 0, 1]);
});

test('ties break on y, x, then id', () => {
  assert.deepEqual(orderIndices([[50, 50], [50, 50]], ['b', 'a'], [V], null), [1, 0]);
});

test('pointOf: anchor centre, else bubble, else origin', () => {
  assert.deepEqual(pointOf({ target_region: [0, 0, 10, 20], balloon_xy: [99, 99] }), [5, 10]);
  assert.deepEqual(pointOf({ target_region: null, balloon_xy: [3, 4] }), [3, 4]);
  assert.deepEqual(pointOf({}), [0, 0]);
});

test('orderRows returns the rows themselves in order', () => {
  const a = { id: 'a', target_region: [90, 0, 110, 10] }, b = { id: 'b', target_region: [0, 0, 10, 10] };
  assert.deepEqual(orderRows([a, b], null, null).map((r) => r.id), ['b', 'a']);
});

test('title block wins over a view containing the point', () => {
  assert.deepEqual(orderIndices([[90, 90], [50, 50]], ids(2), [V], [60, 60, 100, 100]), [1, 0]);
});

test('views in one band run left to right whatever their tops', () => {
  const a = [0, 5, 100, 100], b = [200, 0, 300, 100], c = [0, 300, 100, 400];
  assert.deepEqual(orderIndices([[250, 50], [50, 50], [50, 350]], ids(3), [a, b, c], null), [1, 0, 2]);
});

test('points outside the view are clamped onto its edge', () => {
  assert.deepEqual(orderIndices([[150, 50], [50, 0]], ids(2), [V], null), [1, 0]);
});

test('rings are thirds of the half size', () => {
  const a = [85, 50], b = [50, 19];
  assert.deepEqual(orderIndices([b, a], ids(2), [V], null), [1, 0]);
});

test('ties break on y before x', () => {
  assert.deepEqual(orderIndices([[90, 10], [100, 0]], ids(2), [V], null), [1, 0]);
});

test('nearest-view tie goes to the smaller box', () => {
  const big = [0, 0, 100, 100], small = [200, 0, 250, 50];
  assert.deepEqual(orderIndices([[150, 25], [50, 50]], ids(2), [big, small], null), [1, 0]);
});

test('nearest view is by euclidean distance', () => {
  const a = [0, 0, 100, 100], b = [180, 100, 280, 200];
  assert.deepEqual(orderIndices([[130, 130], [50, 50]], ids(2), [a, b], null), [0, 1]);
});

test('title block is banded then x', () => {
  const title = [200, 0, 400, 100];
  assert.deepEqual(orderIndices([[300, 10], [250, 25]], ids(2), [V], title), [1, 0]);
  assert.deepEqual(orderIndices([[300, 10], [250, 40]], ids(2), [V], title), [0, 1]);
});

test('an empty title box is no title box', () => {
  assert.deepEqual(orderIndices([[50, 50]], ids(1), [V], []), [0]);
});
