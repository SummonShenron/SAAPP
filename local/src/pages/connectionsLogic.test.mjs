import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { OPEN_STATUSES, outcomeLine, reasonLine, speaker, deletePath, latestOnly, canRunNow, stillMoving } from './connectionsLogic.ts';

const item = (status, end_reason = '', extra = {}) => ({ id: 'i', day: '2030-01-02', status, end_reason, decision: '', pass_reason: '', messages: [], ...extra });

test('every status and reason the server writes reads as what happened', () => {
  const python = readFileSync(new URL('../../../backend/utils/checkins.py', import.meta.url), 'utf8');
  const statuses = python.match(/^PROPOSED, .* = (.*)$/m)[1].match(/[a-z_]+/g);
  assert.equal(statuses.length, 8);
  for (const status of statuses) assert.equal(outcomeLine(item(status)) === 'It did not work: something failed.', status === 'failed', status);
  assert.deepEqual(OPEN_STATUSES, ['proposed', 'queued', 'awaiting_reply']);
  assert.match(outcomeLine(item('skipped', 'declined')), /chose not to/);
  assert.match(outcomeLine(item('skipped', 'budget')), /low-power/);
  assert.match(outcomeLine(item('skipped', 'provider_unavailable')), /was not asked/);
  assert.match(outcomeLine(item('expired', 'provider_unavailable')), /never picked/);
  assert.match(outcomeLine(item('expired', 'timeout')), /in time/);
});

test('a finished exchange says how long it ran and why it stopped', () => {
  const two = [{ n: 1 }, { n: 2 }];
  assert.equal(outcomeLine(item('completed', 'naturally_concluded', { messages: two })), '2 messages.');
  assert.equal(outcomeLine(item('completed', 'naturally_concluded', { messages: [{ n: 1 }] })), '1 message.');
  assert.match(outcomeLine(item('completed', 'cap', { messages: two })), /most allowed/);
  assert.match(outcomeLine(item('completed', 'budget', { messages: two })), /cut short/);
});

test('speakers and reasons', () => {
  assert.equal(speaker('sonic'), 'Sonic');
  assert.equal(speaker('sonnet'), 'Home Sonnet');
  assert.equal(reasonLine(item('skipped')), '');
  assert.equal(reasonLine(item('skipped', 'declined', { pass_reason: 'quiet day' })), "Sonic's reason: quiet day");
});

test('the page shows exchanges as plain text and never the condition', () => {
  const page = readFileSync(new URL('./Connections.tsx', import.meta.url), 'utf8');
  assert.ok(!/dangerouslySetInnerHTML|ReactMarkdown|\.condition\b|\.phase\b/.test(page));
});

test('a delete with no date is refused, never turned into delete everything', () => {
  assert.equal(deletePath(), '/api/checkins');
  assert.equal(deletePath('2026-01-02'), '/api/checkins/2026-01-02');
  assert.throws(() => deletePath(''), /nothing was deleted/);
  assert.throws(() => deletePath('  '), /nothing was deleted/);
  const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
  assert.match(api, /taskRequest\(deletePath\(day\), \{ method: 'DELETE' \}/);
});

test('an older answer that arrives late is thrown away, and so is its error', async () => {
  const run = latestOnly();
  const taken = [];
  const failed = [];
  let answerSlow;
  let breakSlow;
  const slow = run(() => new Promise(resolve => { answerSlow = resolve; }), value => taken.push(value), err => failed.push(err));
  await run(async () => 'after the delete', value => taken.push(value), err => failed.push(err));
  answerSlow('before the delete');
  await slow;
  const late = run(() => new Promise((_, reject) => { breakSlow = reject; }), value => taken.push(value), err => failed.push(err));
  await run(async () => 'newest', value => taken.push(value), err => failed.push(err));
  breakSlow(new Error('old'));
  await late;
  await run(async () => { throw new Error('now'); }, value => taken.push(value), err => failed.push(err.message));
  assert.deepEqual(taken, ['after the delete', 'newest']);
  assert.deepEqual(failed, ['now']);
  assert.match(readFileSync(new URL('./Connections.tsx', import.meta.url), 'utf8'), /latest\.current\(from\.get,/);
});

test('Run now is offered only when one could start, and the page keeps looking until it appears', () => {
  const page = { available: true, on: true, peer_ready: true, items: [{ status: 'completed' }] };
  assert.equal(canRunNow(page), true);
  assert.equal(stillMoving(page), false);
  assert.equal(canRunNow({ ...page, on: false }), false);
  assert.equal(canRunNow({ ...page, peer_ready: false }), false);
  assert.equal(canRunNow({ ...page, run_asked: true }), false);
  assert.equal(stillMoving({ ...page, run_asked: true }), true);
  assert.equal(canRunNow({ ...page, items: [{ status: 'awaiting_reply' }] }), false);
  assert.equal(stillMoving({ ...page, items: [{ status: 'queued' }] }), true);
  assert.equal(stillMoving(null), false);
});

test('the Muse group is named for itself, and its delete goes to its own address', () => {
  assert.equal(speaker('muse'), 'Muse');
  assert.equal(speaker('sonnet'), 'Home Sonnet');
  const item = { status: 'queued', end_reason: '', messages: [] };
  assert.equal(outcomeLine(item, 'Muse'), 'Waiting for Muse.');
  assert.equal(outcomeLine(item), 'Waiting for home Sonnet.');
  assert.equal(outcomeLine({ ...item, status: 'expired', end_reason: 'provider_unavailable' }), 'Home Sonnet never picked it up.');
  assert.equal(outcomeLine({ ...item, status: 'skipped', end_reason: 'provider_unavailable' }, 'Muse'), 'Muse was not there, so Sonic was not asked.');
  assert.equal(reasonLine({ pass_reason: '', peer_pass_reason: 'no' }), "Muse's reason: no");
  assert.equal(reasonLine({ pass_reason: 'a', peer_pass_reason: 'b' }), "Sonic's reason: a Muse's reason: b");
  assert.equal(deletePath(undefined, '/api/muse-checkins'), '/api/muse-checkins');
  assert.equal(deletePath('2026-12-23.2', '/api/muse-checkins'), '/api/muse-checkins/2026-12-23.2');
  assert.throws(() => deletePath(' ', '/api/muse-checkins'), /nothing was deleted/);
});
