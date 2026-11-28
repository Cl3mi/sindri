// The balloon's hover text. A tray row is "not ballooned" for two different
// reasons (low confidence, or a policy class that is often read at 0.99+), so
// the tooltip states the fact and lets the row's own reasons say why.
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { markerTitle } = await import('../../app/static/js/marker.js');

test('a suggestion says it is not ballooned, then its own reasons', () => {
  const r = { suggested: true, needs_review: true,
              review_reasons: ['no tolerance read', 'count (e.g. 4x) — confirm to add'] };
  assert.equal(markerTitle(r),
    'Not ballooned · no tolerance read, count (e.g. 4x) — confirm to add');
});

test('a suggestion never claims low confidence on its own', () => {
  assert.equal(markerTitle({ suggested: true, review_reasons: [] }), 'Not ballooned');
  assert.doesNotMatch(markerTitle({ suggested: true, review_reasons: ['x'] }), /Low confidence/);
});

test('a balloon keeps its position and reasons', () => {
  assert.equal(markerTitle({ suggested: false, pos: 7, review_reasons: ['a'] }), 'Pos 7 · a');
  assert.equal(markerTitle({ pos: 3 }), 'Pos 3');
});
