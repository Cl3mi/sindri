// The table's "Read" column shows what the reader actually returned, because
// the columns drop some of it by design (R -> Radius, MIN -> a tolerance 0,
// a "(2x)" count). Operator feedback 2026-12-03.
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { rawRead } = await import('../../app/static/js/rawread.js');

test('rawRead is the reader\'s text with whitespace collapsed', () => {
  assert.equal(rawRead({ raw_text: 'R2 (2x)' }), 'R2 (2x)');
  assert.equal(rawRead({ raw_text: '  18 \n MIN ' }), '18 MIN');
});

test('rawRead is empty, never "undefined", when nothing was read', () => {
  assert.equal(rawRead({}), '');
  assert.equal(rawRead({ raw_text: null }), '');
  assert.equal(rawRead(undefined), '');
});

const { takeover } = await import('../../app/static/js/rawread.js');

test('takeover offers the read as the nominal, unless it is empty or already there', () => {
  // The Read column's click ("use this as the nominal", operator 2026-12-03):
  // the reviewer decides per row, so the rule only refuses a no-op.
  assert.equal(takeover({ raw_text: '18 MIN', nominal: '18' }), '18 MIN');
  assert.equal(takeover({ raw_text: ' R6 \n (2x) ', nominal: '6 (2x)' }), 'R6 (2x)');
  assert.equal(takeover({ raw_text: '18 MIN', nominal: '18 MIN' }), null);
  assert.equal(takeover({ raw_text: '', nominal: '18' }), null);
  assert.equal(takeover({ nominal: '18' }), null);
  assert.equal(takeover(undefined), null);
});

test('takeover never offers a suggestion: it is not a balloon yet', () => {
  assert.equal(takeover({ raw_text: '18 MIN', nominal: '18', suggested: true }), null);
});
