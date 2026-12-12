// What the extension decides, with no browser calls, so it can be tested (local/src/components/extensionLink.test.mjs).

export const TEXT_CHARS = 12000;       // the server keeps no more (backend/utils/browser_extension.py)

export const READ_CHARS = 200_000;     // what is taken from a page before it is fitted to TEXT_CHARS
export const LEFT_OUT = '\n[... the middle of the page is left out ...]\n';

/** At most `limit` characters, keeping the start and most of all the END: in a message thread the newest messages are at the bottom. The server does the same (fit_text). */
export function fitText(text, limit = TEXT_CHARS) {
  const whole = String(text || '');
  if (whole.length <= limit) return whole;
  const head = Math.floor((limit - LEFT_OUT.length) / 4);
  return whole.slice(0, head) + LEFT_OUT + whole.slice(whole.length - (limit - LEFT_OUT.length - head));
}

/** Runs INSIDE the page (chrome.scripting): what it says, and whether it has a password box. It must use nothing from this file. */
export function readPage(limit) {
  return {
    url: location.href,
    title: document.title,
    text: (document.body?.innerText || '').slice(-limit),
    selection: String(window.getSelection() || '').slice(0, limit),
    hasPassword: !!document.querySelector('input[type="password"]'),
  };
}

export function originOf(address) {
  try { return new URL(String(address || '')).origin; } catch { return ''; }
}

/** Only the app that connected this extension is told about the tab or handed its text: other allowed pages (any on this computer) are not. */
export function mayLook(origin, connectedApp, key) {
  return !!key && !!origin && origin === connectedApp;
}

/** Why the tab they let Sonic look at cannot be read, or ''. `watched` is what was kept when they allowed it, `page` what readPage returned just now. The keys match the server's TAB_PROBLEMS. */
export function lookProblem(watched, page) {
  if (!page) return 'failed';
  if (originOf(page.url) !== watched.origin) return 'left';
  if (!watched.warned && sensitiveReason(page.url, page.hasPassword)) return 'sensitive';
  return '';
}

/** The server the extension may talk to: the hosted one, or one on this computer. The page that connects it names the address, so anything else is refused. */
export function allowedApi(api) {
  let url;
  try { url = new URL(String(api || '')); } catch { return ''; }
  const local = url.protocol === 'http:' && (url.hostname === 'localhost' || url.hostname === '127.0.0.1');
  const hosted = url.protocol === 'https:' && url.host === 'saapp.onrender.com';
  return local || hosted ? url.origin : '';
}

/** Whether a message really came from one of the app's own pages (the manifest already says so; this checks again). `matches` is manifest.externally_connectable.matches. */
export function allowedSender(origin, matches) {
  let url;
  try { url = new URL(String(origin || '')); } catch { return false; }
  return (matches || []).some((pattern) => {
    const found = /^(https?):\/\/([^/]+)\/\*$/.exec(pattern);
    return !!found && url.protocol === `${found[1]}:` && url.hostname === found[2];
  });
}

const SENSITIVE_HOST = /bank|(^|\.)(chase|wellsfargo|capitalone|fidelity|schwab|paypal|venmo|wise|coinbase|1password|lastpass|bitwarden|dashlane)\.|(^|\.)(mail|outlook|webmail)\.|(^|\.)(mychart|patient|health)\w*\./i;
const SENSITIVE_PATH = /\/(login|signin|sign-in|password|checkout|billing|payment)s?(\/|$)/i;

/** Why this page deserves a second look before it is sent, or ''. A convenience guard, not a guarantee: it cannot know every private page. */
export function sensitiveReason(address, hasPasswordField) {
  if (hasPasswordField) return 'This page has a password box.';
  let url;
  try { url = new URL(String(address || '')); } catch { return ''; }
  if (SENSITIVE_HOST.test(url.hostname)) return 'This looks like email, banking, health or a password manager.';
  if (SENSITIVE_PATH.test(url.pathname)) return 'This looks like a sign-in or payment page.';
  return '';
}

/** Whether a page at this address can be read and shared at all. */
export function shareable(address) {
  return /^https?:\/\//i.test(String(address || ''));
}

/** What is sent: the selection when there is one, otherwise the whole page's text. */
export function payload(page, question) {
  const text = String(page.selection || '').trim() || String(page.text || '');
  return { url: page.url || '', title: page.title || '', text: fitText(text), question: String(question || '').trim() };
}

/** The sentence for a share that failed. `detail` is what the server said. */
export function failureText(status, detail) {
  if (status === 401) return 'This browser is not connected any more. Connect it again from your Sonic chat.';
  if (typeof detail === 'string' && detail) return detail;
  return status ? 'Sonic could not take that page just now. Try again in a minute.' : 'Could not reach Sonic. Check your connection and try again.';
}
