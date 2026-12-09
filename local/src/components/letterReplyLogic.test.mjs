// Run with: node --test src/components/letterReplyLogic.test.mjs   (from local/)
// The Held up / Didn't / Not sure buttons under an opener that delivered a letter (components/LetterReply.tsx): when they show, what they say, and that the page wires them in.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { LETTER_OUTCOMES, answeredLine, canAnswerLetter } from './letterReplyLogic.ts';

test('the buttons are Held up, Didn\'t and Not sure, in that order, sending the words the server accepts', () => {
  assert.deepEqual(LETTER_OUTCOMES.map(b => [b.outcome, b.label]), [['held', 'Held up'], ['missed', "Didn't"], ['unsure', 'Not sure']]);
  const server = readFileSync(new URL('../../../backend/utils/letters.py', import.meta.url), 'utf8');
  assert.match(server, /OUTCOMES = \(HELD, MISSED, UNSURE\)/);
  assert.match(server, /HELD, MISSED, UNSURE = "held", "missed", "unsure"/);
});

test('only a delivered guess nobody has answered shows the buttons', () => {
  assert.equal(canAnswerLetter({ id: 'a', kind: 'prediction', status: 'delivered', outcome: null }), true);
  assert.equal(canAnswerLetter({ id: 'a', kind: 'question', status: 'delivered', outcome: null }), false);   // a question has nothing to hold up
  assert.equal(canAnswerLetter({ id: 'a', kind: 'prediction', status: 'sealed', outcome: null }), false);
  assert.equal(canAnswerLetter({ id: 'a', kind: 'prediction', status: 'delivered', outcome: 'held' }), false);  // answered once
  assert.equal(canAnswerLetter(null), false);
});

test('an answered guess says what was answered, and nothing before', () => {
  assert.equal(answeredLine('held'), 'You said it held up.');
  assert.equal(answeredLine('missed'), "You said it didn't.");
  assert.equal(answeredLine('unsure'), 'You said you are not sure.');
  assert.equal(answeredLine(null), '');
});

test('the chat page shows the buttons only for a guest-free opener that carries a prediction letter id, and the component calls the real endpoints', () => {
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(chat, /letterId: typeof m\.letter_id === 'string' && m\.letter_id && m\.letter_kind === 'prediction' \? m\.letter_id : undefined,/);
  assert.match(chat, /\{msg\.letterId && <LetterReply letterId=\{msg\.letterId\} \/>\}/);
  const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
  assert.match(api, /\/api\/letters\/\$\{encodeURIComponent\(id\)\}\/outcome/);
  assert.match(api, /\/api\/letters\/\$\{encodeURIComponent\(id\)\}\/status/);
});
