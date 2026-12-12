/** The chat page's side of the browser extension (extension/, backend/utils/browser_extension.py): finding it, connecting it and wording what it shared. */

/** The extension's ID: fixed by the `key` in extension/manifest.json. A store listing will have its own, added here. */
export const EXTENSION_IDS = ['bjhocfbkjnhfgfjbiamaokkhifakcchk'];
export const REPLY_MS = 4000;
export const READ_MS = 12_000;         // reading a sleeping or heavy tab takes longer than a status check; the server waits 25 s

/** The tab they let Sonic look at. */
export interface WatchedTab { url: string; title: string }
/** What was read from that tab just now, or why it could not be (extension/background.js). */
export interface TabReading { url?: string; title?: string; text?: string; problem?: string }
export interface ExtensionReply { ok: boolean; key_id?: string | null; version?: string; error?: string; tab?: WatchedTab | null; page?: TabReading; problem?: string }
export type ExtensionMessage = { type: 'status' } | { type: 'connect'; code: string; api: string } | { type: 'disconnect' } | { type: 'read' } | { type: 'stop' };
/** 'missing': no extension answers. 'installed': it is here but not connected to this account. 'connected': it is. */
export type ExtensionHere = 'missing' | 'installed' | 'connected';

interface Runtime { sendMessage: (id: string, message: unknown, reply: (answer: unknown) => void) => void; lastError?: unknown }

/** What a page is given only when an installed extension lists this site; undefined otherwise. */
const pageRuntime = (): Runtime | undefined => (globalThis as { chrome?: { runtime?: Runtime } }).chrome?.runtime;

/** The extension's answer, or null when there is none (not installed, switched off, or silent). */
export async function askExtension(message: ExtensionMessage, runtime: Runtime | undefined = pageRuntime(), waitMs = REPLY_MS): Promise<ExtensionReply | null> {
  if (!runtime?.sendMessage) return null;
  for (const id of EXTENSION_IDS) {
    const answer = await new Promise<ExtensionReply | null>((done) => {
      const timer = setTimeout(() => done(null), waitMs);
      try {
        runtime.sendMessage(id, message, (value) => {
          clearTimeout(timer);
          void runtime.lastError;          // read so the browser does not report it when the extension is not there
          done(value && typeof value === 'object' ? value as ExtensionReply : null);
        });
      } catch {
        clearTimeout(timer);
        done(null);
      }
    });
    if (answer) return answer;
  }
  return null;
}

/** Where things stand, from the extension's answer and the browsers the server says are connected. */
export function hereState(reply: ExtensionReply | null, browsers: string[]): ExtensionHere {
  if (!reply) return 'missing';
  return reply.key_id && browsers.includes(reply.key_id) ? 'connected' : 'installed';
}

/** The tab Sonic may look at, as far as this chat goes: only when this browser is connected to this account. */
export function watchedTab(reply: ExtensionReply | null, browsers: string[]): WatchedTab | null {
  return reply && hereState(reply, browsers) === 'connected' && reply.tab?.url ? reply.tab : null;
}

/** Sonic asked to look (the stream's tab_look event): reads the tab through the extension and hands back what it says, or why not. The turn is waiting, so something is always sent. */
export async function handLook(lookId: string, report: (lookId: string, reading: TabReading) => Promise<unknown>,
                               ask: (message: ExtensionMessage) => Promise<ExtensionReply | null> = (message) => askExtension(message, undefined, READ_MS)): Promise<void> {
  const reply = await ask({ type: 'read' });
  try { await report(lookId, reply?.page ?? { problem: reply?.problem || 'failed' }); } catch { /* the turn stops waiting on its own */ }
}

/** Disconnect drops every browser on the account, so the button says which ones those are from where the person sits. */
export function disconnectLabel(here: ExtensionHere, connected: number): string {
  if (here !== 'connected') return connected > 1 ? 'Disconnect my other browsers' : 'Disconnect my other browser';
  return connected > 1 ? 'Disconnect all browsers' : 'Disconnect';
}

/** Whether this is a browser the extension can be added to: desktop Edge, Chrome and their relatives. */
export function canAddExtension(userAgent: string): boolean {
  return /\b(Chrome|Edg)\//.test(userAgent) && !/Mobi|Android|iPhone|iPad/i.test(userAgent);
}

/** The shared page's name on the chip: its title, else the site. */
export function pageLabel(page: { title?: string; url?: string }): string {
  if (page.title) return page.title;
  try { return new URL(page.url || '').hostname.replace(/^www\./, ''); } catch { return 'a page'; }
}
