// Run with: node --experimental-test-module-mocks --test src/components/conversationSearchText.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { highlightParts, searchable, MIN_SEARCH_CHARS } from './conversationSearchText.ts';

test('the first match is marked in any case and the rest is kept whole', () => {
  assert.deepEqual(highlightParts('my Passport expires soon', 'passport'), [
    { text: 'my ', hit: false }, { text: 'Passport', hit: true }, { text: ' expires soon', hit: false },
  ]);
  assert.deepEqual(highlightParts('passport', 'PASSPORT'), [{ text: 'passport', hit: true }]);
});

test('no match, an empty query or an empty line mark nothing and lose no text', () => {
  assert.deepEqual(highlightParts('nothing here', 'zzz'), [{ text: 'nothing here', hit: false }]);
  assert.deepEqual(highlightParts('some text', '  '), [{ text: 'some text', hit: false }]);
  assert.deepEqual(highlightParts('', 'x'), []);
  assert.equal(highlightParts('a <b>bold</b> & more', 'bold').map(p => p.text).join(''), 'a <b>bold</b> & more');
});

test('only a query of two characters or more is sent, with spaces collapsed', () => {
  assert.equal(MIN_SEARCH_CHARS, 2);
  assert.equal(searchable(' a '), '');
  assert.equal(searchable('  hello    there '), 'hello there');
  assert.equal(searchable(''), '');
});
