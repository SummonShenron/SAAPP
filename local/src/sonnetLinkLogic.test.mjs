// Run with: npm test (from local/). Settings, "Home Sonnet": the words, the polling rule, the set-up lines, and that they match the server and the home command.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { POLL_QUIET_MS, POLL_WAITING_MS, SONNET_RUNNER_SINCE, connectionLine, homeBusy, homeRequestLine, homeRunnerActions, homeRunnerLine, keyLabel, pollInterval, setupCommands, threadsLine } from './sonnetLinkLogic.ts';
import { requestsToShow } from './runnerLogic.ts';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...parts) => fs.readFileSync(path.join(here, ...parts), 'utf8').replace(/\r\n/g, '\n');

const now = Date.parse('2026-12-21T12:00:00+00:00');
const ago = seconds => new Date(now - seconds * 1000).toISOString();
// the shape backend/utils/sonnet_link.py status() sends, with the route's `available`
const status = (over = {}) => ({ available: true, has_key: true, connected: false, last_seen: null, open: 0, inbox: 0, last_thread: null, ...over });

test('the page asks again only where there is a key, and quickly until home has used it once', () => {
  for (const none of [null, { available: false }, status({ has_key: false })]) assert.equal(pollInterval(none), null);
  assert.equal(pollInterval(status()), POLL_WAITING_MS);
  assert.equal(pollInterval(status({ last_seen: ago(5000) })), POLL_QUIET_MS);
});

test('the connection line says where it stands and never calls a quiet home broken', () => {
  assert.equal(connectionLine(null, now), '');
  assert.equal(connectionLine({ available: false }, now), '');
  assert.match(connectionLine(status({ has_key: false }), now), /^Not connected/);
  assert.match(connectionLine(status(), now), /Nothing from home has used it yet/);
  assert.equal(connectionLine(status({ connected: true, last_seen: ago(10) }), now), 'Connected. Home checked in just now.');
  assert.equal(connectionLine(status({ last_seen: ago(600) }), now), 'Home last checked in 10 minutes ago.');
});

test('open threads are counted, with the ones waiting for me', () => {
  assert.equal(threadsLine(status()), '');
  assert.equal(threadsLine(null), '');
  assert.equal(threadsLine(status({ open: 1 })), '1 thread is open.');
  assert.equal(threadsLine(status({ open: 2, inbox: 1 })), '2 threads are open, 1 waiting for you.');
});

test('the button says when it replaces a key', () => {
  assert.equal(keyLabel(status({ has_key: false }), false), 'Make a key');
  assert.equal(keyLabel(status(), false), 'Make a new key');
  assert.equal(keyLabel(status(), true), 'Making a key...');
});

test('the set-up lines hold the address and never the key, and use what the home command reads', () => {
  const lines = setupCommands('https://saapp.example.com/').map(step => step.command);
  assert.equal(lines[0], "$env:SONNET_LINK_URL = 'https://saapp.example.com'");
  assert.equal(setupCommands("https://x.example/a'b")[0].command, "$env:SONNET_LINK_URL = 'https://x.example/a''b'", 'a quote cannot end the string early');
  assert.match(lines[1], /Read-Host 'Key' -AsSecureString/);
  const say = read('..', '..', 'runner', 'src', 'saapp_runner', 'home', 'say.py');
  for (const name of ['SONNET_LINK_URL', 'SONNET_LINK_KEY']) assert.ok(say.includes(`env.get("${name}")`) && lines.join('\n').includes(`$env:${name} =`), name);
  assert.ok(say.includes('"--check"') && lines[2] === 'python home_link\\sonnet_say.py --check');
  const worker = read('..', '..', 'runner', 'src', 'saapp_runner', 'home', 'worker.py');
  assert.ok(lines[3].endsWith('pip install -r home_link\\requirements.txt') && read('..', '..', 'home_link', 'requirements.txt').includes('claude-agent-sdk=='));
  assert.ok(lines[4].endsWith('claude_agent_sdk\\_bundled\\claude.exe setup-token'), 'the sign-in program the SDK ships');
  assert.equal(lines[5], 'home_link\\.venv\\Scripts\\python.exe home_link\\sonnet_worker.py');
  assert.ok(worker.includes('PLAN_VARIABLE, API_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"') && setupCommands('https://x.example').every(step => !/ANTHROPIC_API_KEY|--api-key/.test(step.command)), 'the card sets up the plan sign-in');
  assert.ok(worker.includes('say.load_key(env)') && worker.includes('os.environ.get("SONNET_LINK_URL", "")') && /DAILY_BUDGET = 2\.00/.test(worker), 'the worker reads the same two, and the limit the card states is its own');
  assert.equal(setupCommands.length, 1, 'it takes the address and nothing else: there is no way to pass it a key');
});

test('the card is on the Connections page only where the server says so, and a guest never asks', () => {
  const page = read('pages', 'Connections.tsx');
  assert.match(page, /if \(guest\) return undefined;[\s\S]*getSonnetLink\(\)/);
  assert.match(page, /\{sonnet\?\.available && <SonnetSettingsCard initial=\{sonnet\} \/>\}/);
});

test('the records are for admins only: everyone else gets the setup tab alone', () => {
  const page = read('pages', 'Connections.tsx');
  assert.match(page, /const tab: Tab = admin \? chosen : 'setup';/);
  assert.match(page, /\.\.\.\(admin \? \[\{ id: 'checkins' as Tab/);
  assert.match(page, /\{tab !== 'setup' && \(/);
});

test('the four calls go to routes the server has', () => {
  const api = read('api.ts');
  const app = read('..', '..', 'app.py');
  for (const [call, route] of [["taskRequest('/api/sonnet', {}", '@app.get("/api/sonnet")'], ["'/api/sonnet/key', { method: 'POST' }", '@app.post("/api/sonnet/key")'],
    ["'/api/sonnet/disconnect', { method: 'POST' }", '@app.post("/api/sonnet/disconnect")'], ["'/api/sonnet/stop', { method: 'POST' }", '@app.post("/api/sonnet/stop")']]) assert.ok(api.includes(call) && app.includes(route), route);
});

test('the key is kept only in the page state and every help id has a tip', async () => {
  const card = read('components', 'SonnetSettingsCard.tsx');
  assert.ok(!/localStorage|sessionStorage|console\./.test(card));
  assert.ok(card.includes('setupCommands(BASE_URL)') && card.includes('Shown this once.'));
  const { HELP_TIPS } = await import('./components/helpTips.ts');
  for (const id of ['sonnet.card', 'sonnet.key']) assert.ok(id in HELP_TIPS, id);
});

// the shape backend/utils/runner_jobs.py public_runner() sends for one runner, as far as this card reads it
const home = (over = {}) => ({ state: 'off', code: '', history: false, project: '', ...over });
const runner = (over = {}) => ({ id: 'r', name: 'laptop', version: '0.3.0', connected: true, requests: [], sonnet: home(), ...over });
const actions = one => homeRunnerActions(one).map(button => button.action);

test('a computer that cannot run it says why and offers nothing', () => {
  for (const [over, words] of [[{ version: '0.2.8' }, /Update this runner/], [{ version: '' }, /Update this runner/], [{ version: 'dev' }, /Update this runner/], [{ connected: false }, /not running right now/], [{ sonnet: null }, /Windows only/]]) {
    assert.match(homeRunnerLine(runner(over)), words);
    assert.deepEqual(actions(runner(over)), []);
  }
});

test('each state has its sentence and only the buttons that make sense', () => {
  for (const [sonnet, words, expected] of [
    [home(), /Not set up/, ['connect']],
    [home({ state: 'installing' }), /Installing/, []],
    [home({ state: 'asking' }), /window on that computer/, []],
    [home({ state: 'running', project: 'saapp', history: true }), /^Running, reading saapp, with a saved conversation\.$/, ['stop', 'connect']],
    [home({ state: 'running' }), /^Running\.$/, ['stop', 'connect']],
    [home({ state: 'running', code: 'restarting' }), /started again/, ['stop', 'connect']],
    [home({ state: 'stopped' }), /^Stopped\.$/, ['start', 'connect']],
    [home({ state: 'failed', code: 'crashed' }), /keeps stopping/, ['start', 'connect']],
    [home({ state: 'needs_setup', code: 'key_refused' }), /no longer accepted/, ['connect']],
    [home({ state: 'failed', code: 'something new' }), /Something went wrong/, ['connect']],
  ]) {
    assert.match(homeRunnerLine(runner({ sonnet })), words, sonnet.state);
    assert.deepEqual(actions(runner({ sonnet })), expected, sonnet.state + ' ' + sonnet.code);
  }
});

test('every reason the server keeps has words of its own, apart from the ones that are ordinary', () => {
  const codes = read('..', '..', 'backend', 'utils', 'runner_jobs.py').match(/^SONNET_CODES = \(([^)]*)\)/m)[1].match(/[a-z_]+/g);
  const ordinary = ['declined', 'error', 'not_installed', 'not_connected', 'restarting'];
  for (const code of codes.filter(one => !ordinary.includes(one))) assert.ok(!/Something went wrong/.test(homeRunnerLine(runner({ sonnet: home({ state: 'failed', code }) }))), code);
  assert.ok(read('..', '..', 'backend', 'utils', 'runner_jobs.py').includes(`SONNET_SINCE = (${SONNET_RUNNER_SINCE.split('.').join(', ')})`), 'the page and the server name the same first version');
});

const ask = (state, over = {}) => ({ id: 'q', name: 'home Sonnet', state, kind: 'sonnet', action: 'connect', ...over });

test('the last thing asked is reported while it matters, and the page looks again quickly until it is settled', () => {
  assert.equal(homeRequestLine(runner()), '');
  assert.match(homeRequestLine(runner({ requests: [ask('waiting')] })), /pick that up/);
  assert.match(homeRequestLine(runner({ requests: [ask('waiting'), ask('declined')] })), /You cancelled/);
  assert.match(homeRequestLine(runner({ requests: [ask('expired')] })), /Nobody answered/);
  assert.equal(homeRequestLine(runner({ requests: [ask('connected'), { id: 'f', name: 'x', state: 'declined' }] })), '', "a folder's request is not this card's");
  for (const busy of [runner({ requests: [ask('waiting')] }), runner({ requests: [ask('asked')] }), runner({ sonnet: home({ state: 'installing' }) }), runner({ sonnet: home({ state: 'asking' }) })]) assert.equal(homeBusy([runner(), busy]), true);
  assert.equal(homeBusy([runner({ requests: [ask('done')], sonnet: home({ state: 'running' }) })]), false);
});

test("the runner card does not list this card's requests", () => {
  assert.deepEqual(requestsToShow([ask('declined'), { id: 'f', name: 'x', state: 'declined' }]).map(one => one.id), ['f']);
});

test('the call to a runner goes to the route the server has, and by hand stays underneath', () => {
  assert.ok(read('api.ts').includes('`/api/runner/runners/${encodeURIComponent(id)}/sonnet`') && read('..', '..', 'app.py').includes('@app.post("/api/runner/runners/{runner_id}/sonnet")'));
  const card = read('components', 'SonnetSettingsCard.tsx');
  assert.ok(card.indexOf('homeRunnerActions(runner)') < card.indexOf('Set it up by hand instead') && card.indexOf('Set it up by hand instead') < card.indexOf('setupCommands(BASE_URL)'));
});

test('a runner list that failed once stops saying so when it loads again', () => {
  const card = read('components', 'SonnetSettingsCard.tsx');
  assert.match(card, /setRunners\(\(await listRunners\(\)\)\.runners\);\n      setRunnersError\(''\);/);
});

test('a change that did not take says so, beside what still runs', () => {
  assert.equal(homeRunnerLine(runner({ sonnet: home({ state: 'running', project: 'saapp', code: 'no_key' }) })),
    'Running, reading saapp. The last change did not take: The runner could not get its key. Connect it again.');
  assert.match(homeRunnerLine(runner({ sonnet: home({ state: 'stopped', code: 'error' }) })), /^Stopped\. The last change did not take: something went wrong there\.$/);
  assert.equal(homeRunnerLine(runner({ sonnet: home({ state: 'running', code: '' }) })), 'Running.');
});
