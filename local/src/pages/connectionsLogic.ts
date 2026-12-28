/** What the Connections page says about each day's check-in (backend/utils/checkins.py holds the statuses and reasons). */
export interface CheckinMessage { n: number; from: string; text: string; at: string; to?: string[] }
export interface ChannelTurn { who: string; outcome: string; reason: string; left?: boolean }
export interface CheckinItem { id: string; key: string; manual: boolean; day: string; status: string; end_reason: string; decision: string; pass_reason: string; peer_pass_reason?: string; opened_by?: string; peer_offered?: boolean; messages: CheckinMessage[]; turns?: ChannelTurn[]; waiting_on?: string }
export interface CheckinPage { available: boolean; on?: boolean; peer_ready?: boolean; not_ready?: string; run_asked?: boolean; items?: CheckinItem[] }

export const OPEN_STATUSES = ['proposed', 'queued', 'awaiting_reply', 'open'];

/** One run cut out of the whole download, so that what has been read already is not fetched into a file again. */
export function oneRun<T extends { records: unknown[] }>(data: T, key: string): T {
  const records = data.records.filter(record => (record as { id?: unknown }).id === key);
  if (!records.length) throw new Error('That one is no longer there, so nothing was downloaded.');
  return { ...data, records };
}

/** `check-ins.json` for one run becomes `check-ins-2026-12-24.2.json`. */
export const runFile = (file: string, key: string): string => file.replace(/\.json$/, `-${key}.json`);

/** Where a delete goes. No day means every check-in, so an empty one is refused: it must never turn into that. */
export function deletePath(day?: string, base = '/api/checkins'): string {
  if (day === undefined) return base;
  if (!day.trim()) throw new Error('That check-in has no date, so nothing was deleted.');
  return `${base}/${encodeURIComponent(day)}`;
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

export const speaker = (from: string): string => (from === 'sonic' ? 'Sonic' : from === 'muse' ? 'Muse' : 'Home Sonnet');

const capital = (name: string): string => name.charAt(0).toUpperCase() + name.slice(1);

export function outcomeLine(item: CheckinItem, peer = 'home Sonnet'): string {
  const Peer = capital(peer);
  if (item.status === 'proposed') return 'Sonic is deciding.';
  if (item.status === 'queued') return `Waiting for ${peer}.`;
  if (item.status === 'awaiting_reply') return `${Peer} is replying.`;
  if (item.status === 'skipped') {
    if (item.end_reason === 'declined') return item.peer_offered ? 'Neither chose to start.' : 'Sonic chose not to.';
    if (item.end_reason === 'budget') return 'Skipped: Sonic was in low-power mode.';
    return `${Peer} was not there, so Sonic was not asked.`;
  }
  if (item.status === 'completed') {
    const count = item.messages.length;
    const tail = item.end_reason === 'cap' ? ', the most allowed' : item.end_reason === 'budget' ? ', cut short by low-power mode' : '';
    const started = item.opened_by && item.opened_by !== 'sonic' ? `, started by ${peer}` : '';
    return `${count} ${count === 1 ? 'message' : 'messages'}${started}${tail}.`;
  }
  if (item.status === 'expired') return item.end_reason === 'provider_unavailable' ? `${Peer} never picked it up.` : 'No reply came in time.';
  if (item.status === 'cancelled') return 'Stopped.';
  return 'It did not work: something failed.';
}

/** How one thread of the shared channel stands. */
export function channelLine(item: CheckinItem): string {
  if (item.status === 'open') return item.waiting_on ? `Waiting for ${speaker(item.waiting_on)}.` : 'Under way.';
  if (item.status === 'skipped') {
    if (item.end_reason === 'nobody_started') return 'Nobody chose to start.';
    if (item.end_reason === 'budget') return 'Skipped: Sonic was in low-power mode.';
    return 'Muse or home Sonnet was not there, so nobody was asked.';
  }
  if (item.status === 'completed') {
    const count = item.messages.length;
    const tail = item.end_reason === 'cap' ? ', the most allowed' : item.end_reason === 'budget' ? ', cut short by low-power mode' : '';
    return `${count} ${count === 1 ? 'message' : 'messages'}${tail}.`;
  }
  if (item.status === 'cancelled') return 'Stopped.';
  return 'It did not work: something failed.';
}

/** The turns that ended without a message, and any goodbye, one line each, so that silence always has its reason on the page. */
export const quietTurns = (item: CheckinItem): string[] => (item.turns ?? []).filter(turn => turn.outcome !== 'wrote' || turn.left).map(turn => {
  const who = speaker(turn.who);
  if (turn.outcome === 'passed') return turn.reason ? `${who} passed: ${turn.reason}` : `${who} passed.`;
  if (turn.outcome === 'expired') return `${who} did not answer in time.`;
  if (turn.left) return turn.reason ? `${who} said goodbye: ${turn.reason}` : `${who} said goodbye.`;
  if (turn.outcome === 'unreachable') return turn.reason ? `${who}'s turn was not sent: ${turn.reason}` : `${who} could not be reached.`;
  return `${who}'s turn failed.`;
});

/** Who a message was for: said only when it was one of the two others. */
export const addressedTo = (message: CheckinMessage): string => (message.to?.length === 1 ? ` to ${speaker(message.to[0])}` : '');

/** The reason either side gave for stopping or passing, when it gave one. */
export const reasonLine = (item: CheckinItem, peer = 'Muse'): string =>
  [item.pass_reason ? `Sonic's reason: ${item.pass_reason}` : '', item.peer_pass_reason ? `${capital(peer)}'s reason: ${item.peer_pass_reason}` : ''].filter(Boolean).join(' ');

/** One entry of the shared ledger (backend/utils/shared_ledger.py `listing`). */
export interface LedgerReply { who: string; stance: 'agree' | 'disagree'; reason: string }
export interface LedgerEntry { number: number; author: string; text: string; at: string; state: string; replaces?: number | null; replaced_by?: number | null; replies: LedgerReply[] }
export interface LedgerPage { available: boolean; entries?: LedgerEntry[] }

const LEDGER_STATES: Record<string, string> = {
  shown: 'On their list', dropped: 'Off their list: nobody has answered it lately, or newer ones took its place', replaced: 'Replaced', withdrawn: 'Withdrawn by its author', hidden: 'Hidden by you',
  removed: 'Removed with the conversation it came from',
};

export function ledgerState(entry: LedgerEntry): string {
  if (entry.state === 'replaced' && entry.replaced_by) return `Replaced by #${entry.replaced_by}`;
  return LEDGER_STATES[entry.state] ?? entry.state;
}

export function ledgerHeading(entry: LedgerEntry): string {
  return `#${entry.number} ${speaker(entry.author)}, ${entry.at.slice(0, 10)}${entry.replaces ? ` (replaces #${entry.replaces})` : ''}`;
}

export function ledgerReplyLine(reply: LedgerReply): string {
  return `${speaker(reply.who)} ${reply.stance === 'agree' ? 'agreed' : 'disagreed'}${reply.reason ? `: ${reply.reason}` : '.'}`;
}

/** Whether there is anything left to hide or put back: a removed entry has no words. */
export const canHide = (entry: LedgerEntry): boolean => entry.state !== 'removed';
