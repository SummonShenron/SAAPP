// The button's window. Two choices for the page in front: send it now, or let Sonic look at this tab when a message is about it. Reading the tab is allowed only because they pressed the extension's
// button (activeTab), which the browser keeps for that tab until it closes or leaves the site.

import { failureText, originOf, payload, readPage, READ_CHARS, sensitiveReason, shareable } from './lib.js';

const HOME = 'https://sonicassistant.com/#/chat';
const $ = (id) => document.getElementById(id);
const say = (text) => { $('status').textContent = text; };

async function start() {
  const { key, api, app } = await chrome.storage.local.get(['key', 'api', 'app']);
  if (!key || !api) {
    $('connect').hidden = false;
    $('open-app').addEventListener('click', () => chrome.tabs.create({ url: app ? `${app}/#/chat` : HOME }));
    return;
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  let page = null;
  try {
    if (tab && shareable(tab.url)) page = (await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: readPage, args: [READ_CHARS] }))[0]?.result;
  } catch { page = null; }
  if (!page) { say('This kind of page cannot be shared.'); return; }

  $('share').hidden = false;
  $('page-title').textContent = page.title || page.url;
  $('what').textContent = page.selection.trim() ? 'Only the text you selected will be sent.' : 'The text of this page will be sent.';
  const reason = sensitiveReason(page.url, page.hasPassword);
  if (reason) {
    $('warn').hidden = false;
    $('warn').textContent = `${reason} Send it or let Sonic look only if you mean to.`;
    $('send').textContent = 'Send anyway';
  }

  const offer = reason ? 'Let Sonic look anyway' : 'Let Sonic look at this tab';
  const showWatching = async () => {
    const { watched } = await chrome.storage.session.get('watched');
    const here = watched?.tabId === tab.id && watched.origin === originOf(page.url);
    $('look').textContent = here ? 'Stop letting Sonic look' : offer;
    $('look-hint').textContent = here
      ? 'Sonic can read this tab when your message is about it, until you stop it, close the tab or leave the site.'
      : 'Nothing is sent now. Sonic reads this tab only when your message is about it.';
    return here;
  };
  await showWatching();
  $('look').addEventListener('click', async () => {
    if (await showWatching()) {
      await chrome.storage.session.remove('watched');
      await chrome.action.setBadgeText({ tabId: tab.id, text: '' });
    } else {
      const { watched } = await chrome.storage.session.get('watched');
      if (watched?.tabId) await chrome.action.setBadgeText({ tabId: watched.tabId, text: '' }).catch(() => {});      // one tab at a time
      await chrome.storage.session.set({ watched: { tabId: tab.id, origin: originOf(page.url), warned: !!reason } });
      await chrome.action.setBadgeBackgroundColor({ color: '#cf8a5a' });
      await chrome.action.setBadgeText({ tabId: tab.id, text: 'ON' });
      say('Go back to your Sonic chat and talk about it.');
    }
    await showWatching();
  });

  $('send').addEventListener('click', async () => {
    $('send').disabled = true;
    say('Sending...');
    try {
      const response = await fetch(`${api}/api/extension/page`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` }, body: JSON.stringify(payload(page, $('question').value)),
      });
      const body = await response.json().catch(() => ({}));
      if (response.ok) { $('share').hidden = true; say('Sent. It is waiting in your Sonic chat for 15 minutes.'); return; }
      if (response.status === 401) await chrome.storage.local.remove(['key', 'keyId']);
      say(failureText(response.status, body.detail));
    } catch {
      say(failureText(0));
    }
    $('send').disabled = false;
  });
}

void start();
