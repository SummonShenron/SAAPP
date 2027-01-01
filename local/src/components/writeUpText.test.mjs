import assert from 'node:assert/strict';
import { test } from 'node:test';
import { lastLookLine, quoteLabel, skippedLine, writeUpMarkdown } from './writeUpText.ts';

const day = () => 'today';

test('the last look is said in words', () => {
  assert.equal(lastLookLine(null, day), '');
  assert.equal(lastLookLine({ at: 'x', outcome: 'written', title: 'Desktop apps', reason: '' }, day), 'Last looked today: wrote "Desktop apps".');
  assert.equal(lastLookLine({ at: 'x', outcome: 'nothing', title: '', reason: 'nothing_worth_it' }, day), 'Last looked today: nothing seemed worth a write-up.');
  assert.equal(lastLookLine({ at: 'x', outcome: 'nothing', title: 'Boats', reason: 'not_supported' }, day),
    'Last looked today: considered "Boats", but the pages did not back up enough of it.');
  assert.equal(lastLookLine({ at: 'x', outcome: 'nothing', title: '', reason: 'called_off' }, day),
    'Last looked today: something changed while it was working, so nothing was kept.');
  assert.match(lastLookLine({ at: 'x', outcome: 'failed', title: '', reason: '' }, day), /something went wrong/);
});

test('only their own words are called something they said', () => {
  assert.equal(quoteLabel({ source: 'said' }), 'You said');
  assert.equal(quoteLabel({ source: 'noted' }), 'From your saved plans and goals');
  assert.equal(quoteLabel({}), 'From your saved plans and goals');
});

test('a download numbers each page once, in the order first named', () => {
  const a = { url: 'https://a.example', title: 'A [beta]', domain: 'a.example' };
  const b = { url: 'https://b.example', title: 'B', domain: 'b.example' };
  const text = writeUpMarkdown({ id: '1', title: 'T', quote: 'q', next_step: 'try it', created_at: '', opened_at: null,
    points: [{ text: 'One.', sources: [b] }, { text: 'Two.', sources: [a, b] }] });
  assert.match(text, /^# T\n\nFrom your saved plans and goals: "q"\n\n- One\. \[1\]\n- Two\. \[2\]\[1\]\n/);
  assert.match(text, /1\. \[B\]\(https:\/\/b\.example\)\n2\. \[A beta\]\(https:\/\/a\.example\)/);
  assert.match(text, /Next step, if you want one: try it/);
});

test('why no look was taken is said in words, and an unknown reason says nothing', () => {
  assert.equal(skippedLine(null, day), '');
  assert.equal(skippedLine(undefined, day), '');
  assert.equal(skippedLine({ at: 'x', reason: 'nothing_new' }, day), 'Did not look today: you have not written anything new.');
  assert.match(skippedLine({ at: 'x', reason: 'resting' }, day), /have not been opened/);
  assert.equal(skippedLine({ at: 'x', reason: 'something_else' }, day), '');
});
