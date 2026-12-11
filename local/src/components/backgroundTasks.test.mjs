// Run with: npm test (from local/). The Background tasks card (components/SessionColumn.tsx): its rows, and what stopping each one calls.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { BACKGROUND_EMPTY, backgroundCardShown, backgroundSummary, taskRows } from './backgroundTasksLogic.ts';

const server = { runner_id: 'r1', runner_name: 'laptop', project_id: 'p1', project_name: 'local-rag', name: 'frontend', port: 5173, exposed: false, connected: true };
const command = { job_id: 'j1', kind: 'command', label: 'pytest -q', project_name: 'local-rag', started_at: '2026-12-11T12:00:00Z', cancelling: false };

test('each running thing is a row with what stopping it needs, servers first and the browser last', () => {
  const rows = taskRows({ servers: [server], commands: [command] }, { available: true, open: true, address: 'https://reddit.com/r/python', seconds_left: 540 });
  assert.deepEqual(rows.map(r => r.kind), ['server', 'command', 'browser']);
  assert.deepEqual(rows[0].target, { kind: 'server', runnerId: 'r1', projectId: 'p1', name: 'frontend' });
  assert.deepEqual(rows[1].target, { kind: 'command', jobId: 'j1' });
  assert.deepEqual(rows[2].target, { kind: 'browser' });
  assert.equal(rows[0].title, 'frontend on port 5173');
  assert.equal(rows[0].detail, 'local-rag · laptop');
  assert.equal(rows[2].detail, 'reddit.com/r/python · Closes in 9 min if nothing is done');
  assert.deepEqual(rows.map(r => r.stopLabel), ['Stop', 'Stop', 'Close']);
});

test('nothing running means no rows, and a closed browser is not a row', () => {
  assert.deepEqual(taskRows(null, null), []);
  assert.deepEqual(taskRows({ servers: [], commands: [] }, { available: true, open: false }), []);
  assert.equal(backgroundSummary([]), 'none running');
  assert.equal(backgroundSummary(taskRows({ servers: [server], commands: [command] }, null)), '2 running');
  assert.match(BACKGROUND_EMPTY, /Nothing is running/);
});

test('a server other computers can reach, or whose runner went quiet, is marked, and a row just stopped says so', () => {
  const [exposed, quiet] = taskRows({ servers: [{ ...server, exposed: true }, { ...server, name: 'backend', port: 8000, connected: false }], commands: [] }, null);
  assert.equal(exposed.warn, true);
  assert.match(exposed.detail, /other computers on your network can reach it/);
  assert.equal(quiet.warn, true);
  assert.match(quiet.detail, /its runner is not answering/);
  const [plain] = taskRows({ servers: [server], commands: [] }, null);
  assert.equal(plain.warn, false);
  const [stopping] = taskRows({ servers: [server], commands: [] }, null, new Set([plain.id]));
  assert.equal(stopping.detail, 'Stopping...');
  assert.equal(taskRows({ servers: [], commands: [{ ...command, cancelling: true }] }, null)[0].detail, 'Stopping...');
  assert.equal(taskRows(null, { available: true, open: true, address: '' }, new Set(['browser']))[0].detail, 'Closing...');
});

test('a card still waiting for the persons Run is a row they can cancel, and the summary counts it apart from what runs', () => {
  const waiting = { job_id: 'w1', kind: 'serve', label: 'Start npm run dev', project_name: 'local-rag' };
  const rows = taskRows({ servers: [server], commands: [], waiting: [waiting] }, null);
  assert.deepEqual(rows.map(r => r.kind), ['server', 'waiting']);
  assert.equal(rows[1].title, 'Start npm run dev');
  assert.equal(rows[1].detail, 'local-rag · waiting for your Run in the chat');
  assert.equal(rows[1].stopLabel, 'Cancel');
  assert.equal(rows[1].warn, true);
  assert.deepEqual(rows[1].target, { kind: 'command', jobId: 'w1' });
  assert.equal(backgroundSummary(rows), '1 running, 1 waiting for you');
  assert.equal(backgroundSummary(taskRows({ servers: [], commands: [], waiting: [waiting] }, null)), '1 waiting for you');
  assert.equal(taskRows({ servers: [], commands: [], waiting: [waiting] }, null, new Set(['waiting:w1']))[0].detail, 'Cancelling...');
  assert.deepEqual(taskRows({ servers: [], commands: [] }, null), [], 'an older server that does not send waiting still works');
});

test('the card is drawn only for an account that can start these things', () => {
  assert.equal(backgroundCardShown(false, false), false);
  assert.equal(backgroundCardShown(true, false), true);
  assert.equal(backgroundCardShown(false, true), true);
});

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...parts) => fs.readFileSync(path.join(here, ...parts), 'utf8');
const column = read('SessionColumn.tsx');
const hook = read('..', 'hooks', 'useBackgroundTasks.ts');
const chat = read('..', 'pages', 'Chat.tsx');

test('the card has a Stop on every row, Stop everything only when there is more than one, and is not drawn without controls', () => {
  assert.match(column, /\{background && \(\s*<Card\s+id="background"/);
  assert.match(column, /onClick=\{\(\) => background\.onStop\(row\)\}/);
  assert.match(column, /background\.rows\.length > 1 && <div className="sc-actions">.*Stop everything/s);
  assert.match(column, /background: 'session\.background'/);
});

test('stopping uses the calls that already existed: a server by name, a job by id, the browser by its own close', () => {
  assert.match(hook, /api\.stopRunnerServer\(target\.runnerId, target\.projectId, target\.name\)/);
  assert.match(hook, /api\.cancelRunnerJob\(target\.jobId\)/);
  assert.match(hook, /api\.closeBrowserPane\(\)/);
  assert.match(hook, /document\.visibilityState === 'visible'/, 'a hidden tab does not poll');
});

test('a guest gets no card, it is read again when a reply finishes, and stopping the browser hides its blade', () => {
  assert.match(chat, /const backgroundShown = !isGuestPrincipal\(principal\) && backgroundCardShown\(true, paneAvailable\);/);
  assert.match(chat, /useBackgroundTasks\(!isEmbedded && backgroundShown && columnVisible, !isGuestPrincipal\(principal\), paneAvailable, loading\)/);
  assert.match(chat, /if \(row\.kind === 'browser'\) setShowBrowser\(false\); void background\.stop\(row\);/);
  assert.match(chat, /background=\{backgroundShown \? \{/);
});
