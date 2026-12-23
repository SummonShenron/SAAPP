/** The words behind the home Sonnet inbox (components/SonnetInbox.tsx; backend/utils/sonnet_link.py `inbox`, docs/sonic-sonnet-link-plan.md). Pure, so it is tested without a browser. */

/** `cloud`: a cloud task's report (backend/utils/sonnet_link.py `add_report`), which comes through the same strip. */
export type SonnetSender = 'sonic' | 'sonnet' | 'jack' | 'cloud';
export interface SonnetMessage { n: number; from: SonnetSender; text: string }
/** `replied`: home Sonnet's reply to the person's own answer, shown until they put it away; nothing is owed back. */
export interface SonnetThread { id: string; openedBy: SonnetSender; replied: boolean; messages: SonnetMessage[] }

export const INBOX_POLL_MS = 60_000;
/** The longest reply the server keeps (sonnet_link.NOTE_CHARS): it refuses a longer one. */
export const NOTE_CHARS = 2000;
export const PREVIEW_CHARS = 120;

const NAMES: Record<SonnetSender, string> = { sonic: 'Sonic', sonnet: 'Home Sonnet', jack: 'You', cloud: 'Cloud task' };
export const nameOf = (sender: SonnetSender): string => NAMES[sender];

const isSender = (value: unknown): value is SonnetSender => value === 'sonic' || value === 'sonnet' || value === 'jack' || value === 'cloud';

/** The threads in a reply from the server: a thread without an id or without one readable message is left out, and so is a message from nobody we know. */
export function inboxOf(response: unknown): SonnetThread[] {
  const rows = (response as { threads?: unknown } | null)?.threads;
  if (!Array.isArray(rows)) return [];
  return rows.flatMap((row: unknown) => {
    const t = (row ?? {}) as Record<string, unknown>;
    if (typeof t.thread_id !== 'string' || !t.thread_id || !Array.isArray(t.messages)) return [];
    const messages = t.messages.flatMap((raw: unknown) => {
      const m = (raw ?? {}) as Record<string, unknown>;
      if (!isSender(m.from) || typeof m.text !== 'string' || !m.text || typeof m.n !== 'number') return [];
      return [{ n: m.n, from: m.from, text: m.text }];
    });
    if (!messages.length) return [];
    return [{ id: t.thread_id, openedBy: isSender(t.opened_by) ? t.opened_by : 'sonnet', replied: t.status === 'done', messages }];
  });
}

/** What the person is being asked: the last thing home Sonnet said (a note of theirs may have been added since), else the last message. */
export function questionOf(thread: SonnetThread): SonnetMessage {
  return [...thread.messages].reverse().find(m => m.from === 'sonnet') ?? thread.messages[thread.messages.length - 1];
}

/** The closed row's heading: what this is and whether anything is owed. */
export function titleOf(thread: SonnetThread): string {
  if (thread.openedBy === 'cloud') return 'Cloud task report';
  return thread.replied ? 'Home Sonnet replied' : 'Home Sonnet is waiting for you';
}

/** One line of the question for the closed row. */
export function previewOf(thread: SonnetThread): string {
  const line = questionOf(thread).text.replace(/\s+/g, ' ').trim();
  const letters = Array.from(line);      // whole characters: cutting by UTF-16 units can leave half an emoji
  return letters.length > PREVIEW_CHARS ? `${letters.slice(0, PREVIEW_CHARS).join('').trimEnd()}...` : line;
}

/** Names this round of this thread: once answered or stopped it is hidden, and a later question in the same thread shows again. */
export const roundKey = (thread: SonnetThread): string => `${thread.id}:${thread.messages[thread.messages.length - 1].n}`;

export const canSend = (draft: string, sending: boolean): boolean => !sending && draft.trim().length > 0 && draft.length <= NOTE_CHARS;
