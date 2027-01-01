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

/** While a run they asked to have in the background is going, how soon to look again for its reply. */
export const RUNNING_EVERY_MS = 10_000;

export function soonClock(look: () => void, everyMs = RUNNING_EVERY_MS) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let over = false;
  return {
    /** What the last look said: whether something is still running. */
    expect(running: boolean | undefined): void {
      clearTimeout(timer);
      if (running && !over) timer = setTimeout(look, everyMs);
    },
    end(): void {
      over = true;
      clearTimeout(timer);
    },
  };
}

/** Everything one look was handed to put in the chat; the chat skips what it already shows. */
export function postedIn<T>(answer: { message: T | null; recent?: T[]; results?: T[] }): T[] {
  return [...(answer.recent ?? []), ...(answer.results ?? []), ...(answer.message ? [answer.message] : [])];
}

/** How soon the look for a due reminder is tried again when it could not ask. */
export const DUE_RETRY_MS = 1000;

/** The look at a reminder's own time, beside the half-minute ones. Whichever look first asks once the time is reached is told it is due; while none has (one was already waiting for its
 * answer, or a reply was being written) it is tried again every second. */
export function dueClock(look: () => void) {
  let dueAt: number | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let over = false;
  const fire = () => {
    look();          // asks at once when it can, and asking takes the due time
    if (!over && dueAt !== null) timer = setTimeout(fire, DUE_RETRY_MS);
  };
  return {
    /** The seconds until the next one as the server gave them, when that is soon. */
    expect(seconds: number | null | undefined): void {
      clearTimeout(timer);
      dueAt = null;
      if (over || typeof seconds !== 'number') return;
      dueAt = Date.now() + seconds * 1000;
      timer = setTimeout(fire, seconds * 1000 + 500);
    },
    /** Called as a look is sent: whether it is the one for a reminder whose time has come. */
    take(): boolean {
      if (dueAt === null || Date.now() < dueAt) return false;
      dueAt = null;
      return true;
    },
    end(): void {
      over = true;
      clearTimeout(timer);
    },
  };
}

type Placed = { id: string; sentAt?: string; reminderId?: string; taskJobId?: string };

/** Whether the chat already shows it: a reminder or a run's reply by its own id (two posted in one pass share a time), anything else by when it was written. */
export function isShown<M extends Placed>(messages: M[], arriving: M): boolean {
  if (arriving.reminderId) return messages.some(m => m.reminderId === arriving.reminderId);
  if (arriving.taskJobId) return messages.some(m => m.taskJobId === arriving.taskJobId);
  return !!arriving.sentAt && messages.some(m => m.sentAt === arriving.sentAt);
}

/** Puts a reminder in the chat empty and writes its words into it, so that the person sees Sonic saying it (a message put there whole landed below the screen).
 * Nothing changes when the chat already shows it, and nothing when the chat's list is replaced while it is writing: the next look hands it over again. */
export function writeOut<M extends Placed & { text: string; streaming?: boolean }>(arriving: M, replyingTo: string | null, update: (change: (messages: M[]) => M[]) => void,
  pacer: (release: (words: string) => void) => { push(text: string): void; drain(done: () => void): void }): void {
  update(messages => placeFollowUp(messages, { ...arriving, text: '', streaming: true }, replyingTo));
  const change = (to: (m: M) => M) => update(messages => (messages.some(m => m.id === arriving.id) ? messages.map(m => (m.id === arriving.id ? to(m) : m)) : messages));
  const words = pacer(released => change(m => ({ ...m, streaming: true, text: m.text + released })));
  words.push(arriving.text);
  words.drain(() => change(m => ({ ...m, streaming: false })));
}

/** Where a follow-up goes in the chat: at the end, or, when a reply is being written, above the message that started it (the server saved the follow-up first, and the reply must stay last).
 * One the chat already shows is not added again: the server can write it, and the page can load it with the chat before it is handed over.
 * The server may also have written it a while ago, so it goes above anything sent since. */
export function placeFollowUp<M extends Placed>(messages: M[], followUp: M, replyingTo: string | null): M[] {
  if (isShown(messages, followUp)) return messages;
  const written = Date.parse(followUp.sentAt ?? '');          // NaN when unknown, and nothing is newer than NaN
  const places = [
    messages.findIndex(m => Date.parse(m.sentAt ?? '') > written),
    replyingTo ? messages.findIndex(m => m.id === replyingTo) : -1,
  ].filter(place => place >= 0);
  const at = places.length ? Math.min(...places) : messages.length;
  return [...messages.slice(0, at), followUp, ...messages.slice(at)];
}
