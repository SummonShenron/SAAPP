// Branching a reply into a new conversation (components/branchLogic.ts and how Chat.tsx uses it).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { MAX_BRANCH_BACK, branchableBack } from './branchLogic.ts';

const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const user = id => ({ id, sender: 'user', text: id });
const ai = (id, more = {}) => ({ id, sender: 'ai', text: `reply ${id}`, ...more });
const never = () => false;

test('Sonic replies are counted back from its last, and the person\'s own messages are not', () => {
  const offered = branchableBack([user('u1'), ai('a1'), user('u2'), ai('a2'), user('u3'), ai('a3')], never);
  assert.deepEqual([...offered], [['a3', 0], ['a2', 1], ['a1', 2]]);
});

test('a failure notice and a line this page drew itself are not saved replies, so they are neither offered nor counted', () => {
  const messages = [ai('a1'), user('u2'), ai('a2'), user('u3'), ai('f', { failure: { details: '', retryable: true, retryText: '', userMessageId: 'u3' } }), ai('still', { text: 'WAIT' })];
  const offered = branchableBack(messages, m => m.text === 'WAIT');
  assert.deepEqual([...offered], [['a2', 0], ['a1', 1]]);
});

test('a reply with no words, or one still being written, is not offered but a finished neighbour still is', () => {
  const offered = branchableBack([ai('a1'), ai('empty', { text: '  ' }), ai('live', { streaming: true })], never);
  assert.deepEqual([...offered].map(([id]) => id), ['a1']);
  assert.equal(offered.get('a1'), 2);       // the empty and the live one are replies the server saved (or is saving), so they are counted
});

test('nothing further back than the server can be asked for is offered', () => {
  const messages = Array.from({ length: MAX_BRANCH_BACK + 5 }, (_, i) => ai(`a${i}`));
  const offered = branchableBack(messages, never);
  assert.equal(Math.max(...offered.values()), MAX_BRANCH_BACK);
  assert.equal(offered.size, MAX_BRANCH_BACK + 1);
});

test('the page offers Branch only while Sonic is idle and for an account, copies through the server, then opens the new conversation and refreshes the list', () => {
  assert.ok(chat.includes('const branchBack = loading || isEmbedded || isGuestPrincipal(getEffectivePrincipal()) ? new Map<string, number>() : branchableBack('));
  assert.ok(chat.includes('{branchBack.has(msg.id) && ('));
  const start = chat.indexOf('branchFromRef.current = async (messageId) => {');
  const body = chat.slice(start, start + 1200);
  const order = ['api.branchConversation(sessionId, target.text, fromEnd)', 'await switchConversation(branch.session_id)', 'setConversationsRefreshKey('].map(part => body.indexOf(part));
  assert.ok(order.every(n => n > 0) && order[0] < order[1] && order[1] < order[2], 'branch on the server first, then open it, then refresh the list');
  assert.ok(body.includes("if (loading) return 'Sonic is still working. Wait for it to finish, or press Stop, then branch.';"));
  assert.ok(chat.includes('const PAGE_ONLY_NOTICES = [DROPPED_NOTICE, BUSY_NOTICE, STILL_WORKING_NOTICE];'));
});

test('the api call posts the reply\'s place and beginning to the fork endpoint and shows the server\'s own words when it refuses', () => {
  const start = api.indexOf('export async function branchConversation(');
  const body = api.slice(start, start + 900);
  assert.ok(body.includes('`${BASE_URL}/api/chat/fork`') && body.includes('JSON.stringify({ session_id: sessionId, text, from_end: fromEnd })') && body.includes('body?.detail'));
  assert.ok(api.includes('  branchConversation,\n'));
});
