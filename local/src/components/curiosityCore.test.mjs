import test from 'node:test';
import assert from 'node:assert/strict';
import { answerWords, canReword, followsSetting, settingNote, stateWords, toMarkdown, whereWords } from './curiosityCore.ts';

const line = (over = {}) => ({ number: 1, text: 'What keeps a note?', origin: 'channel', at: '2026-12-28T10:00:00+00:00', status: 'open', answer: '', answered_in: '', answered_at: '', shared: true, chosen: false, ...over });
const answered = line({ number: 2, status: 'answered', answer: 'Muse says a file.', answered_in: 'muse_checkins', answered_at: '2026-12-29T10:00:00+00:00' });

test('where a line came from and where it stands are said in words', () => {
  assert.equal(whereWords('sonnet_checkins'), 'a check-in with Home Sonnet');
  assert.equal(whereWords('something new'), 'a conversation');
  assert.equal(stateWords(line()), 'Open');
  assert.equal(stateWords(answered), 'Answered 2026-12-29 in a check-in with Muse');
  assert.equal(stateWords(line({ status: 'dropped' })), 'Sonic let it go');
  assert.match(stateWords(line({ status: 'stale' })), /no longer sees it/);
});

test('an answer whose conversation was deleted says so, and only an answered line has one', () => {
  assert.equal(answerWords(answered), 'Muse says a file.');
  assert.match(answerWords({ ...answered, answer: '' }), /deleted/);
  assert.equal(answerWords(line({ answer: 'left over' })), '');
});

test('an answered question is not offered for rewording', () => {
  assert.equal(canReword(answered), false);
  assert.deepEqual(['open', 'stale', 'dropped'].map(status => canReword(line({ status }))), [true, true, true]);
});

test('the one setting counts only chat lines without their own switch', () => {
  const lines = [line(), line({ number: 2, origin: 'chat' }), line({ number: 3, origin: 'chat', chosen: true })];
  assert.equal(followsSetting(lines), 1);
  assert.match(settingNote({ available: true, share_chat: false, lines }), /^1 question from your chats follows this/);
  assert.match(settingNote({ available: true, share_chat: false, lines: [...lines, line({ number: 4, origin: 'chat' })] }), /^2 questions from your chats follow this/);
  assert.match(settingNote({ available: true, share_chat: true, lines: [line()] }), /^No question from your chats yet/);
});

test('the download is one row a question, ticked once it is closed, with its answer under it', () => {
  const text = toMarkdown({ available: true, share_chat: false, lines: [answered, line()] });
  assert.match(text, /^# Curiosity\n\n- \[x\] 2\. What keeps a note\? \(noted 2026-12-28 in the shared channel; answered 2026-12-29 in a check-in with Muse\)\n {6}Muse says a file\.\n- \[ \] 1\. /);
});
