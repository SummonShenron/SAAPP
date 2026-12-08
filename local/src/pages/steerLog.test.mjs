// Steering messages and the files sent with them (pages/steerLog.ts, and how Chat.tsx uses it).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterReply, endOfTurn, markApplied, markSendNow, oneAtATime, putBack, withoutSent } from './steerLog.ts';

const chat = readFileSync(new URL('./Chat.tsx', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
const steer = (id, more = {}) => ({ id, text: id, files: [], applied: false, answered: true, ...more });
const ids = list => list.map(entry => entry.id);
const photo = { filename: 'a.png', content: 'x' };

test('what is sent leaves the box by identity, so another file of the same name stays', () => {
  const twin = { ...photo };
  assert.deepEqual(withoutSent([photo, twin], [photo]), [twin]);
  assert.equal(withoutSent([photo, twin], [photo])[0], twin);
});

test('files of a message that did not get through come back first, once, and nothing changes when there were none', () => {
  const later = { filename: 'b.png', content: 'y' };
  assert.deepEqual(putBack([later], [photo]), [photo, later]);
  assert.deepEqual(putBack([photo, later], [photo]), [photo, later]);
  const box = [later];
  assert.equal(putBack(box, []), box);
});

test('applied notices mark that many waiting messages, oldest first', () => {
  const log = [steer('a', { applied: true }), steer('b'), steer('c'), steer('d')];
  assert.deepEqual(markApplied(log, 2), ['b', 'c']);
  assert.deepEqual(log.map(e => e.applied), [true, true, true, false]);
  assert.deepEqual(markApplied(log, 0), []);
});

test('at the end of a turn what was never taken in is sent after, with its files', () => {
  const log = [steer('a', { applied: true }), steer('b', { files: [photo] })];
  const end = endOfTurn(log, false);
  assert.deepEqual([ids(end.resend), ids(end.waiting), ids(end.dropped)], [['b'], [], []]);
  assert.deepEqual(end.resend[0].files, [photo]);
});

test('a message still uploading when the turn ends waits for its own answer instead of being sent twice', () => {
  const end = endOfTurn([steer('a', { answered: false })], false);
  assert.deepEqual([ids(end.resend), ids(end.waiting)], [[], ['a']]);
  const late = afterReply(end.waiting, 'a', 'queued', false);       // queued by a turn that has since ended: nothing will read it
  assert.deepEqual([late.outcome, ids(late.log)], ['send_after', []]);
});

test('a stop drops everything not taken in, and a late answer to a dropped message does nothing', () => {
  const end = endOfTurn([steer('a', { applied: true }), steer('b'), steer('c', { answered: false })], true);
  assert.deepEqual([ids(end.dropped), ids(end.resend), ids(end.waiting)], [['b', 'c'], [], []]);
  assert.equal(afterReply(end.waiting, 'c', 'queued', false).outcome, 'gone');
});

test('queued in a running turn stays on the list; anything else is sent after', () => {
  const queued = afterReply([steer('a', { answered: false })], 'a', 'queued', true);
  assert.deepEqual([queued.outcome, ids(queued.log), queued.log[0].answered], ['queued', ['a'], true]);
  for (const status of ['too_late', 'files_later', 'too_many_files', 'no_active_run', 'error']) {
    const refused = afterReply([steer('a', { answered: false })], 'a', status, true);
    assert.deepEqual([refused.outcome, ids(refused.log)], ['send_after', []], status);
  }
});

test('a message the turn already took in is never sent again, whatever its request said', () => {
  assert.equal(afterReply([steer('a', { applied: true, answered: false })], 'a', 'error', true).outcome, 'queued');
});

test('steering requests go one after another, and a failed one does not stop the next', async () => {
  const run = oneAtATime();
  const seen = [];
  let release;
  const first = run(() => new Promise((_, reject) => { seen.push('first'); release = () => reject(new Error('lost')); }));
  const second = run(async () => { seen.push('second'); return 2; });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(seen, ['first']);
  release();
  await assert.rejects(first, /lost/);
  assert.equal(await second, 2);
  assert.deepEqual(seen, ['first', 'second']);
});

test('the page sends the box with a steer, in order, and sends the files again if it has to', () => {
  assert.match(chat, /if \(loading\) \{\n\s+handleSteer\(input, attachments\);/);
  assert.match(chat, /steerInOrderRef\.current\(\(\) => api\.steerChat\(sessionId, trimmed, files\)\)/);
  assert.match(chat, /if \(files\.length\) setAttachments\(prev => withoutSent\(prev, files\)\);/);
  assert.match(chat, /pendingResendRef\.current\.push\(\{ id, text: trimmed, files \}\);/);
  assert.match(chat, /handleSendMessageRef\.current\(next\.text, next\.files \?\? \[\], \[\], next\.supportChoice\);/);
  assert.match(api, /body: JSON\.stringify\(\{ session_id: sessionId, message, \.\.\.\(attachments\.length \? \{ attachments \} : \{\}\) \}\),/);
});

test('an ordinary message takes its files out of the box as it goes and brings them back only if it did not get through', () => {
  const send = chat.slice(chat.indexOf('  const handleSendMessage = async ('), chat.indexOf('  const stopGeneration = () => {'));
  assert.match(send, /if \(currentAttachments\.length\) setAttachments\(prev => withoutSent\(prev, currentAttachments\)\);/);
  assert.match(send, /\n      received = true;\n    \} catch \(err\) \{/);
  assert.match(send, /if \(\(!received \|\| failed\) && stillHere\) setAttachments\(prev => putBack\(prev, currentAttachments\)\);/);
  assert.match(send, /if \(unsent\.length && stillHere\) setAttachments/);
  assert.doesNotMatch(send, /setAttachments\(\[\]\)/);       // the old clearing took files added while Sonic worked
});

// ---- "Send now" (2026-12-08): stop the running turn and send what is waiting at once ------------------------------------------------------------------

test('Send now marks every message the turn has not taken in, counts them, and marks nothing twice', () => {
  const log = [steer('a', { applied: true }), steer('b'), steer('c')];
  assert.equal(markSendNow(log), 2);
  assert.deepEqual(log.map(e => !!e.sendNow), [false, true, true]);
  assert.equal(markSendNow(log), 0);
  assert.equal(markSendNow([steer('a', { applied: true })]), 0);       // the turn took it in: nothing to send, so the page stops nothing
});

test('after a Stop the messages Send now marked are sent as ordinary ones, in order, and the rest are still dropped', () => {
  const log = [steer('a', { applied: true }), steer('b', { sendNow: true, files: [photo] }), steer('c'), steer('d', { sendNow: true })];
  const end = endOfTurn(log, true);
  assert.deepEqual([ids(end.resend), ids(end.dropped), ids(end.waiting)], [['b', 'd'], ['c'], []]);
  assert.deepEqual(end.resend[0].files, [photo]);
});

test('a Send now message still uploading at the Stop waits for its own answer, then is sent once', () => {
  const end = endOfTurn([steer('a', { sendNow: true, answered: false })], true);
  assert.deepEqual([ids(end.resend), ids(end.waiting), ids(end.dropped)], [[], ['a'], []]);
  const late = afterReply(end.waiting, 'a', 'queued', false);
  assert.deepEqual([late.outcome, ids(late.log)], ['send_after', []]);
});

test('the page offers Send now only on a waiting message, stops the turn only when something was marked, and keeps what was marked when it clears a Stop', () => {
  const button = chat.indexOf(`msg.steer === 'queued' && (`);
  assert.ok(button > 0 && chat.slice(button, button + 260).includes('className="message-send-now-btn" onClick={() => sendNowRef.current()}'));
  const handler = chat.indexOf('const sendQueuedNow = () => {');
  assert.ok(handler > 0 && chat.slice(handler, handler + 200).replace(/\s+/g, ' ').includes('if (markSendNow(steerLogRef.current) === 0) return; stopGeneration();'));
  assert.ok(chat.includes('sendNowRef.current = sendQueuedNow;'));
  const stopped = chat.indexOf('if (stoppedByUser) {\n        // A Stop drops what was waiting');
  const pushed = chat.indexOf('pendingResendRef.current.push(...resend.map(');
  assert.ok(stopped > 0 && pushed > stopped, 'the Stop clears the old resend list before the marked messages are added to it');
});
