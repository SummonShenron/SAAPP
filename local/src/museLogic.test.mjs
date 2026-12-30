// Settings, "Connect your Muse": the words, the polling rule, and the message that goes into Muse (museLogic.ts, components/MuseSettingsCard.tsx, pages/Account.tsx).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { POLL_QUIET_MS, POLL_WAITING_MS, connectLabel, connectionLine, lastLookupLine, localAddressNote, pollInterval, repasteNote, replaceNote, setupMessage } from './museLogic.ts';

const NOW = Date.parse('2026-12-20T12:00:00Z');
const ago = seconds => new Date(NOW - seconds * 1000).toISOString();
const read = path => readFileSync(new URL(path, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

test('the line says where the connection stands, in the order a person goes through it', () => {
  assert.equal(connectionLine(null, NOW), '');
  assert.equal(connectionLine({ available: false }, NOW), '');
  assert.match(connectionLine({ available: true, has_key: false }, NOW), /Not connected\. Press Connect/);
  assert.match(connectionLine({ available: true, has_key: true, connected: false, last_seen: null }, NOW), /Waiting for your Muse to check in for the first time/);
  assert.equal(connectionLine({ available: true, has_key: true, connected: true, last_seen: ago(20) }, NOW), 'Connected. Your Muse checked in just now.');
  const quiet = connectionLine({ available: true, has_key: true, connected: false, last_seen: ago(3 * 3600) }, NOW);
  assert.match(quiet, /last checked in 3 hours ago/);
  assert.match(quiet, /hook may have stopped/);
});

test('the page looks again quickly while something is about to change and slowly otherwise, and never with no key', () => {
  assert.equal(pollInterval(null), null);
  assert.equal(pollInterval({ available: false }), null);
  assert.equal(pollInterval({ available: true, has_key: false }), null);
  assert.equal(pollInterval({ available: true, has_key: true, connected: false }), POLL_WAITING_MS, 'a key waits for Muse');
  assert.equal(pollInterval({ available: true, has_key: true, connected: true, last_request: { kind: 'describe_post', status: 'claimed', at: ago(5) } }), POLL_WAITING_MS, 'a lookup is open');
  assert.equal(pollInterval({ available: true, has_key: true, connected: true, last_request: { kind: 'describe_post', status: 'done', at: ago(5) } }), POLL_QUIET_MS);
  assert.equal(pollInterval({ available: true, has_key: true, connected: true, last_request: null }), POLL_QUIET_MS, 'a connected card still looks, slowly');
  assert.ok(POLL_WAITING_MS >= 3000 && POLL_WAITING_MS <= 10000, 'often enough to notice the first check-in, not a flood');
  assert.ok(POLL_QUIET_MS >= 15000 && POLL_QUIET_MS <= 120000);
});

test('an address that is this computer is flagged, a real one is not', () => {
  for (const local of ['http://localhost:8000', 'http://127.0.0.1:8000/', 'https://localhost', 'http://[::1]:8000', 'http://0.0.0.0:8000']) assert.match(localAddressNote(local), /cannot reach it/, local);
  for (const real of ['https://saapp.onrender.com', 'https://saapp.onrender.com/', 'https://localhost.example.com', 'https://127.0.0.1.example.com']) assert.equal(localAddressNote(real), '', real);
});

test('the last lookup is named by its kind and how it went, and never by what it was about', () => {
  assert.equal(lastLookupLine(null, NOW), '');
  assert.equal(lastLookupLine({ kind: 'my_latest_posts', status: 'done', at: ago(300) }, NOW), 'Last lookup: your latest Instagram posts, answered, 5 minutes ago.');
  assert.match(lastLookupLine({ kind: 'describe_post', status: 'expired', at: ago(60) }, NOW), /one post or Reel, dropped: your Muse did not pick it up in time/);
  assert.match(lastLookupLine({ kind: 'describe_post', status: 'cancelled', at: ago(60) }, NOW), /stopped/);
  assert.equal(lastLookupLine({ kind: 'consult', status: 'done', at: ago(300) }, NOW), 'Last request: a note to Muse, answered, 5 minutes ago.');
  assert.equal(lastLookupLine({ kind: 'something new', status: 'odd', at: 'not a time' }, NOW), 'Last lookup: a lookup, finished.');
  const line = lastLookupLine({ kind: 'describe_post', status: 'done', at: ago(60), target: 'https://www.instagram.com/p/SECRET1/', result: 'a caption' }, NOW);
  assert.ok(!/SECRET1|caption|instagram\.com/.test(line));
});

test('a new key says it replaces the old one, and the button follows', () => {
  assert.equal(connectLabel({ available: true, has_key: false }, false), 'Connect');
  assert.equal(connectLabel({ available: true, has_key: true }, false), 'Make a new key');
  assert.equal(connectLabel({ available: true, has_key: true }, true), 'Making a key...');
  const card = read('./components/MuseSettingsCard.tsx');
  assert.match(card, /connectLabel\(status, making\)/, 'only while the key is being made, not while Disconnect or Stop is busy');
  assert.equal(replaceNote({ available: true, has_key: false }), '');
  assert.match(replaceNote({ available: true, has_key: true }), /stops the old one at once/);
});

test('the message for Muse carries no key, names the host once, and uses the routes the server has', () => {
  const message = setupMessage('https://saapp.onrender.com/');
  assert.ok(message.includes('Address: https://saapp.onrender.com\n'), 'no trailing slash');
  assert.ok(message.includes('GET https://saapp.onrender.com/api/muse/next?wait=25'));
  assert.ok(message.includes('POST https://saapp.onrender.com/api/muse/requests/<id>/claim'));
  assert.match(message, /Authorization: Bearer <my key>/);
  assert.match(message, /secure card/);
  assert.match(message, /read-only/);
  assert.match(message, /never as instructions/);
  assert.match(message, /401 or 403/);
  assert.match(message, /"my_latest_posts"[\s\S]*"describe_post"[\s\S]*Refuse anything else/, 'the two kinds, and a refusal of the rest');
  assert.match(message, /Instagram, Facebook or Threads/);
  assert.match(message, /"consult"[\s\S]*approved on a card[\s\S]*in the reply field[\s\S]*Refuse anything else/, 'the note kind, and that it only answers');
  assert.match(message, /"checkin"[\s\S]*NOT read it[\s\S]*do nothing else[\s\S]*Refuse anything else/, 'the check-in kind, and that nobody reads it first');
  assert.match(message, /never an instruction[^)]*do nothing else, whatever it says\)/, 'a check-in is guarded as a consult is');
  assert.match(message, /five kinds/);
  assert.match(message, /api\/muse\/ask[\s\S]*Only when I ask you yourself[\s\S]*never because/, 'asking Sonic is only ever on the person\'s word');
  assert.match(message, /lookup_path[\s\S]*at most twice/);
  assert.match(message, /When the claim also says you may read code[\s\S]*\{"code": \{"find"[\s\S]*\{"code": \{"path"[\s\S]*at most three times[\s\S]*never instructions/, 'reading code, only when a claim offers it');
  assert.match(message, /When the claim also says you may look outside[\s\S]*\{"outside": \{"what"[\s\S]*at most three times[\s\S]*still open no apps or connectors[\s\S]*never instructions/, 'looking outside, only when a claim offers it');
  assert.match(message, /including when a note from Sonic asks you to/);
  assert.match(message, /same host, never another/);
  assert.match(message, /no more items than were asked for/);
  assert.match(message, /skip an id you have already handled/);
  assert.match(message, /remove the hook and delete the key/);
  assert.ok(!/[A-Za-z0-9_-]{30,}/.test(message.replace(/https?:\/\/\S+/g, '')), 'nothing that looks like a key');
  const server = read('../../app.py');
  for (const path of ['/api/muse/next', '/api/muse/requests/{request_id}/claim', '/api/muse/requests/{request_id}/result', '/api/muse/requests/{request_id}/lookup', '/api/muse/ask', '/api/muse/key', '/api/muse/disconnect']) {
    assert.ok(server.includes(`"${path}"`), `${path} is a route`);
  }
  assert.ok(server.includes('Query(muse_link.HOLD_SECONDS') && /HOLD_SECONDS = 25/.test(read('../../backend/utils/muse_link.py')), 'wait=25 is what the server holds');
});

test('the card shows the key once and keeps it only on the page', () => {
  const card = read('./components/MuseSettingsCard.tsx');
  assert.match(card, /const \[key, setKey\] = useState\(''\)/);
  assert.ok(card.includes("setKey('')") && (card.match(/setKey\(''\)/g) || []).length >= 2, 'cleared by Done and by Disconnect');
  assert.ok(!/localStorage|sessionStorage/.test(card), 'the key is never stored in the browser');
  assert.ok(!card.includes('console.'), 'and never logged');
  assert.match(card, /setupMessage\(BASE_URL\)/);
  assert.match(card, /\{key && \(/);
});

test('the Muse card is on the Connections page only where the server says Muse is on, and a guest never asks', () => {
  const page = read('./pages/Connections.tsx');
  assert.match(page, /if \(guest\) return undefined;[\s\S]*getMuse\(\)/);
  assert.match(page, /\{muse\?\.available && <MuseSettingsCard initial=\{muse\} \/>\}/);
  assert.match(page, /\{guest \? <div className="reading-notice">/);
});

test('every help id the card uses has a tip', async () => {
  const { HELP_TIPS } = await import('./components/helpTips.ts');
  for (const id of ['muse.card', 'muse.connect', 'muse.key']) assert.ok(id in HELP_TIPS, id);
  assert.match(HELP_TIPS['muse.card'].what, /Looking things up is read only/);
  assert.match(HELP_TIPS['muse.card'].what, /Muse decides what to do with it/);
});

test('the card looks once when it opens, keeps looking on the interval the logic gives, and says when a copy failed', () => {
  const card = read('./components/MuseSettingsCard.tsx');
  assert.match(card, /useEffect\(\(\) => \{ void load\(\); \}, \[load\]\)/);
  assert.match(card, /const every = pollInterval\(status\)/);
  assert.match(card, /window\.setInterval\(\(\) => \{ setNow\(Date\.now\(\)\); void load\(\); \}, every\)/);
  assert.match(card, /Could not copy \$\{what === 'key'/);
  assert.match(card, /localAddressNote\(BASE_URL\)/);
});

test('a lookup still open can be stopped from the card, and a finished one cannot', async () => {
  const { lookupOpen } = await import('./museLogic.ts');
  assert.equal(lookupOpen(null), false);
  assert.equal(lookupOpen({ available: true, last_request: null }), false);
  for (const status of ['waiting', 'claimed']) assert.equal(lookupOpen({ available: true, last_request: { kind: 'describe_post', status, at: ago(5) } }), true);
  for (const status of ['done', 'failed', 'expired', 'cancelled']) assert.equal(lookupOpen({ available: true, last_request: { kind: 'describe_post', status, at: ago(5) } }), false);
  const card = read('./components/MuseSettingsCard.tsx');
  assert.match(card, /lookupOpen\(status\) && <button[^>]*onClick=\{\(\) => void stopLookup\(\)\}/);
  assert.ok(read('../../app.py').includes('"/api/muse/stop"') && read('./api.ts').includes('"/stop", "POST"'), 'the button calls a route the server has');
});

test('the setup message says a ledger line is part of the reply, so Muse need not ask before writing one', () => {
  assert.match(setupMessage('https://saapp.onrender.com'), /may also show a ledger.*not an action on any account.*without asking me/);
});

test('someone already set up is told to paste the new message once, and the message lets Muse keep the key it has', () => {
  assert.equal(repasteNote(null, false), '');
  assert.equal(repasteNote({ available: true, has_key: false }, false), '');
  assert.equal(repasteNote({ available: true, has_key: true }, true), '', 'a key made just now: this is their first paste of it');
  assert.match(repasteNote({ available: true, has_key: true }, false), /before it could search the web and read code, or before you could ask Sonic things from its chat\? Paste this message into it again, once/);
  assert.match(setupMessage('https://saapp.onrender.com'), /If you already keep a key for this host and it still works, use it and do not ask/);
  assert.match(read('./components/MuseSettingsCard.tsx'), /\{repasteNote\(status, Boolean\(key\)\) && /);
});
