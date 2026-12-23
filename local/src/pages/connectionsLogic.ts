/** What the Connections page says about each day's check-in (backend/utils/checkins.py holds the statuses and reasons). */
export interface CheckinMessage { n: number; from: string; text: string; at: string }
export interface CheckinItem { id: string; day: string; status: string; end_reason: string; decision: string; pass_reason: string; messages: CheckinMessage[] }
export interface CheckinPage { available: boolean; on?: boolean; peer_ready?: boolean; items?: CheckinItem[] }

export const OPEN_STATUSES = ['proposed', 'queued', 'awaiting_reply'];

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
