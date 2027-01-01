// Run with: node --test src/components/cardOrder.test.mjs   (from local/; Node 22.18+ runs the TypeScript module directly)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { inArrivalOrder, noteCard } from './cardOrder.ts';
import { withChangeCard } from './changeCardLogic.ts';

const keys = cards => cards.map(card => card.key);

test('cards are drawn in the order they were shown, not by their kind', () => {
  let order = noteCard(undefined, 'runner:push');
  order = noteCard(order, 'change:watch');
  order = noteCard(order, 'review:one');
  const byKind = [{ key: 'review:one' }, { key: 'change:watch' }, { key: 'runner:push' }];
  assert.deepEqual(keys(inArrivalOrder(byKind, order)), ['runner:push', 'change:watch', 'review:one']);
});

test('a card shown again keeps its place, and one never noted goes after the rest in the order given', () => {
  let order = noteCard(noteCard(undefined, 'change:a'), 'runner:b');
  assert.equal(noteCard(order, 'change:a'), order);
  const cards = [{ key: 'old:1' }, { key: 'runner:b' }, { key: 'old:2' }, { key: 'change:a' }];
  assert.deepEqual(keys(inArrivalOrder(cards, order)), ['change:a', 'runner:b', 'old:1', 'old:2']);
  assert.deepEqual(keys(inArrivalOrder(cards, undefined)), keys(cards));
});

test('a second change is a second card, and the same one again replaces itself', () => {
  const first = { proposal_id: 'p1', title: 'watch #1' };
  const second = { proposal_id: 'p2', title: 'watch #2' };
  const both = withChangeCard(withChangeCard(undefined, first), second);
  assert.deepEqual(both.map(card => card.proposal_id), ['p1', 'p2']);
  const again = withChangeCard(both, { ...first, title: 'watch #1 again' });
  assert.deepEqual(again.map(card => card.title), ['watch #2', 'watch #1 again']);
});

test('the chat page notes the place of every kind of card it draws in that order', () => {
  const page = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  const drawn = page.slice(page.indexOf('{inArrivalOrder(['), page.indexOf('], msg.cardOrder)'));
  for (const kind of ['review', 'choice', 'memory', 'change', 'edit', 'runner']) {
    assert.ok(drawn.includes(`key: \`${kind}:`), `${kind} cards are drawn`);
    assert.ok(page.includes(`noteCard(updated[lastIndex].cardOrder, \`${kind}:`), `${kind} cards are noted`);
  }
  assert.ok(drawn.includes("key: 'steps'") && page.includes("noteCard(updated[lastIndex].cardOrder, 'steps')"));
});
