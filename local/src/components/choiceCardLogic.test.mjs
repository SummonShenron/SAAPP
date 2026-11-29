// Run with: node --test src/components/choiceCardLogic.test.mjs   (from local/; Node 22.18+ runs the TypeScript module directly)
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MAX_OTHER_CHARS, afterAnswer, answerText, cleanOther, goesAsMessage, messageFor, parseChoiceCard } from './choiceCardLogic.ts';

const good = {
  choice_id: 'abc123',
  question: 'Which should it be?',
  options: [
    { label: 'Show it at 80%', description: 'at the notice line', recommended: true },
    { label: 'Only when blocked', description: 'as it is now', recommended: false },
  ],
};

test('a card from the server is read as it is, the recommendation kept and the text trimmed', () => {
  const card = parseChoiceCard({ ...good, question: '  Which should it be?  ' });
  assert.equal(card.choice_id, 'abc123');
  assert.equal(card.question, 'Which should it be?');
  assert.deepEqual(card.options[0], { label: 'Show it at 80%', description: 'at the notice line', recommended: true });
  assert.equal(card.options[1].recommended, false);
  assert.equal(parseChoiceCard({ ...good, options: [{ label: 'A' }, { label: 'B' }] }).options[0].description, '');
});

test('what cannot be drawn is refused rather than half drawn', () => {
  assert.equal(parseChoiceCard(null), null);
  assert.equal(parseChoiceCard('x'), null);
  assert.equal(parseChoiceCard({ ...good, choice_id: '' }), null);
  assert.equal(parseChoiceCard({ ...good, question: '   ' }), null);
  assert.equal(parseChoiceCard({ ...good, options: [{ label: 'only one' }] }), null);
  assert.equal(parseChoiceCard({ ...good, options: [1, 2, 3, 4, 5].map(n => ({ label: `o${n}` })) }), null);
  assert.equal(parseChoiceCard({ ...good, options: [{ label: 'A' }, { label: '  ' }] }), null);
  assert.equal(parseChoiceCard({ ...good, options: [{ label: 'A' }, 'B'] }), null);
});

test('the sent words are tidied and cut to what the server accepts, and nothing is sent for blanks', () => {
  assert.equal(cleanOther('  show   it\n at 80%  '), 'show it at 80%');
  assert.equal(cleanOther('   \n  '), '');
  assert.equal(cleanOther('x'.repeat(MAX_OTHER_CHARS + 50)).length, MAX_OTHER_CHARS);
});

test('an answered card says what was chosen or written', () => {
  const card = parseChoiceCard(good);
  assert.equal(answerText(card, { index: 0 }), 'You chose: Show it at 80%');
  assert.equal(answerText(card, { index: 1 }), 'You chose: Only when blocked');
  assert.equal(answerText(card, { other: 'neither, remove it' }), 'You answered: neither, remove it');
  assert.equal(answerText(card, { index: 9 }), 'You answered.');
});

// ---- the support card (backend/utils/support_choice.py): a short wait for the tap, and a message once nobody is waiting ----

test('the support card answers the waiting turn, and only a card that says so falls back to a message', () => {
  const waiting = parseChoiceCard({ ...support, mode: 'answer', fallback: 'message' });
  assert.equal(waiting.mode, 'answer');
  assert.equal(waiting.fallback, 'message');
  assert.equal(goesAsMessage(waiting, { index: 1 }), false);
  assert.equal(goesAsMessage(waiting, { other: 'something of my own' }), true);       // words are sent as an ordinary message, never to the waiting turn
  assert.equal(afterAnswer(waiting, 'recorded'), 'answered');
  assert.equal(afterAnswer(waiting, 'no_waiter'), 'send');
  assert.equal(afterAnswer(waiting, 'invalid'), 'expired');

  const tool = parseChoiceCard(good);
  assert.equal(tool.fallback, undefined);
  assert.equal(parseChoiceCard({ ...good, fallback: 'anything' }).fallback, undefined);
  assert.equal(goesAsMessage(tool, { index: 0 }), false);
  assert.equal(goesAsMessage(tool, { other: 'words' }), false);
  assert.equal(afterAnswer(tool, 'no_waiter'), 'expired');
  assert.equal(afterAnswer(tool, 'recorded'), 'answered');

  assert.equal(goesAsMessage(parseChoiceCard(support), { index: 0 }), true);           // a message-mode card from an older server still sends
});

const support = {
  choice_id: 'sup1',
  question: 'What would help most right now?',
  mode: 'message',
  kind: 'support',
  options: [
    { key: 'listen', label: 'Just listen', description: 'Stay with it with me.', recommended: false },
    { key: 'advice', label: 'Give me advice', description: 'Tell me what you think.', recommended: false },
    { key: 'fix', label: 'Help me fix it', description: 'Get practical.', recommended: false },
  ],
};

test('a support card is read in message mode with each option key, and a tool card stays in answer mode', () => {
  const card = parseChoiceCard(support);
  assert.equal(card.mode, 'message');
  assert.deepEqual(card.options.map(o => o.key), ['listen', 'advice', 'fix']);
  assert.equal(parseChoiceCard(good).mode, 'answer');
  assert.equal(parseChoiceCard({ ...support, mode: 'something' }).mode, 'answer');
});

test('an option key that is not a plain word is ignored, not sent', () => {
  const card = parseChoiceCard({ ...support, options: [{ ...support.options[0], key: 'listen; drop' }, support.options[1]] });
  assert.equal(card.options[0].key, undefined);
  assert.equal(card.options[1].key, 'advice');
});

test('a tap sends the label with its key, and the person\'s own words go without one', () => {
  const card = parseChoiceCard(support);
  assert.deepEqual(messageFor(card, { index: 2 }), { text: 'Help me fix it', key: 'fix' });
  assert.deepEqual(messageFor(card, { other: 'honestly just distract me' }), { text: 'honestly just distract me' });
  assert.deepEqual(messageFor(card, { index: 9 }), { text: '' });
});
