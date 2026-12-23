// Run with: npm test (from local/). Settings, "Home Sonnet": the words, the polling rule, the set-up lines, and that they match the server and the home command.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { POLL_QUIET_MS, POLL_WAITING_MS, connectionLine, keyLabel, pollInterval, setupCommands, threadsLine } from './sonnetLinkLogic.ts';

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
  const say = read('..', '..', 'home_link', 'sonnet_say.py');
  for (const name of ['SONNET_LINK_URL', 'SONNET_LINK_KEY']) assert.ok(say.includes(`env.get("${name}")`) && lines.join('\n').includes(`$env:${name} =`), name);
  assert.ok(say.includes('"--check"') && lines[2] === 'python home_link\\sonnet_say.py --check');
  const worker = read('..', '..', 'home_link', 'sonnet_worker.py');
  assert.ok(lines[3].endsWith('pip install -r home_link\\requirements.txt') && read('..', '..', 'home_link', 'requirements.txt').includes('claude-agent-sdk=='));
  assert.ok(lines[4].endsWith('claude_agent_sdk\\_bundled\\claude.exe setup-token'), 'the sign-in program the SDK ships');
  assert.equal(lines[5], 'home_link\\.venv\\Scripts\\python.exe home_link\\sonnet_worker.py');
  assert.ok(worker.includes('PLAN_VARIABLE, API_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"') && setupCommands('https://x.example').every(step => !/ANTHROPIC_API_KEY|--api-key/.test(step.command)), 'the card sets up the plan sign-in');
  assert.ok(worker.includes('say.load_key(env)') && worker.includes('os.environ.get("SONNET_LINK_URL", "")') && /DAILY_BUDGET = 2\.00/.test(worker), 'the worker reads the same two, and the limit the card states is its own');
  assert.equal(setupCommands.length, 1, 'it takes the address and nothing else: there is no way to pass it a key');
});

test('the tab exists only where the server says so, and a guest never asks', () => {
  const account = read('pages', 'Account.tsx');
  assert.match(account, /if \(guest\) return undefined;\n    let cancelled = false;\n    getSonnetLink\(\)/);
  assert.match(account, /!guest && sonnet\?\.available \? \[\{ id: 'sonnet'/);
  assert.match(account, /activeTab === 'sonnet' && !guest && sonnet\?\.available && <SonnetSettingsCard initial=\{sonnet\} \/>/);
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
