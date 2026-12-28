import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { OPEN_STATUSES, addressedTo, channelLine, outcomeLine, quietTurns, reasonLine, speaker, deletePath, latestOnly, canRunNow, stillMoving, oneRun, runFile, canHide, ledgerHeading, ledgerReplyLine, ledgerState } from './connectionsLogic.ts';

const item = (status, end_reason = '', extra = {}) => ({ id: 'i', day: '2030-01-02', status, end_reason, decision: '', pass_reason: '', messages: [], ...extra });

test('every status and reason the server writes reads as what happened', () => {
  const python = readFileSync(new URL('../../../backend/utils/checkins.py', import.meta.url), 'utf8');
  const statuses = python.match(/^PROPOSED, .* = (.*)$/m)[1].match(/[a-z_]+/g);
  assert.equal(statuses.length, 8);
  for (const status of statuses) assert.equal(outcomeLine(item(status)) === 'It did not work: something failed.', status === 'failed', status);
  assert.deepEqual(OPEN_STATUSES, ['proposed', 'queued', 'awaiting_reply', 'open']);      // 'open' is the shared channel's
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

test('every status and ending the shared channel writes reads as what happened', () => {
  const python = readFileSync(new URL('../../../backend/utils/agent_channel.py', import.meta.url), 'utf8');
  const statuses = python.match(/^OPEN, .* = (.*)$/m)[1].match(/[a-z_]+/g);
  assert.equal(statuses.length, 5);
  for (const status of statuses) assert.equal(channelLine(item(status)) === 'It did not work: something failed.', status === 'failed', status);
  assert.equal(channelLine(item('open', '', { waiting_on: 'muse' })), 'Waiting for Muse.');
  assert.equal(channelLine(item('skipped', 'nobody_started')), 'Nobody chose to start.');
  assert.match(channelLine(item('skipped', 'budget')), /low-power/);
  assert.match(channelLine(item('skipped', 'provider_unavailable')), /nobody was asked/);
  assert.equal(channelLine(item('completed', 'ran_out', { messages: [{ n: 1 }] })), '1 message.');
  assert.match(channelLine(item('completed', 'cap', { messages: [{ n: 1 }, { n: 2 }] })), /2 messages, the most allowed/);
  assert.match(channelLine(item('completed', 'budget', { messages: [{ n: 1 }] })), /cut short/);
});

test('every turn that ended without a message is said with its reason, and only those', () => {
  const python = readFileSync(new URL('../../../backend/utils/agent_channel.py', import.meta.url), 'utf8');
  const outcomes = python.match(/^WROTE, .* = (.*?) {2,}#/m)[1].match(/[a-z_]+/g);
  assert.deepEqual(outcomes, ['wrote', 'passed', 'expired', 'unreachable', 'failed']);
  const turns = outcomes.map(outcome => ({ who: 'sonnet', outcome, reason: outcome === 'passed' ? 'not today' : '' }));
  assert.deepEqual(quietTurns(item('completed', '', { turns })), [
    'Home Sonnet passed: not today', 'Home Sonnet did not answer in time.', 'Home Sonnet could not be reached.', "Home Sonnet's turn failed.",
  ]);
  assert.deepEqual(quietTurns(item('completed')), []);
});

test('a goodbye and a refused send each say why', () => {
  const turns = [
    { who: 'muse', outcome: 'wrote', reason: '', left: true }, { who: 'sonic', outcome: 'wrote', reason: 'time to go', left: true }, { who: 'sonnet', outcome: 'wrote', reason: '' },
    { who: 'muse', outcome: 'unreachable', reason: 'That is the limit.' },
  ];
  assert.deepEqual(quietTurns(item('completed', '', { turns })), ['Muse said goodbye.', 'Sonic said goodbye: time to go', "Muse's turn was not sent: That is the limit."]);
});

test('one run is cut out of the download, under its own file name', () => {
  const all = { records: [{ id: '2030-01-02', n: 1 }, { id: '2030-01-02.2', n: 2 }], note: 'kept' };
  assert.deepEqual(oneRun(all, '2030-01-02'), { records: [{ id: '2030-01-02', n: 1 }], note: 'kept' });
  assert.deepEqual(oneRun(all, '2030-01-02.2').records, [{ id: '2030-01-02.2', n: 2 }]);
  assert.throws(() => oneRun(all, '2030-01-03'), /nothing was downloaded/);
  assert.equal(all.records.length, 2);
  assert.equal(runFile('muse-check-ins.json', '2030-01-02.2'), 'muse-check-ins-2030-01-02.2.json');
  const page = readFileSync(new URL('./Connections.tsx', import.meta.url), 'utf8');
  assert.match(page, /download\(item\.key\)/);
  assert.match(page, /key \? oneRun\(all, key\) : all/);
  assert.match(page, /key \? runFile\(from\.file, key\) : from\.file/);
});

test('who a message was for is said only when it was one of the others', () => {
  assert.equal(addressedTo({ to: ['muse'] }), ' to Muse');
  assert.equal(addressedTo({ to: ['muse', 'sonnet'] }), '');
  assert.equal(addressedTo({}), '');
});

test('a chance says who started it, and whose reason is whose', () => {
  const two = [{ n: 1 }, { n: 2 }];
  assert.equal(outcomeLine(item('completed', 'concluded', { messages: two, opened_by: 'muse' }), 'Muse'), '2 messages, started by Muse.');
  assert.equal(outcomeLine(item('completed', 'cap', { messages: two, opened_by: 'sonnet' })), '2 messages, started by home Sonnet, the most allowed.');
  assert.equal(outcomeLine(item('completed', 'concluded', { messages: two, opened_by: 'sonic' })), '2 messages.');
  assert.equal(outcomeLine(item('skipped', 'declined', { peer_offered: true })), 'Neither chose to start.');
  assert.equal(outcomeLine(item('skipped', 'declined')), 'Sonic chose not to.');          // a record from before the peer could start
  assert.equal(reasonLine(item('skipped', 'declined', { peer_pass_reason: 'no' }), 'home Sonnet'), "Home Sonnet's reason: no");
});

const entry = (state, extra = {}) => ({ number: 4, author: 'muse', text: 'x', at: '2026-12-27T10:00:00+00:00', state, replies: [], ...extra });

test('a ledger entry says who wrote it, when, what it replaced and where it stands', () => {
  assert.equal(ledgerHeading(entry('shown')), '#4 Muse, 2026-12-27');
  assert.equal(ledgerHeading(entry('shown', { author: 'sonnet', replaces: 2 })), '#4 Home Sonnet, 2026-12-27 (replaces #2)');
  assert.equal(ledgerState(entry('shown')), 'On their list');
  assert.equal(ledgerState(entry('replaced', { replaced_by: 9 })), 'Replaced by #9');
  assert.match(ledgerState(entry('dropped')), /^Off their list/);
  assert.equal(ledgerState(entry('hidden')), 'Hidden by you');
});

test('an answer to an entry says who agreed or disagreed, and why when they said', () => {
  assert.equal(ledgerReplyLine({ who: 'sonic', stance: 'agree', reason: '' }), 'Sonic agreed.');
  assert.equal(ledgerReplyLine({ who: 'muse', stance: 'disagree', reason: 'too broad' }), 'Muse disagreed: too broad');
});

test('a removed entry has nothing to hide, every other can be hidden or put back', () => {
  assert.equal(canHide(entry('removed')), false);
  for (const state of ['shown', 'dropped', 'replaced', 'withdrawn', 'hidden']) assert.equal(canHide(entry(state)), true);
});
