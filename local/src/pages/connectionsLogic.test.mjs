import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { OPEN_STATUSES, outcomeLine, reasonLine, speaker } from './connectionsLogic.ts';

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
