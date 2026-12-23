// Run with: npm test (from local/). The strip for threads waiting on the person (components/SonnetInbox.tsx): its plain logic, where the page puts it, and that it matches the server.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { NOTE_CHARS, PREVIEW_CHARS, canSend, inboxOf, nameOf, previewOf, questionOf, roundKey, titleOf } from './sonnetInboxLogic.ts';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...parts) => fs.readFileSync(path.join(here, ...parts), 'utf8').replace(/\r\n/g, '\n');
const server = read('..', '..', '..', 'backend', 'utils', 'sonnet_link.py');

// the shape backend/utils/sonnet_link.py _view() sends
const message = (n, from, text) => ({ n, from, kind: from === 'jack' ? 'note' : 'question', text, at: '2026-12-21T12:00:00+00:00', untrusted: from === 'sonnet' });
const sent = (id, messages, over = {}) => ({ thread_id: id, purpose: 'talk', opened_by: 'sonnet', status: 'waiting', waiting_on: 'jack', asker: 'sonnet', rounds: 1, messages, error: '', ...over });

test('a reply from the server becomes threads, and anything else becomes none', () => {
  const rows = inboxOf({ threads: [sent('a', [message(1, 'sonnet', 'Is the tunnel allowed?')])] });
  assert.deepEqual(rows, [{ id: 'a', openedBy: 'sonnet', replied: false, messages: [{ n: 1, from: 'sonnet', text: 'Is the tunnel allowed?' }] }]);
  for (const junk of [null, undefined, {}, { threads: 'x' }, { threads: [null, {}, { thread_id: 'b' }, sent('', [message(1, 'sonnet', 'x')]), sent('c', []), sent('d', [{ n: 1, from: 'someone', text: 'x' }])] }]) assert.deepEqual(inboxOf(junk), []);
});

test('the question shown is the last thing home Sonnet said, even after a note of mine', () => {
  const [thread] = inboxOf({ threads: [sent('a', [message(1, 'sonic', 'How?'), message(2, 'sonnet', 'Ask him first?'), message(3, 'jack', 'hmm')])] });
  assert.equal(questionOf(thread).text, 'Ask him first?');
  const [other] = inboxOf({ threads: [sent('b', [message(1, 'sonic', 'only this')])] });
  assert.equal(questionOf(other).text, 'only this');
  assert.deepEqual([nameOf('sonnet'), nameOf('sonic'), nameOf('jack')], ['Home Sonnet', 'Sonic', 'You']);
});

test('a reply to my own answer is shown to be read, not answered', () => {
  const [reply] = inboxOf({ threads: [sent('a', [message(1, 'sonnet', 'q'), message(2, 'jack', 'yes'), message(3, 'sonnet', 'Done then.')], { status: 'done', waiting_on: null })] });
  assert.equal(reply.replied, true);
  assert.equal(questionOf(reply).text, 'Done then.');
  const strip = read('SonnetInbox.tsx');
  assert.ok(strip.includes("<strong>{titleOf(thread)}</strong>") && strip.includes("thread.replied ? 'Done' : 'Stop'"));
  assert.ok(/\{!thread\.replied && \(<>\s*<textarea/.test(strip), 'no box to answer a reply');
});

test('the closed row shows one line, cut when long', () => {
  const [thread] = inboxOf({ threads: [sent('a', [message(1, 'sonnet', `one\n\n  two ${'x'.repeat(300)}`)])] });
  const line = previewOf(thread);
  assert.ok(line.startsWith('one two x') && line.endsWith('...') && line.length === PREVIEW_CHARS + 3);
});

test('the cut never leaves half a character', () => {
  const [thread] = inboxOf({ threads: [sent('a', [message(1, 'sonnet', `${'x'.repeat(PREVIEW_CHARS - 1)}\u{1F600}${'y'.repeat(20)}`)])] });
  assert.equal(previewOf(thread), `${'x'.repeat(PREVIEW_CHARS - 1)}\u{1F600}...`);
});

test('an answered round is named by the thread and its last message, so a later question shows again', () => {
  const first = inboxOf({ threads: [sent('a', [message(1, 'sonnet', 'q')])] })[0];
  const later = inboxOf({ threads: [sent('a', [message(1, 'sonnet', 'q'), message(2, 'jack', 'a'), message(3, 'sonnet', 'q2')])] })[0];
  assert.equal(roundKey(first), 'a:1');
  assert.notEqual(roundKey(first), roundKey(later));
  const strip = read('SonnetInbox.tsx');
  assert.ok(strip.includes('!done.includes(roundKey(thread))') && strip.includes('setDone(current => [...current, roundKey(thread)]);'));
});

test('send needs words, no more of them than the server keeps, and nothing already going', () => {
  assert.equal(Number(/^NOTE_CHARS = (\d+)/m.exec(server)[1]), NOTE_CHARS, 'the same limit as the server');
  assert.equal(canSend('yes', false), true);
  for (const [draft, sending] of [['', false], ['  \n ', false], ['yes', true], ['x'.repeat(NOTE_CHARS + 1), false]]) assert.equal(canSend(draft, sending), false);
  assert.equal(canSend('x'.repeat(NOTE_CHARS), false), true);
});

test('the three calls go to routes the server has', () => {
  const api = read('..', 'api.ts');
  const app = read('..', '..', '..', 'app.py');
  for (const [call, route] of [["'/api/sonnet/inbox'", '@app.get("/api/sonnet/inbox")'], ['/api/sonnet/threads/${encodeURIComponent(id)}/note', '@app.post("/api/sonnet/threads/{thread_id}/note")'],
    ['/api/sonnet/threads/${encodeURIComponent(id)}/cancel', '@app.post("/api/sonnet/threads/{thread_id}/cancel")']]) assert.ok(api.includes(call) && app.includes(route), route);
  assert.ok(api.includes('body: JSON.stringify({ text })') && app.includes('body.get("text")'));
});

test('only admins who are signed in ask, the words stay plain text, and a hidden tab asks nothing', () => {
  assert.ok(read('Layout.tsx').includes('<SonnetInbox enabled={isAdmin && authReady && !guest} />'));
  const strip = read('SonnetInbox.tsx');
  assert.ok(strip.includes('if (!enabled) return undefined;') && strip.includes('if (!document.hidden) load();'));
  assert.ok(!strip.includes('dangerouslySetInnerHTML') && !strip.includes('Markdown'), 'home Sonnet is untrusted: no markup, no links');
  assert.ok(strip.includes('{message.text}'));
});

test('a cloud task report comes through the same strip, named for what it is', () => {
  const report = sent('r', [{ n: 1, from: 'cloud', kind: 'note', text: 'Step 1 is done.', at: '2026-12-22T12:00:00+00:00', untrusted: true }], { purpose: 'report', opened_by: 'cloud', status: 'done', waiting_on: null, asker: null, rounds: 0 });
  const [thread] = inboxOf({ threads: [report] });
  assert.deepEqual([thread.openedBy, thread.replied, nameOf(thread.messages[0].from), titleOf(thread)], ['cloud', true, 'Cloud task', 'Cloud task report']);
  const [asked] = inboxOf({ threads: [sent('a', [message(1, 'sonnet', 'May I?')])] });
  const [answered] = inboxOf({ threads: [sent('b', [message(1, 'sonnet', 'Done.')], { status: 'done' })] });
  assert.deepEqual([titleOf(asked), titleOf(answered)], ['Home Sonnet is waiting for you', 'Home Sonnet replied']);
});
