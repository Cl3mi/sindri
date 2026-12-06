// The numbering rule's JS mirror (F1 design §3, F1.2 plan).
// Same cases as tests/test_numbering.py; tests/test_numbering_parity.py fuzzes both.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { NUMBERING, orderIndices, orderRows, pointOf } from '../../app/static/js/numbering.js';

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

// (150, 50) is right of V: one layer with (50, 0), top-left-most, so first.
test('points outside the view still number with it', () => {
  assert.deepEqual(orderIndices([[150, 50], [50, 0]], ids(2), [V], null), [1, 0]);
});

// Same x + y: a two-point layer is thin, read along x (square box) from the
// end nearer the top-left; a tie starts at the smaller x.
test('a two-point layer starts at the smaller x on an x plus y tie', () => {
  assert.deepEqual(orderIndices([[90, 10], [100, 0]], ids(2), [V], null), [0, 1]);
});

test('nearest-view tie goes to the smaller box', () => {
  const big = [0, 0, 100, 100], small = [200, 0, 250, 50];
  assert.deepEqual(orderIndices([[150, 25], [50, 50]], ids(2), [big, small], null), [1, 0]);
});

// p = (160, 50): A is 60 px away (squared 3600, Manhattan 60), B 40 px in x and
// y (3200, 80). Euclid says B; Manhattan would give [1, 0, 2, 3]. A's two
// points are a thin pair, read from the smaller x on their x + y tie.
test('nearest view is by euclidean distance', () => {
  const a = [0, 0, 100, 100], b = [200, 90, 300, 190];
  const pts = [[160, 50], [50, 50], [10, 90], [250, 150]];
  assert.deepEqual(orderIndices(pts, ids(4), [a, b], null), [2, 1, 0, 3]);
});

test('title block is banded then x', () => {
  const title = [200, 0, 400, 100];
  assert.deepEqual(orderIndices([[300, 10], [250, 25]], ids(2), [V], title), [1, 0]);
  assert.deepEqual(orderIndices([[300, 10], [250, 40]], ids(2), [V], title), [0, 1]);
});

test('an empty title box is no title box', () => {
  assert.deepEqual(orderIndices([[50, 50]], ids(1), [V], []), [0]);
});

test('the version is recorded', () => {
  assert.equal(NUMBERING, 'views-spiral-v4');
});

test('stored view wins over the containing box; none keeps v2', () => {
  const views = [[0, 0, 1000, 1000], [400, 400, 600, 600]];
  const pts = [[450, 450], [100, 100], [900, 900]], ids = ['a', 'b', 'c'];
  const v2 = orderIndices(pts, ids, views, null);
  assert.deepEqual(orderIndices(pts, ids, views, null, [null, null, null]), v2);
  assert.notDeepEqual(orderIndices(pts, ids, views, null, [0, 0, 0]), v2);
  assert.equal(NUMBERING, 'views-spiral-v4');
});

test('orderRows reads the stored view of each row', () => {
  const views = [[0, 0, 1000, 1000], [400, 400, 600, 600]];
  const at = (id, x, y, view) => ({ id, target_region: [x, y, x, y], view });
  const rows = (view) => [at('a', 450, 450, view), at('b', 100, 100, view), at('c', 900, 900, view)];
  assert.deepEqual(orderRows(rows(undefined), views, null).map((r) => r.id), ['b', 'c', 'a']);
  assert.deepEqual(orderRows(rows(0), views, null).map((r) => r.id), ['b', 'a', 'c']);
});

const RING = { TL: [0, 0], TM: [50, 0], TR: [100, 0], RM: [100, 50], BR: [100, 100],
               BMj: [50, 97], BL: [0, 100], LM: [0, 50], C: [50, 50] };
// Names in numbering order; points fed in REVERSED key order.
function names(named, views) {
  const keys = Object.keys(named).reverse();
  return orderIndices(keys.map((k) => named[k]), keys, views, null).map((i) => keys[i]);
}

test('a jittered edge point stays on the outer layer', () => {
  assert.deepEqual(names(RING, [V]), ['TL', 'TM', 'TR', 'RM', 'BR', 'BMj', 'BL', 'LM', 'C']);
});

test('layers do not depend on the view box', () => {
  assert.deepEqual(names(RING, [[0, 0, 300, 100]]),
                   ['TL', 'TM', 'TR', 'RM', 'BR', 'BMj', 'BL', 'LM', 'C']);
});

test('a point beyond the tolerance is the next layer', () => {
  const named = {};
  for (const k of ['TL', 'TM', 'TR', 'RM', 'BR', 'BL', 'LM']) named[k] = RING[k];
  named.P = [50, 80];
  assert.deepEqual(names(named, [[0, 0, 300, 100]]),
                   ['TL', 'TM', 'TR', 'RM', 'BR', 'BL', 'LM', 'P']);
});

test('two inner layers then the centre', () => {
  const named = { oTL: [0, 0], oTR: [100, 0], oBR: [100, 100], oBL: [0, 100],
                  iTL: [30, 30], iTR: [70, 30], iBR: [70, 70], iBL: [30, 70], C: [50, 50] };
  assert.deepEqual(names(named, [V]),
                   ['oTL', 'oTR', 'oBR', 'oBL', 'iTL', 'iTR', 'iBR', 'iBL', 'C']);
});

test('collinear points form one layer from the top-left one', () => {
  assert.deepEqual(orderIndices([[20, 20], [0, 0], [10, 10]], ids(3), [V], null), [1, 2, 0]);
});

test('duplicate points are one layer and the id decides', () => {
  assert.deepEqual(orderIndices([[50, 50], [50, 50], [50, 50]], ['b', 'c', 'a'], [V], null),
                   [2, 0, 1]);
});

const BIG = [[0, 0, 1000, 1000]];
const seq = (n) => Array.from({ length: n }, (_, i) => i);

// Around the centroid, +-2 px jitter makes an angle sort zig-zag; a thin layer
// is read along its axis from the top-left end.
test('a jittered row reads left to right', () => {
  const pts = Array.from({ length: 8 }, (_, k) => [100 * k, 500 + (k % 2 ? 2 : -2)]);
  assert.deepEqual(orderIndices(pts, ids(8), BIG, null), seq(8));
});

test('a jittered column reads top to bottom', () => {
  const pts = Array.from({ length: 8 }, (_, k) => [500 + (k % 2 ? 2 : -2), 100 * k]);
  assert.deepEqual(orderIndices(pts, ids(8), BIG, null), seq(8));
  const perm = [5, 2, 7, 0, 3, 6, 1, 4];
  assert.deepEqual(orderIndices(perm.map((i) => pts[i]), ids(8), BIG, null),
                   seq(8).map((k) => perm.indexOf(k)));
});

test('a near-collinear inner layer inside a ring is numbered in order', () => {
  const ring = [[0, 0], [500, 0], [1000, 0], [1000, 500], [1000, 1000], [500, 1000], [0, 1000], [0, 500]];
  const inner = [[300, 498], [400, 503], [500, 497], [600, 502], [700, 499]];
  const pts = ring.concat(inner);
  const rids = pts.map((_, i) => `r${String(i).padStart(2, '0')}`);
  assert.deepEqual(orderIndices(pts, rids, BIG, null), seq(13));
});

test('a row is read from the end nearer the top-left', () => {
  const up = seq(6).map((k) => [100 * k, 500 - 10 * k]);
  assert.deepEqual(orderIndices(up, ids(6), BIG, null), seq(6));
  const down = seq(6).map((k) => [100 * k, 500 + 10 * k]);
  assert.deepEqual(orderIndices(down.slice().reverse(), ids(6), BIG, null), [5, 4, 3, 2, 1, 0]);
});

test('v4 reads band 0 along the outline and spirals in', () => {
  const sq = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]];
  const pts = [[500, 700], [10, 500], [700, 500], [990, 500], [100, 10],
               [300, 500], [500, 990], [500, 300]];
  const ids = pts.map((_, i) => `r${i}`);
  const got = orderIndices(pts, ids, [[0, 0, 1000, 1000]], null, null, [sq]).map((i) => pts[i]);
  assert.deepEqual(got, [[100, 10], [990, 500], [500, 990], [10, 500],
                         [300, 500], [500, 300], [700, 500], [500, 700]]);
  assert.equal(NUMBERING, 'views-spiral-v4');
});
