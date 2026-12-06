// Manual balloon order (operator feedback 2026-12-03): the spiral numbering
// is a starting point and the reviewer can correct it. A correction is
// RELATIVE ("directly after balloon X"), so a later add or delete elsewhere
// cannot shift what an earlier move meant. Pure, so node pins every rule.
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { applyOrderMoves, moveFor } = await import('../../app/static/js/reorder.js');

const rows = (...ids) => ids.map((id) => ({ id }));
const ids = (rs) => rs.map((r) => r.id);

test('moveFor: typing a number puts the balloon at that position', () => {
  const rs = rows('a', 'b', 'c', 'd');
  assert.deepEqual(moveFor(rs, 'a', 3), { id: 'a', after: 'c' });   // b c [a] d
  assert.deepEqual(moveFor(rs, 'd', 1), { id: 'd', after: null });  // first
  assert.deepEqual(moveFor(rs, 'c', 2), { id: 'c', after: 'a' });
});

test('moveFor: out-of-range numbers are clamped, the current number is no move', () => {
  const rs = rows('a', 'b', 'c');
  assert.deepEqual(moveFor(rs, 'a', 99), { id: 'a', after: 'c' });
  assert.deepEqual(moveFor(rs, 'c', 0), { id: 'c', after: null });
  assert.equal(moveFor(rs, 'b', 2), null);
  assert.equal(moveFor(rs, 'a', 1), null);
});

test('moveFor: junk input and unknown ids are no move, never a throw', () => {
  const rs = rows('a', 'b');
  assert.equal(moveFor(rs, 'a', NaN), null);
  assert.equal(moveFor(rs, 'a', 1.5), null);
  assert.equal(moveFor(rs, 'zzz', 2), null);
});

test('moveFor counts balloons only: suggestions have no number to land on', () => {
  const rs = [{ id: 'a' }, { id: 's', suggested: true }, { id: 'b' }, { id: 'c' }];
  assert.deepEqual(moveFor(rs, 'a', 2), { id: 'a', after: 'b' });
  assert.equal(moveFor(rs, 's', 1), null);
});

test('applyOrderMoves places a row after another, or first', () => {
  assert.deepEqual(ids(applyOrderMoves(rows('a', 'b', 'c', 'd'), [{ id: 'a', after: 'c' }])),
    ['b', 'c', 'a', 'd']);
  assert.deepEqual(ids(applyOrderMoves(rows('a', 'b', 'c'), [{ id: 'c', after: null }])),
    ['c', 'a', 'b']);
});

test('moves apply in order, so a later move can build on an earlier one', () => {
  const out = applyOrderMoves(rows('a', 'b', 'c', 'd'),
    [{ id: 'a', after: 'd' }, { id: 'b', after: 'a' }]);
  assert.deepEqual(ids(out), ['c', 'd', 'a', 'b']);
});

test('a move whose row or anchor is gone is skipped, the rest still apply', () => {
  const out = applyOrderMoves(rows('a', 'b', 'c'),
    [{ id: 'gone', after: 'a' }, { id: 'a', after: 'gone' }, { id: 'c', after: null }]);
  assert.deepEqual(ids(out), ['c', 'a', 'b']);
});

test('a move after itself is a no-op and the input is not mutated', () => {
  const rs = rows('a', 'b');
  assert.deepEqual(ids(applyOrderMoves(rs, [{ id: 'a', after: 'a' }])), ['a', 'b']);
  applyOrderMoves(rs, [{ id: 'b', after: null }]);
  assert.deepEqual(ids(rs), ['a', 'b']);
});

test('moveFor then applyOrderMoves lands the balloon on the typed number', () => {
  const rs = rows('a', 'b', 'c', 'd', 'e');
  for (const [id, n] of [['a', 4], ['e', 1], ['c', 5], ['b', 2]]) {
    const m = moveFor(rs, id, n);
    if (!m) continue;
    assert.equal(ids(applyOrderMoves(rs, [m])).indexOf(id) + 1, n, `${id} -> ${n}`);
  }
});

const { dropMove } = await import('../../app/static/js/reorder.js');

test('dropMove: dropping on the lower half of a row lands after it', () => {
  const rs = rows('a', 'b', 'c', 'd');
  assert.deepEqual(dropMove(rs, 'a', 'c', true), { id: 'a', after: 'c' });
});

test('dropMove: dropping on the upper half lands before it, i.e. after its predecessor', () => {
  const rs = rows('a', 'b', 'c', 'd');
  assert.deepEqual(dropMove(rs, 'd', 'b', false), { id: 'd', after: 'a' });
  assert.deepEqual(dropMove(rs, 'd', 'a', false), { id: 'd', after: null });
});

test('dropMove: a drop that would not change the order is no move', () => {
  const rs = rows('a', 'b', 'c');
  assert.equal(dropMove(rs, 'b', 'b', true), null);    // on itself
  assert.equal(dropMove(rs, 'b', 'a', true), null);    // already right after a
  assert.equal(dropMove(rs, 'b', 'c', false), null);   // already right before c
  assert.equal(dropMove(rs, 'a', 'a', false), null);
});

test('dropMove: unknown ids are no move', () => {
  assert.equal(dropMove(rows('a', 'b'), 'x', 'a', true), null);
  assert.equal(dropMove(rows('a', 'b'), 'a', 'x', true), null);
});

test('dropMove then applyOrderMoves puts the row where it was dropped', () => {
  const rs = rows('a', 'b', 'c', 'd');
  const m = dropMove(rs, 'a', 'c', false);             // before c: b [a] c d
  assert.deepEqual(ids(applyOrderMoves(rs, [m])), ['b', 'a', 'c', 'd']);
});

// renumber() puts every suggestion after the balloons, so a drop on or below a
// suggestion row can only mean "after the last balloon"; naming the suggestion
// would be skipped as a missing anchor and journal a move that does nothing.
test('dropMove: a drop on a suggestion row lands after the last balloon', () => {
  const rs = [{ id: 'a' }, { id: 'b' }, { id: 'c' }, { id: 's', suggested: true }];
  const mv = dropMove(rs, 'a', 's', true);
  assert.deepEqual(mv, { id: 'a', after: 'c' });
  const balloons = rs.filter((r) => !r.suggested);
  assert.deepEqual(ids(applyOrderMoves(balloons, [mv])), ['b', 'c', 'a']);
  // already last: nothing to journal
  assert.equal(dropMove(rs, 'c', 's', true), null);
  // the only balloon: first, which is where it already is
  assert.equal(dropMove([{ id: 'a' }, { id: 's', suggested: true }], 'a', 's', true), null);
});
