// Run with: node --test src/components/folderCard.test.mjs   (from local/; Node 22.18+ runs the TypeScript module directly)
// The one folder card (2026-11-12): an open folder is one thing with two abilities, Files (the browser's upload) and Run (the runner), instead of two unrelated rows.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { folderCard, folderLine, runnerLine, runnerPairingAllowed } from './sessionColumnLogic.ts';

const NOW = new Date('2026-11-12T12:00:00Z');
const runner = (over = {}) => ({ id: 'r1', name: 'my pc', connected: true, last_seen: '2026-11-12T11:59:50Z', projects: [], requests: [], ...over });
const project = (name) => ({ id: `p-${name}`, name });

test('no folder open means no card, so the runner row and "No folder connected" stand as they were', () => {
  assert.equal(folderCard([runner()], 'disconnected', null, null, NOW), null);
  assert.equal(folderCard([runner()], 'connected', '  ', 5, NOW), null);
  assert.equal(folderCard([runner()], 'something-new', 'app', 5, NOW), null);
  assert.equal(runnerLine([runner()], NOW).text, 'Runner connected');            // the old functions are untouched: the phone strip's dots still use them
  assert.equal(folderLine('disconnected', null, null).text, 'No folder connected');
});

test('the Files line says what the folder sync is doing, with the folder name and size', () => {
  const files = (status, count = 12) => folderCard([runner()], status, 'store-api', count, NOW).files;
  assert.deepEqual(files('connected'), { tone: 'ok', text: 'Files · in sync', detail: 'store-api · 12 files' });
  assert.equal(files('syncing').text, 'Files · syncing');
  assert.equal(files('syncing').tone, 'warn');
  assert.equal(files('not-uploaded').text, 'Files · not on the server yet');
  assert.match(files('not-uploaded').detail, /uploads when you send a message/);
  assert.equal(files('needs-permission').text, 'Files · reconnect the folder');
  assert.equal(files('error').text, 'Files · sync failed');
});

test('the Run line follows the runner: checking, none set up, not answering, not added yet, ready', () => {
  const run = (runners) => folderCard(runners, 'connected', 'store-api', 12, NOW);
  assert.deepEqual([run(null).runKind, run(null).run.text], ['checking', 'Run · checking the runner']);
  assert.deepEqual([run([]).runKind, run([]).run.tone, run([]).run.text], ['none', 'off', 'Run · no runner set up']);
  const asleep = run([runner({ connected: false, last_seen: '2026-11-12T11:50:00Z' })]);
  assert.deepEqual([asleep.runKind, asleep.run.tone, asleep.run.text, asleep.run.detail], ['not_answering', 'warn', 'Run · runner not answering', 'Last seen 10 min ago']);
  const unknown = run([runner({ projects: [project('another'), project('third')] })]);
  assert.deepEqual([unknown.runKind, unknown.run.tone, unknown.run.text], ['needs_project', 'warn', 'Run · not added yet']);
  assert.equal(unknown.run.detail, 'my pc does not know "store-api"');
  const ready = run([runner({ projects: [project('Store-API')] })]);
  assert.deepEqual([ready.runKind, ready.run.tone, ready.run.text, ready.run.detail], ['ready', 'ok', 'Run · ready', 'Store-API · 10s ago']);       // the name matches case aside, as the server does
});

test('any connected runner with the project makes it ready; one runner with one OTHER project is not ready for this folder and says where checks would go', () => {
  const card = folderCard([runner({ id: 'r1', projects: [] }), runner({ id: 'r2', name: 'desktop', projects: [project('store-api')] })], 'connected', 'store-api', 1, NOW);
  assert.equal(card.runKind, 'ready');
  const fallback = folderCard([runner({ projects: [project('different-name')] })], 'connected', 'store-api', 1, NOW);       // runner_jobs.connected_runner sends a check to the only project, whatever its name
  assert.deepEqual([fallback.runKind, fallback.run.tone, fallback.run.text, fallback.run.detail], ['needs_project', 'warn', 'Run · would use "different-name"', 'my pc does not know "store-api"']);
  const two = folderCard([runner({ projects: [project('a'), project('b')] })], 'connected', 'store-api', 1, NOW);          // no fallback with two projects
  assert.equal(two.runKind, 'needs_project');
});

test('the Run line agrees with the button under it: the offer exists exactly when the card says this folder is not added', async () => {
  const { runnerProjectOffer } = await import('./sessionColumnLogic.ts');
  for (const runners of [null, [], [runner({ connected: false })], [runner()], [runner({ projects: [project('store-api')] })], [runner({ projects: [project('other')] })], [runner({ projects: [project('a'), project('b')] })]]) {
    const card = folderCard(runners, 'connected', 'store-api', 1, NOW);
    const offer = runnerProjectOffer(runners, 'connected', 'store-api');
    assert.equal(Boolean(offer), card.runKind === 'needs_project', `the button and the Run line agree for ${JSON.stringify(runners)}`);
  }
});

test('the panel draws the card while a folder is open (hidden Run line for a guest) and the old rows when none is', () => {
  const column = readFileSync(new URL('./SessionColumn.tsx', import.meta.url), 'utf8');
  assert.match(column, /const card = folderCard\(runners, folder\.status, folder\.name, folder\.fileCount, now, pick\);/);
  assert.match(column, /aria-label="Runner for checks"/);
  assert.match(column, /const \[pick, setPick\] = useRunnerPick\(runners\);/);
  assert.match(column, /\{card \? <Row line=\{card\.files\} \/> : null\}/);
  assert.match(column, /\{card \? \(runnerEnabled \? <Row line=\{card\.run\} \/> : null\) : \(runner && <Row line=\{runner\} \/>\)\}/);
  assert.match(column, /\{!card && <Row line=\{folderRow\} \/>\}/);
  assert.match(column, /\{projectOffer && <RunnerProjectAsk offer=\{projectOffer\} onAsked=\{onRunnerAsked\} \/>\}/);
});

test('chosen runner with the folder added is ready', () => {
  const runners = [runner({ id: 'a', name: 'laptop', projects: [] }), runner({ id: 'b', name: 'desktop', projects: [project('store-api')] })];
  const card = folderCard(runners, 'connected', 'store-api', 3, NOW, 'b');
  assert.equal(card.runKind, 'ready');
  assert.equal(card.run.text, 'Run · ready');
});

test('chosen runner without the folder is needs_project', () => {
  const runners = [runner({ id: 'a', name: 'laptop', projects: [] }), runner({ id: 'b', name: 'desktop', projects: [project('store-api')] })];
  const card = folderCard(runners, 'connected', 'store-api', 3, NOW, 'a');
  assert.equal(card.runKind, 'needs_project');
});

test('no pick keeps the old behaviour', () => {
  const runners = [runner({ id: 'a', name: 'laptop', projects: [] }), runner({ id: 'b', name: 'desktop', projects: [project('store-api')] })];
  assert.equal(folderCard(runners, 'connected', 'store-api', 3, NOW).runKind, 'ready');
});

test('a picked runner that is not answering is named on the Run line', () => {
  const runners = [runner({ id: 'a', name: 'laptop', connected: false, projects: [] }), runner({ id: 'b', name: 'desktop', projects: [project('store-api')] })];
  const card = folderCard(runners, 'connected', 'store-api', 3, NOW, 'a');
  assert.equal(card.runKind, 'not_answering');
  assert.equal(card.run.text, 'Run · runner not answering');
  assert.match(card.run.detail, /laptop/);
});

test('pairing allowed below the maximum', () => {
  const result = runnerPairingAllowed(2, 5);
  assert.equal(result.allowed, true);
});

test('pairing refused at the maximum', () => {
  const result = runnerPairingAllowed(5, 5);
  assert.equal(result.allowed, false);
  assert.equal(typeof result.message, 'string');
  assert.ok(result.message.length > 0);
  assert.match(result.message, /5/);
});

test('pairing refused above the maximum', () => {
  const result = runnerPairingAllowed(6, 5);
  assert.equal(result.allowed, false);
});

test('the panel pairs through the shared code store and setup block, once per press, up to the limit', () => {
  const column = readFileSync(new URL('./SessionColumn.tsx', import.meta.url), 'utf8');
  assert.match(column, /disabled=\{!pairAllowed\.allowed \|\| pairing\.asking \|\| shownCode !== null\}/);      // not while asking, nor while a code is still good
  assert.match(column, /onClick=\{\(\) => \{ void startPairing\(runners, folder\.name \?\? '', createRunnerPairing\)\.then\(\(\) => setNow\(new Date\(\)\)\); \}\}/);
  assert.match(column, /\{!pairAllowed\.allowed && <span className="sc-option-hint">\{pairAllowed\.message\}<\/span>\}/);
  assert.match(column, /\{pairing\.error && <span className="sc-option-hint" role="alert">\{pairing\.error\}<\/span>\}/);
  assert.match(column, /<RunnerPairingSetup pairing=\{shownCode\} now=\{now\.getTime\(\)\} onDone=\{clearPairing\}/);
  assert.match(column, /const shownCode = pairingNow === 'waiting' \? pairing\.entry!\.pairing : null;/);
  assert.match(column, /if \(pairingNow && pairingNow !== 'waiting'\) clearPairing\(\);/);                       // used or expired: it goes
  assert.match(column, /const timer = window\.setInterval\(\(\) => onRunnerAsked\?\.\(\), 40_000\);/);          // the new computer shows up while the code does
  assert.equal((column.match(/from '\.\.\/api';/g) ?? []).length, 1);
});

test('choosing and pairing need no folder, and Settings shows the same setup block', () => {
  const column = readFileSync(new URL('./SessionColumn.tsx', import.meta.url), 'utf8');
  assert.match(column, /\{runnerEnabled && runners !== null && runners\.length > 0 && \(\s*<div className="sc-runner-pick">/);
  assert.match(column, /<select className="sc-select" value=\{pick \?\? ''\} onChange=\{event => setPick\(event\.target\.value \|\| null\)\}/);
  assert.match(column, /<option value="">Automatic<\/option>/);                                                     // so the first computer in the list can be chosen, and a choice undone
  const settings = readFileSync(new URL('./RunnerSettingsCard.tsx', import.meta.url), 'utf8');
  assert.match(settings, /<RunnerPairingSetup pairing=\{pairing\} now=\{now\} onDone=\{\(\) => setPairing\(null\)\}/);
  assert.doesNotMatch(settings, /runner-code-line/);
  const setup = readFileSync(new URL('./RunnerPairingSetup.tsx', import.meta.url), 'utf8');
  for (const piece of [/\{pairing\.code\}/, /download\(scripts\[os\]\)/, /pairing\.commands\.join/, /pairing\.install_problem/, /minutesLeft\(pairing\.expires_at, now\)/, /copy\('code', pairing\.code\)/]) assert.match(setup, piece);
});

test('the status lines in the column and the narrow-screen strip are about the chosen computer', () => {
  const column = readFileSync(new URL('./SessionColumn.tsx', import.meta.url), 'utf8');
  assert.equal((column.match(/runnerLine\(runnersInUse\(runners, pick\), now\)/g) ?? []).length, 2);
  const rail = readFileSync(new URL('./SessionRail.tsx', import.meta.url), 'utf8');
  assert.match(rail, /runnerLine\(runnersInUse\(connection\.runners, runnerPick\)\)\.tone/);
});

test('with a choice, the card speaks about that computer only; with none and two holding the folder it asks which', () => {
  const both = [runner({ id: 'a', name: 'laptop', projects: [project('store-api')] }), runner({ id: 'b', name: 'desktop', projects: [project('store-api')] }), runner({ id: 'c', name: 'nas', projects: [project('store-api')] })];
  const unchosen = folderCard(both, 'connected', 'store-api', 3, NOW);
  assert.equal(unchosen.runKind, 'choose');
  assert.equal(unchosen.run.tone, 'warn');
  assert.match(unchosen.run.detail, /^More than one of your computers/);
  assert.equal(folderCard(both, 'connected', 'store-api', 3, NOW, 'b').runKind, 'ready');
});
