/**
 * The browser extension (extension/) and the chat page's side of it (components/extensionLink.ts, useBrowserExtension, ExtensionConnect, SharedPageChip).
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { EXTENSION_IDS, askExtension, canAddExtension, disconnectLabel, handLook, hereState, pageLabel, watchedTab } from './extensionLink.ts';
import { LEFT_OUT, TEXT_CHARS, allowedApi, allowedSender, failureText, fitText, lookProblem, mayLook, payload, sensitiveReason, shareable } from '../../../extension/lib.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, '..', '..', '..');
const read = (...parts) => fs.readFileSync(path.join(root, ...parts), 'utf8');
const manifest = JSON.parse(read('extension', 'manifest.json'));
const chat = read('local', 'src', 'pages', 'Chat.tsx');

const EDGE = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0';
const PHONE = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36';
const SAFARI = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15';

test('the chat page names the ID the manifest key really gives, so it can find the extension', () => {
  const digest = crypto.createHash('sha256').update(Buffer.from(manifest.key, 'base64')).digest('hex').slice(0, 32);
  const id = [...digest].map((c) => 'abcdefghijklmnop'[parseInt(c, 16)]).join('');
  assert.deepEqual(EXTENSION_IDS, [id]);
});

test('the extension asks for no more than reading the tab you press it on, and only the app may talk to it', () => {
  assert.deepEqual([...manifest.permissions].sort(), ['activeTab', 'scripting', 'storage']);
  assert.deepEqual(manifest.host_permissions, ['https://saapp.onrender.com/*', 'http://localhost/*', 'http://127.0.0.1/*']);
  assert.equal(manifest.content_scripts, undefined);
  const cors = read('app.py').match(/allow_origins=\[([^\]]*)\]/)[1];
  for (const match of manifest.externally_connectable.matches) {
    const origin = match.replace('/*', '');
    if (/localhost|127\.0\.0\.1|saapp\.vercel\.app/.test(origin)) continue;
    assert.ok(cors.includes(`"${origin}"`), `${origin} is not an address the app is served from`);
  }
  for (const icon of Object.values(manifest.icons)) assert.ok(fs.existsSync(path.join(root, 'extension', icon)), icon);
});

test('a connect request is believed only from the app, and only for the app\'s server', () => {
  const matches = manifest.externally_connectable.matches;
  assert.equal(allowedSender('https://sonicassistant.com', matches), true);
  assert.equal(allowedSender('http://localhost:5173', matches), true);
  for (const bad of ['https://evil.com', 'http://sonicassistant.com', 'https://sonicassistant.com.evil.com', 'https://evilsonicassistant.com', 'https://evil.vercel.app', '', undefined, 'null']) {
    assert.equal(allowedSender(bad, matches), false, String(bad));
  }
  assert.equal(allowedApi('https://saapp.onrender.com/anything'), 'https://saapp.onrender.com');
  assert.equal(allowedApi('http://localhost:8000'), 'http://localhost:8000');
  for (const bad of ['https://evil.com', 'http://saapp.onrender.com', 'https://saapp.onrender.com.evil.com', 'https://other.onrender.com', 'ftp://localhost', 'http://192.168.1.4:8000', '', undefined]) {
    assert.equal(allowedApi(bad), '', String(bad));
  }
});

test('sensitive pages get a second look, ordinary ones do not', () => {
  assert.match(sensitiveReason('https://example.com/a', true), /password box/);
  for (const url of ['https://mail.google.com/mail/u/0', 'https://www.chase-bank.com/x', 'https://www.paypal.com/', 'https://vault.bitwarden.com/', 'https://mychart.example.org/']) {
    assert.match(sensitiveReason(url, false), /email, banking/, url);
  }
  assert.match(sensitiveReason('https://shop.example.com/checkout', false), /sign-in or payment/);
  for (const url of ['https://www.reddit.com/r/python', 'https://example.com/blog/login-tips', 'https://news.example.com/', 'not an address']) {
    assert.equal(sensitiveReason(url, false), '', url);
  }
});

test('only web pages are shared, the selection wins over the whole page, and it is capped', () => {
  assert.equal(shareable('https://a.com'), true);
  for (const url of ['edge://extensions', 'chrome://settings', 'file:///c:/x', 'about:blank', undefined]) assert.equal(shareable(url), false, String(url));
  assert.deepEqual(payload({ url: 'u', title: 't', text: 'whole page', selection: '  ' }, ' why? '), { url: 'u', title: 't', text: 'whole page', question: 'why?' });
  assert.equal(payload({ url: 'u', title: 't', text: 'whole page', selection: 'just this' }, '').text, 'just this');
  assert.equal(payload({ text: 'x'.repeat(TEXT_CHARS + 50) }, '').text.length, TEXT_CHARS);
  const server = read('backend', 'utils', 'browser_extension.py');
  assert.match(server, new RegExp(`TEXT_CHARS = ${TEXT_CHARS / 1000}_000`));
});

test('a failed share says what to do', () => {
  assert.match(failureText(401, 'x'), /Connect it again/);
  assert.equal(failureText(400, 'Only web pages.'), 'Only web pages.');
  assert.match(failureText(500), /Try again in a minute/);
  assert.match(failureText(0), /Could not reach Sonic/);
});

test('the chat finds the extension by its ID, and says nothing is there when it does not answer', async () => {
  const sent = [];
  const runtime = { sendMessage: (id, message, reply) => { sent.push([id, message.type]); reply({ ok: true, key_id: 'k1' }); } };
  assert.deepEqual(await askExtension({ type: 'status' }, runtime), { ok: true, key_id: 'k1' });
  assert.deepEqual(sent, [[EXTENSION_IDS[0], 'status']]);
  assert.equal(await askExtension({ type: 'status' }, undefined), null);
  assert.equal(await askExtension({ type: 'status' }, { sendMessage: (i, m, reply) => reply(undefined) }), null);
  assert.equal(await askExtension({ type: 'status' }, { sendMessage: () => { throw new Error('no'); } }), null);
  assert.equal(await askExtension({ type: 'status' }, { sendMessage: () => {} }, 5), null);
});

test('connected means this browser holds one of the keys the server still honours', () => {
  assert.equal(hereState(null, ['k1']), 'missing');
  assert.equal(hereState({ ok: true, key_id: null }, ['k1']), 'installed');
  assert.equal(hereState({ ok: true, key_id: 'old' }, ['k1']), 'installed');
  assert.equal(hereState({ ok: true, key_id: 'k1' }, ['k1']), 'connected');
  assert.equal(disconnectLabel('connected', 1), 'Disconnect');
  assert.equal(disconnectLabel('connected', 2), 'Disconnect all browsers');
  assert.equal(disconnectLabel('installed', 1), 'Disconnect my other browser');
  assert.equal(disconnectLabel('missing', 3), 'Disconnect my other browsers');
  assert.equal(canAddExtension(EDGE), true);
  assert.equal(canAddExtension(PHONE), false);
  assert.equal(canAddExtension(SAFARI), false);
  assert.equal(pageLabel({ title: 'A thread', url: 'https://x.com' }), 'A thread');
  assert.equal(pageLabel({ url: 'https://www.reddit.com/r/a' }), 'reddit.com');
  assert.equal(pageLabel({}), 'a page');
});

test('a waiting page goes with a message only after they choose it, and comes back if the message never arrived', () => {
  assert.match(chat, /const sharedPage = !supportChoice && currentAttachments === attachmentsRef\.current \? chosenPageRef\.current : null;\s*if \(sharedPage\) \{ choosePage\(null\); extension\.forget\(sharedPage\.id\); \}/);
  assert.equal(chat.match(/setAttachments\(\[\]\); choosePage\(null\);/g)?.length, 3);          // a new chat and another conversation un-choose it
  assert.equal(chat.match(/setAttachments\(\[\]\)/g)?.length, 3);
  assert.match(chat, /if \(sharedPage && !received && stillHere\) \{ extension\.restore\(sharedPage\.id\); choosePage\(sharedPage\); \}/);
  assert.match(chat, /onUse=\{\(page\) => \{ choosePage\(page\);/);
  assert.match(chat, /useBrowserExtension\(!isEmbedded && !isGuestPrincipal\(principal\)\)/);
  assert.match(read('local', 'src', 'api.ts'), /shared_page: sharedPage,/);
});

test('a long thread keeps its newest messages, the same way on both ends', () => {
  const thread = Array.from({ length: 4000 }, (_, n) => `message ${n}`).join('\n');
  const kept = fitText(thread);
  assert.equal(kept.length, TEXT_CHARS);
  assert.ok(kept.startsWith('message 0\n') && kept.endsWith('message 3999') && kept.includes(LEFT_OUT));
  assert.ok(kept.indexOf(LEFT_OUT) < TEXT_CHARS / 3, 'most of what is kept is the end');
  assert.equal(fitText('short'), 'short');
  assert.ok(payload({ text: thread }, '').text.endsWith('message 3999'));
  assert.ok(read('backend', 'utils', 'browser_extension.py').includes(`LEFT_OUT = "${LEFT_OUT.replaceAll('\n', '\\n')}"`));
});

test('the tab is read only on the site they chose, and not once it asks for a password', () => {
  const watched = { origin: 'https://www.instagram.com', warned: false };
  assert.equal(lookProblem(watched, { url: 'https://www.instagram.com/direct/t/2' }), '');
  assert.equal(lookProblem(watched, { url: 'http://localhost:8000/x' }), 'left', 'a site the extension may always reach is still a different site');
  assert.equal(lookProblem(watched, { url: 'https://www.instagram.com/', hasPassword: true }), 'sensitive');
  assert.equal(lookProblem({ ...watched, warned: true }, { url: 'https://www.instagram.com/', hasPassword: true }), '');
  assert.equal(lookProblem(watched, null), 'failed');
  assert.equal(mayLook('https://sonicassistant.com', 'https://sonicassistant.com', 'k'), true);
  assert.equal(mayLook('http://localhost:3000', 'https://sonicassistant.com', 'k'), false);
  assert.equal(mayLook('https://sonicassistant.com', 'https://sonicassistant.com', ''), false);
  assert.equal(mayLook(undefined, undefined, 'k'), false);
});

/** extension/background.js against a pretend browser: what it answers the chat page. */
const APP = 'https://sonicassistant.com';
const browser = { local: {}, session: {}, tab: { id: 7, url: 'https://www.instagram.com/direct/t/1', title: 'Chat' }, page: null, badges: [], read: 0 };
const area = (name) => ({
  get: async (keys) => Object.fromEntries([keys].flat().filter((k) => k in browser[name]).map((k) => [k, browser[name][k]])),
  set: async (values) => { Object.assign(browser[name], values); },
  remove: async (keys) => { for (const k of [keys].flat()) delete browser[name][k]; },
});
let listener = null;
globalThis.chrome = {
  runtime: { getManifest: () => manifest, onMessageExternal: { addListener: (fn) => { listener = fn; } } },
  storage: { local: area('local'), session: area('session') },
  tabs: { get: async (id) => { if (!browser.tab || id !== browser.tab.id) throw new Error('no tab'); return browser.tab; }, onUpdated: { addListener: () => {} } },
  scripting: { executeScript: async () => { browser.read += 1; if (!browser.page) throw new Error('no'); return [{ result: browser.page }]; } },
  action: { setBadgeText: async (b) => { browser.badges.push(b); } },
};
await import('../../../extension/background.js');
const send = (message, origin = APP) => new Promise((done) => { if (listener(message, { origin }, done) === false) done(undefined); });
const watch = () => {
  Object.assign(browser.local, { key: 'k.s', keyId: 'k', api: 'https://saapp.onrender.com', app: APP });
  browser.session.watched = { tabId: 7, origin: 'https://www.instagram.com', warned: false };
  browser.tab = { id: 7, url: 'https://www.instagram.com/direct/t/1', title: 'Chat' };
  browser.page = { url: 'https://www.instagram.com/direct/t/1', title: 'Chat', text: 'maya: tonight?', selection: 'picked words', hasPassword: false };
};

test('the app that connected it is told about the tab and handed what it says now', async () => {
  watch();
  assert.deepEqual((await send({ type: 'status' })).tab, { url: browser.tab.url, title: 'Chat' });
  assert.deepEqual(await send({ type: 'read' }), { ok: true, page: { url: browser.page.url, title: 'Chat', text: 'maya: tonight?' } });
  browser.page.text = `${'old '.repeat(10000)}maya: newest`;
  const long = (await send({ type: 'read' })).page.text;
  assert.equal(long.length, TEXT_CHARS);
  assert.ok(long.endsWith('maya: newest'));
});

test('another allowed page gets neither the tab nor its text, and cannot stop it', async () => {
  watch();
  const before = browser.read;
  assert.equal((await send({ type: 'status' }, 'http://localhost:3000')).tab, null);
  assert.equal((await send({ type: 'read' }, 'http://localhost:3000')).ok, false);
  assert.equal((await send({ type: 'stop' }, 'http://localhost:3000')).ok, false);
  assert.equal(await send({ type: 'read' }, 'https://evil.com'), undefined);
  assert.equal(browser.read, before);
  assert.ok(browser.session.watched);
});

test('closing the tab, leaving the site or stopping ends it', async () => {
  watch();
  browser.tab = null;
  assert.deepEqual(await send({ type: 'read' }), { ok: true, problem: 'gone' });
  assert.deepEqual(browser.session.watched, { ended: 'gone' });
  watch();
  browser.tab = { id: 7 };                                   // moved somewhere we cannot even see the address of
  assert.equal((await send({ type: 'status' })).tab, null);       // the chat's own check notices first
  assert.deepEqual(await send({ type: 'read' }), { ok: true, problem: 'left' }, 'and Sonic is still told why');
  assert.deepEqual(browser.badges.at(-1), { tabId: 7, text: '' });
  watch();
  await send({ type: 'stop' });
  assert.deepEqual(await send({ type: 'read' }), { ok: true, problem: 'none' });
  assert.deepEqual(browser.badges.at(-1), { tabId: 7, text: '' });
  watch();
  browser.page = null;
  assert.deepEqual(await send({ type: 'read' }), { ok: true, problem: 'failed' });
});

test('connecting or disconnecting forgets the tab that was chosen before', async () => {
  watch();
  await send({ type: 'disconnect' });
  assert.equal(browser.session.watched, undefined);
  watch();
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ key: 'n.s', key_id: 'n' }) });
  assert.deepEqual(await send({ type: 'connect', code: 'c', api: 'http://localhost:8000' }, 'http://localhost:5173'), { ok: true, key_id: 'n' });
  assert.equal(browser.session.watched, undefined);
});

test('the chat shows a tab only when this browser is connected, and always answers when Sonic looks', async () => {
  const tab = { url: 'https://a.com', title: 'A' };
  assert.deepEqual(watchedTab({ ok: true, key_id: 'k1', tab }, ['k1']), tab);
  assert.equal(watchedTab({ ok: true, key_id: 'old', tab }, ['k1']), null);
  assert.equal(watchedTab({ ok: true, key_id: 'k1', tab: null }, ['k1']), null);
  assert.equal(watchedTab(null, ['k1']), null);
  const handed = [];
  const report = async (id, reading) => { handed.push([id, reading]); };
  await handLook('L', report, async () => ({ ok: true, page: { url: 'u', title: 't', text: 'x' } }));
  await handLook('L', report, async () => ({ ok: true, problem: 'left' }));
  await handLook('L', report, async () => null);
  await handLook('L', async () => { throw new Error('offline'); }, async () => null);
  assert.deepEqual(handed.map((h) => h[1]), [{ url: 'u', title: 't', text: 'x' }, { problem: 'left' }, { problem: 'failed' }]);
  assert.match(chat, /payload\.event === 'tab_look'\) \{[\s\S]{0,300}void handLook\(String\(payload\.look_id \|\| ''\), reportTabLook\);/);
  assert.match(chat, /\{extension\.tab && <WatchedTabChip tab=\{extension\.tab\} onStop=/);
  assert.match(chat, /sharedPage\?\.id \?\? null,\s*extension\.tab\?\.url \?\? null,\s*!isEmbedded\s*\)/);
  assert.match(read('local', 'src', 'api.ts'), /open_tab: openTab,/);
});
