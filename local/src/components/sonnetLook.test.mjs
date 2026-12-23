// Home Sonnet's second look on a change card: what is shown for each state of its thread, and that the card carries it (sonnetLookLogic.ts, SonnetSecondLook.tsx, LocalEditCard.tsx, pages/Chat.tsx).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { LOOK_GIVE_UP_MS, LOOK_POLL_MS, lookOf } from './sonnetLookLogic.ts';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

test('its words are shown once it has said them; while the thread is open we wait; otherwise there is none', () => {
  const asked = { from: 'sonic', text: 'the diff' };
  assert.deepEqual(lookOf({ status: 'done', messages: [asked, { from: 'sonnet', text: '  No problem found.  ' }] }), { state: 'done', text: 'No problem found.' });
  assert.deepEqual(lookOf({ status: 'waiting', messages: [asked] }), { state: 'waiting' });
  assert.deepEqual(lookOf({ status: 'working', messages: [asked] }), { state: 'waiting' });
  for (const status of ['expired', 'failed', 'cancelled', 'done']) assert.deepEqual(lookOf({ status, messages: [asked] }), { state: 'none' }, status);
  for (const odd of [null, {}, { messages: 'x' }, { status: 'done', messages: [null, { from: 'sonnet', text: '   ' }] }]) assert.deepEqual(lookOf(odd), { state: 'none' });
  assert.ok(LOOK_GIVE_UP_MS > 90_000 + 75_000 && LOOK_POLL_MS >= 3_000, 'it outlasts the pickup window and the worker, and does not hammer the server');
});

test('the card shows it only for a change that has one, as plain text, and the chat keeps the id the server sent', () => {
  assert.match(read('./LocalEditCard.tsx'), /\{proposal\.lookId && <SonnetSecondLook threadId=\{proposal\.lookId\} \/>\}/);
  assert.match(read('../pages/Chat.tsx'), /lookId: typeof payload\.look_id === 'string' \? payload\.look_id : undefined,/);
  const strip = read('./SonnetSecondLook.tsx');
  assert.ok(!/dangerouslySetInnerHTML|MessageMarkdown|ReactMarkdown/.test(strip), 'untrusted words are never markup');
  assert.match(strip, /getSonnetThread\(threadId\)\.then\(lookOf\)/);
  assert.match(read('../api.ts'), /getSonnetThread = async \(id: string\)[\s\S]{0,200}\/api\/sonnet\/threads\/\$\{encodeURIComponent\(id\)\}[\s\S]{0,120}res\.status === 404\) return null;/, 'a thread the server does not have ends the waiting');
});
