// Run with: node --test src/components/abPickLogic.test.mjs   (from local/; Node 22.18+ runs the TypeScript module directly)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { NEITHER, SKIP, afterAnswer, answerLine, closedAbPick, parseAbPick } from './abPickLogic.ts';

// What the server sends (backend/utils/ab_picks.py event_payload and closed_payload).
const event = { event: 'ab_pick', choice_id: 'c'.repeat(32), question: 'Which reads better?', replies: ['Leg day is a good call.', 'Nice, legs it is.'] };
const closed = { event: 'ab_pick', choice_id: 'c'.repeat(32), closed: true };

test('a card is drawn from the two replies in the order the server sent them', () => {
  assert.deepEqual(parseAbPick(event), { choice_id: 'c'.repeat(32), question: 'Which reads better?', replies: ['Leg day is a good call.', 'Nice, legs it is.'] });
  assert.equal(parseAbPick({ ...event, question: '  ' }).question, 'Which reads better?');
});

test('anything that could not be drawn is refused, and so is the event that takes a card away', () => {
  for (const broken of [null, undefined, 'x', {}, { ...event, choice_id: '' }, { ...event, choice_id: 7 }, { ...event, replies: ['only one'] }, { ...event, replies: ['a', 'b', 'c'] },
    { ...event, replies: ['a', ''] }, { ...event, replies: ['  ', 'b'] }, { ...event, replies: ['a', 3] }, { ...event, replies: 'ab' }, closed]) {
    assert.equal(parseAbPick(broken), null, JSON.stringify(broken));
  }
});

test('the closing event names the card to take away, and only that event does', () => {
  assert.equal(closedAbPick(closed), 'c'.repeat(32));
  for (const other of [event, null, {}, { closed: true }, { closed: true, choice_id: '' }, { closed: 'yes', choice_id: 'x' }]) assert.equal(closedAbPick(other), null, JSON.stringify(other));
});

test('the buttons are the positions the server reads: the two replies, then Neither, then Skip', () => {
  assert.equal(NEITHER, 2);
  assert.equal(SKIP, 3);
  const server = readFileSync(new URL('../../../backend/utils/ab_picks.py', import.meta.url), 'utf8');
  assert.match(server, /_POSITION = \{0: FIRST, 1: SECOND, 2: NEITHER, 3: SKIPPED\}/);
});

test('a tap is answered when the server took it, and expired when nobody is waiting', () => {
  assert.equal(afterAnswer('recorded'), 'answered');
  assert.equal(afterAnswer('no_waiter'), 'expired');
  assert.equal(afterAnswer('invalid'), 'expired');
});

test('the line under an answered card says what was kept', () => {
  assert.equal(answerLine(0), 'Kept reply A.');
  assert.equal(answerLine(1), 'Kept reply B.');
  assert.match(answerLine(NEITHER), /Neither/);
  assert.match(answerLine(SKIP), /Skipped/);
});

test('the page sends the flag, shows the card under the reply, and takes it away again on the closing event', () => {
  const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(api, /ab_picks: true,/);
  assert.match(chat, /\{msg\.abPick && <AbPickCard key=\{msg\.abPick\.choice_id\} card=\{msg\.abPick\} \/>\}/);
  assert.match(chat, /payload\.event === 'ab_pick'/);
  assert.match(chat, /if \(card\) turnAsked\(card\.choice_id\);/);
  assert.match(chat, /updated\[lastIndex\]\.abPick\?\.choice_id === closedId\) updated\[lastIndex\] = \{ \.\.\.updated\[lastIndex\], abPick: undefined \}/);
  const card = readFileSync(new URL('./AbPickCard.tsx', import.meta.url), 'utf8');
  assert.match(card, /api\.answerChoice\(card\.choice_id, \{ index \}\)/);
});
