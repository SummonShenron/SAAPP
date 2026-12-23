/** What the Connections page says about each day's check-in (backend/utils/checkins.py holds the statuses and reasons). */
export interface CheckinMessage { n: number; from: string; text: string; at: string }
export interface CheckinItem { id: string; key: string; manual: boolean; day: string; status: string; end_reason: string; decision: string; pass_reason: string; messages: CheckinMessage[] }
export interface CheckinPage { available: boolean; on?: boolean; peer_ready?: boolean; run_asked?: boolean; items?: CheckinItem[] }

export const OPEN_STATUSES = ['proposed', 'queued', 'awaiting_reply'];

/** Where a delete goes. No day means every check-in, so an empty one is refused: it must never turn into that. */
export function deletePath(day?: string): string {
  if (day === undefined) return '/api/checkins';
  if (!day.trim()) throw new Error('That check-in has no date, so nothing was deleted.');
  return `/api/checkins/${encodeURIComponent(day)}`;
}

/** Only the answer to the newest request is used, so a slow refresh cannot put back what was deleted after it was asked. */
export function latestOnly() {
  let newest = 0;
  return async <T>(work: () => Promise<T>, take: (value: T) => void, fail: (err: unknown) => void): Promise<void> => {
    const mine = ++newest;
    try {
      const value = await work();
      if (mine === newest) take(value);
    } catch (err) {
      if (mine === newest) fail(err);
    }
  };
}

/** Whether the page should keep looking: an exchange is going, or one was asked for and has not appeared yet. */
export const stillMoving = (page: CheckinPage | null): boolean => !!page?.run_asked || !!page?.items?.some(item => OPEN_STATUSES.includes(item.status));

/** Run now is offered only when one could start; the server checks again. */
export const canRunNow = (page: CheckinPage): boolean => !!page.on && !!page.peer_ready && !stillMoving(page);

export const speaker = (from: string): string => (from === 'sonic' ? 'Sonic' : 'Home Sonnet');

export function outcomeLine(item: CheckinItem): string {
  if (item.status === 'proposed') return 'Sonic is deciding.';
  if (item.status === 'queued') return 'Waiting for home Sonnet.';
  if (item.status === 'awaiting_reply') return 'Home Sonnet is replying.';
  if (item.status === 'skipped') {
    if (item.end_reason === 'declined') return 'Sonic chose not to.';
    if (item.end_reason === 'budget') return 'Skipped: Sonic was in low-power mode.';
    return 'Home Sonnet was not there, so Sonic was not asked.';
  }
  if (item.status === 'completed') {
    const count = item.messages.length;
    const tail = item.end_reason === 'cap' ? ', the most allowed' : item.end_reason === 'budget' ? ', cut short by low-power mode' : '';
    return `${count} ${count === 1 ? 'message' : 'messages'}${tail}.`;
  }
  if (item.status === 'expired') return item.end_reason === 'provider_unavailable' ? 'Home Sonnet never picked it up.' : 'No reply came in time.';
  if (item.status === 'cancelled') return 'Stopped.';
  return 'It did not work: something failed.';
}

/** Sonic's own reason for stopping or passing, when it gave one. */
export const reasonLine = (item: CheckinItem): string => (item.pass_reason ? `Sonic's reason: ${item.pass_reason}` : '');
