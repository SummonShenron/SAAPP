// The bookkeeping for messages sent into a turn that is already running (POST /api/chat/steer), and for the files that go with them. Chat.tsx holds the lists; the rules are here.

export interface SentFile { filename: string; content: string }

/** One steering message. `applied`: the server says the running turn took it in. `answered`: its request has come back (an upload can outlast the turn). */
export interface Steer { id: string; text: string; files: SentFile[]; applied: boolean; answered: boolean }

/** A message waiting to be sent as an ordinary one, once no turn is running. */
export interface Resend { id: string; text: string; files?: SentFile[]; supportChoice?: string }

/** The message box without the files that have just gone out. Matched as the same object, so a second file of the same name stays. */
export const withoutSent = <T>(current: T[], sent: readonly T[]): T[] => current.filter(file => !sent.includes(file));

/** The files of a message that did not get through, back in the box ahead of anything added since. */
export const putBack = <T>(current: T[], sent: readonly T[]): T[] => (sent.length ? [...sent, ...withoutSent(current, sent)] : current);

/** The server took in this many steering messages, oldest first. Marks them and returns their ids. */
export function markApplied(log: Steer[], count: number): string[] {
  const ids: string[] = [];
  for (const entry of log) {
    if (ids.length >= count) break;
    if (!entry.applied) {
      entry.applied = true;
      ids.push(entry.id);
    }
  }
  return ids;
}

/**
 * The turn is over. What was never taken in is dropped after a Stop, and otherwise sent as an ordinary message. A message whose request has not come back yet stays on the list
 * (`waiting`): it is decided by afterReply, so it is not sent twice.
 */
export function endOfTurn(log: Steer[], stopped: boolean): { dropped: Steer[]; resend: Steer[]; waiting: Steer[] } {
  const unapplied = log.filter(entry => !entry.applied);
  if (stopped) return { dropped: unapplied, resend: [], waiting: [] };
  return { dropped: [], resend: unapplied.filter(entry => entry.answered), waiting: unapplied.filter(entry => !entry.answered) };
}

/**
 * A steering request came back with `status`. "queued": the running turn has it. "send_after": nothing will act on it, so it goes as an ordinary message (it is off the list).
 * "gone": it was already settled (a Stop dropped it, or it was applied and its turn ended).
 */
export function afterReply(log: Steer[], id: string, status: string, turnRunning: boolean): { log: Steer[]; outcome: 'queued' | 'send_after' | 'gone'; entry?: Steer } {
  const entry = log.find(item => item.id === id);
  if (!entry) return { log, outcome: 'gone' };
  entry.answered = true;
  if (entry.applied || (status === 'queued' && turnRunning)) return { log, outcome: 'queued', entry };
  return { log: log.filter(item => item !== entry), outcome: 'send_after', entry };
}

/** Runs jobs one after another, in the order asked: steering requests must reach the server in the order they were typed (a large photo uploads slower than the words sent after it). */
export function oneAtATime(): <T>(job: () => Promise<T>) => Promise<T> {
  let last: Promise<unknown> = Promise.resolve();
  return <T>(job: () => Promise<T>) => {
    const next = last.then(job);
    last = next.catch(() => undefined);
    return next;
  };
}
