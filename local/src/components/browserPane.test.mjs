// Run with: npm test (from local/). The Browser pane (components/BrowserPane.tsx): its plain logic, and where the page puts it.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { ACTIVE_WINDOW_MS, closedReasonText, idleText, isActive, shownAddress } from './browserPaneLogic.ts';

const here = path.dirname(fileURLToPath(import.meta.url));
const pane = fs.readFileSync(path.join(here, 'BrowserPane.tsx'), 'utf8');
const chat = fs.readFileSync(path.join(here, '..', 'pages', 'Chat.tsx'), 'utf8');

test('only something done lately, or focus inside the live view, counts as activity', () => {
  assert.equal(isActive(1000, 1000 + ACTIVE_WINDOW_MS - 1, false), true);
  assert.equal(isActive(1000, 1000 + ACTIVE_WINDOW_MS, false), false);
  assert.equal(isActive(0, 10 * ACTIVE_WINDOW_MS, true), true);
});

test('a pane that closed on its own says why, and that the sign-in ended', () => {
  assert.match(closedReasonText('idle'), /10 minutes.*sign-in ended/);
  assert.match(closedReasonText('time_limit'), /time limit/);
  assert.equal(closedReasonText(''), '');
  assert.equal(closedReasonText(undefined), '');
});

test('the idle countdown and the address read the way a person would type them', () => {
  assert.equal(idleText(599), 'Closes in 9 min if nothing is done');
  assert.equal(idleText(30), 'Closes in under a minute if nothing is done');
  assert.equal(idleText(undefined), '');
  assert.equal(idleText(110, 'time_limit'), 'Session limit: closes in 1 min');
  assert.equal(idleText(30, 'time_limit'), 'Session limit: closes in under a minute');
  assert.equal(idleText(599, 'idle'), 'Closes in 9 min if nothing is done');
  assert.match(pane, /idleText\(state\.seconds_left, state\.ends_by\)/);
  assert.equal(shownAddress('https://reddit.com/r/python'), 'reddit.com/r/python');
  assert.equal(shownAddress('http://example.com'), 'http://example.com');
});

test('the pane frames the live view, pings only while visible, and closing it ends the browser', () => {
  assert.match(pane, /<iframe ref=\{frameRef\} className="bp-frame" src=\{state\.live_url\}/);
  assert.match(pane, /if \(document\.visibilityState !== 'visible'\) return;/);
  assert.match(pane, /const close = async \(\) => \{\s*if \(!cloud\) \{ onClose\(\); return; \}\s*try \{ await closeBrowserPane\(\); \}/);
  assert.doesNotMatch(pane, /event\.key === 'Escape'/, 'Escape must not end a sign-in');
});

test('the chat page shows the globe button only where the server allows the pane, and one blade at a time', () => {
  assert.match(chat, /\{\(paneAvailable \|\| extension\.available\) && \(\s*<button/);
  assert.match(chat, /if \(isEmbedded \|\| isGuestPrincipal\(principal\)\) \{ setPaneAvailable\(false\); return; \}/);
  assert.match(chat, /if \(showBrowser\) \{ pagePanel\.close\(\); setShowTerminal\(false\); setShowChanges\(false\); \}/);
  assert.match(chat, /if \(showTerminal\) \{ pagePanel\.close\(\); setShowBrowser\(false\); setShowChanges\(false\); \}/);
  assert.match(chat, /<BrowserPane onClose=\{\(\) => setShowBrowser\(false\)\} cloud=\{paneAvailable\} extension=\{extension\.available \? extension : null\} \/>/);
});
