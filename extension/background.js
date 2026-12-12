// Answers the Sonic chat page (externally_connectable in the manifest): is the extension there, connect it, disconnect it, and read the ONE tab the person chose to let Sonic look at. It does nothing on
// its own: a tab is read only after they allowed it from the button's window, and only when the chat page that connected the extension asks.

import { allowedApi, allowedSender, fitText, lookProblem, mayLook, originOf, readPage, READ_CHARS } from './lib.js';

const matches = chrome.runtime.getManifest().externally_connectable.matches;

const badge = (tabId, text) => chrome.action.setBadgeText({ tabId, text }).catch(() => {});

async function stopLooking() {
  const { watched } = await chrome.storage.session.get('watched');
  if (watched?.tabId) await badge(watched.tabId, '');
  await chrome.storage.session.remove('watched');
}

/** Ends it, keeping only why, so Sonic can say what happened the next time it asks. */
async function ended(tabId, problem) {
  await badge(tabId, '');
  await chrome.storage.session.set({ watched: { ended: problem } });
  return { problem };
}

/** The tab they chose, if it is still open and still on that site; otherwise the reason it is not. */
async function watchedTab() {
  const { watched } = await chrome.storage.session.get('watched');
  if (!watched) return { problem: 'none' };
  if (watched.ended) return { problem: watched.ended };
  let tab;
  try { tab = await chrome.tabs.get(watched.tabId); } catch { return ended(watched.tabId, 'gone'); }
  // The address is visible to us only while we have access to the tab, so a missing one means it has moved away.
  if (originOf(tab.url) !== watched.origin) return ended(watched.tabId, 'left');
  return { watched, tab };
}

async function look() {
  const { watched, tab, problem } = await watchedTab();
  if (problem) return { ok: true, problem };
  let page = null;
  try { page = (await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: readPage, args: [READ_CHARS] }))[0]?.result; } catch { page = null; }
  const why = lookProblem(watched, page);
  if (why) return { ok: true, problem: why };
  return { ok: true, page: { url: page.url, title: page.title, text: fitText(page.text) } };
}

async function answer(message, origin) {
  const { key, keyId, app } = await chrome.storage.local.get(['key', 'keyId', 'app']);
  if (message?.type === 'status') {
    const found = mayLook(origin, app, key) ? await watchedTab() : {};
    return { ok: true, version: chrome.runtime.getManifest().version, key_id: keyId || null, tab: found.tab ? { url: found.tab.url, title: found.tab.title || '' } : null };
  }
  if (message?.type === 'read') return mayLook(origin, app, key) ? look() : { ok: false, error: 'This page did not connect the extension.' };
  if (message?.type === 'stop') {
    if (!mayLook(origin, app, key)) return { ok: false, error: 'This page did not connect the extension.' };
    await stopLooking();
    return { ok: true };
  }
  if (message?.type === 'connect') {
    const api = allowedApi(message.api);
    if (!api) return { ok: false, error: 'That server is not one this extension talks to.' };
    const response = await fetch(`${api}/api/extension/pair`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: String(message.code || '') }) });
    const body = await response.json().catch(() => ({}));
    if (!response.ok || !body.key) return { ok: false, error: typeof body.detail === 'string' ? body.detail : 'Could not connect. Try again.' };
    await stopLooking();          // a new connection never inherits a tab chosen for the last one
    await chrome.storage.local.set({ key: body.key, keyId: body.key_id, api, app: origin });
    return { ok: true, key_id: body.key_id };
  }
  if (message?.type === 'disconnect') {
    await stopLooking();
    await chrome.storage.local.remove(['key', 'keyId', 'api', 'app']);
    return { ok: true, key_id: null };
  }
  return { ok: false, error: 'Unknown request.' };
}

// The badge on a tab's button is cleared when the tab loads a page, so it is put back while Sonic may still look.
chrome.tabs.onUpdated.addListener(async (tabId, change) => {
  if (change.status !== 'complete') return;
  const { watched } = await chrome.storage.session.get('watched');
  if (watched?.tabId === tabId && !(await watchedTab()).problem) await badge(tabId, 'ON');
});

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
  if (!allowedSender(sender.origin, matches)) return false;
  answer(message, sender.origin).then(sendResponse, () => sendResponse({ ok: false, error: 'Could not reach Sonic. Try again.' }));
  return true;          // the answer comes later
});
