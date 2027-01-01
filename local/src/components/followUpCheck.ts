/** Looking again, while the chat page is open, for something Sonic has to ask about a plan whose time has passed (backend/utils/follow_ups.py). */

export const LOOK_EVERY_MS = 5 * 60_000;
/** A reminder has a time, so it is asked after far more often. The question is one small read (backend/services/reminder_service.py). */
export const REMINDER_EVERY_MS = 30_000;
/** A look that stalls is given up on, so that it cannot stop the looks after it. */
export const LOOK_TIMEOUT_MS = 60_000;

export interface FollowUpWatch<T> {
  ask: (signal: AbortSignal) => Promise<{ message: T | null }>;
  timeoutMs?: number;
  /** Not looked for while the tab is hidden (nothing would be seen) or a reply is being written. */
  hidden: () => boolean;
  busy: () => boolean;
  arrived: (message: T) => void;
}

export function watchForFollowUp<T>(watch: FollowUpWatch<T>) {
  let asking = false;
  let over = false;
  return {
    async look(): Promise<void> {
      if (over || asking || watch.hidden() || watch.busy()) return;
      asking = true;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), watch.timeoutMs ?? LOOK_TIMEOUT_MS);
      try {
        const { message } = await watch.ask(controller.signal);
        if (message && !over) watch.arrived(message);
      } catch {
        /* nothing to say is the usual outcome, and a failed look is tried again later */
      } finally {
        clearTimeout(timer);
        asking = false;
      }
    },
    end(): void {
      over = true;
    },
  };
}

/** The reminders this page has not been given yet, oldest first, noted as given: the server sends a posted one again for a while, so that every page on the chat gets it. */
export function unshown<M extends { sent_at?: string }>(seen: Set<string>, ...answers: (M | M[] | null | undefined)[]): M[] {
  const fresh: M[] = [];
  for (const message of answers.flatMap((answer): M[] => (Array.isArray(answer) ? answer : answer ? [answer] : []))) {
    if (seen.has(message.sent_at ?? '')) continue;
    seen.add(message.sent_at ?? '');
    fresh.push(message);
  }
  return fresh.sort((a, b) => (a.sent_at ?? '').localeCompare(b.sent_at ?? ''));
}

/** Where a follow-up goes in the chat: at the end, or, when a reply is being written, above the message that started it (the server saved the follow-up first, and the reply must stay last).
 * One the chat already shows is not added again: the server can write it, and the page can load it with the chat before it is handed over.
 * The server may also have written it a while ago, so it goes above anything sent since. */
export function placeFollowUp<M extends { id: string; sentAt?: string }>(messages: M[], followUp: M, replyingTo: string | null): M[] {
  if (followUp.sentAt && messages.some(m => m.sentAt === followUp.sentAt)) return messages;
  const written = Date.parse(followUp.sentAt ?? '');          // NaN when unknown, and nothing is newer than NaN
  const places = [
    messages.findIndex(m => Date.parse(m.sentAt ?? '') > written),
    replyingTo ? messages.findIndex(m => m.id === replyingTo) : -1,
  ].filter(place => place >= 0);
  const at = places.length ? Math.min(...places) : messages.length;
  return [...messages.slice(0, at), followUp, ...messages.slice(at)];
}
