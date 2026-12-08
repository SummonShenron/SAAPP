// Run with: node --experimental-test-module-mocks --test src/components/editMessageLogic.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MAX_EDIT_BACK, canSaveEdit, editableBack, keepBefore } from './editMessageLogic.ts';

const user = (id, extra = {}) => ({ id, sender: 'user', ...extra });
const ai = (id, extra = {}) => ({ id, sender: 'ai', ...extra });

test('their last messages are offered, counted back from their newest', () => {
  const list = [user('u1'), ai('a1'), user('u2'), ai('a2'), user('u3'), ai('a3')];
  assert.deepEqual([...editableBack(list)], [['u3', 0], ['u2', 1], ['u1', 2]]);
});

test('only the last few are offered', () => {
  const list = [];
  for (let i = 0; i < 10; i++) list.push(user(`u${i}`), ai(`a${i}`));
  const offered = editableBack(list);
  assert.equal(offered.size, MAX_EDIT_BACK + 1);
  assert.equal(offered.get('u9'), 0);
  assert.equal(offered.has(`u${9 - MAX_EDIT_BACK - 1}`), false);
});

test('a message with a photo or a file is not offered, but still counts for the ones before it', () => {
  const list = [user('u1'), ai('a1'), user('u2', { images: [{ filename: 'a.png' }] }), ai('a2'), user('u3', { hadFiles: true }), ai('a3'), user('u4')];
  assert.deepEqual([...editableBack(list)], [['u4', 0], ['u1', 3]]);
});

test('a failed turn, or a steering message that was not taken in, ends what is offered before it', () => {
  const failed = [user('u1'), ai('a1'), user('u2'), ai('a2', { failure: { details: 'x' } }), user('u3'), ai('a3')];
  assert.deepEqual([...editableBack(failed)], [['u3', 0]]);
  const steered = [user('u1'), ai('a1'), user('u2', { steer: 'queued' }), ai('a2'), user('u3')];
  assert.deepEqual([...editableBack(steered)], [['u3', 0]]);
  const taken = [user('u1'), ai('a1'), user('u2', { steer: 'applied' }), ai('a2'), user('u3')];
  assert.deepEqual([...editableBack(taken)], [['u3', 0], ['u1', 2]]);        // the steering message was saved, so it counts, but it is not itself editable
});

test('keepBefore drops the message and all after it, and leaves the list alone when the id is unknown', () => {
  const list = [user('u1'), ai('a1'), user('u2'), ai('a2')];
  assert.deepEqual(keepBefore(list, 'u2').map(m => m.id), ['u1', 'a1']);
  assert.equal(keepBefore(list, 'nope'), list);
});

test('an edit can be sent only when it says something different', () => {
  assert.equal(canSaveEdit('hello there', 'hello   there '), false);
  assert.equal(canSaveEdit('hello there', '   '), false);
  assert.equal(canSaveEdit('hello there', 'hello again'), true);
});

test('Chat.tsx cuts first, then trims its own list, then sends, and keeps the ref outside the effect that fills it', async () => {
  const { readFileSync } = await import('node:fs');
  const source = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
  const cut = source.indexOf('await api.rewindConversation(sessionId, target.text, fromEnd);');
  const trim = source.indexOf('setMessages(prev => keepBefore(prev, messageId));');
  const send = source.indexOf('void handleSendMessageRef.current(text, [], []);', trim);
  assert.ok(cut > 0 && cut < trim && trim < send, 'rewind, then trim the list, then send');
  assert.ok(source.indexOf('const editSentMessageRef = useRef') < source.indexOf('editSentMessageRef.current = async'), 'declared before it is filled');
  assert.match(source, /if \(loading\) return 'Sonic is still working\./);
  assert.match(source, /loading \|\| isEmbedded \|\| isGuestPrincipal\(getEffectivePrincipal\(\)\) \? new Map<string, number>\(\) : editableBack\(messages\)/);
});
