/**
 * The logic of the change card (components/ChangeCard.tsx): one change to the person's Google Calendar or a Google Doc, from Sonic's propose_calendar_change / propose_doc_change tools (backend/services/change_cards.py).
 * Pure, so it can be tested without a page. The server prepares the card against the real event or document and writes its words; this only refuses what could not be drawn and words what happened.
 */
/** What the card is about, as the server names it: create, update, delete for the calendar; create, append, replace, insert for documents. */
export type ChangeAction = string;

export interface ChangeCardRow {
  label: string;
  value: string;
}

export interface ChangeCardData {
  proposal_id: string;
  action: ChangeAction;
  /** The small heading above the title and the words on the button that applies the change, as the server wrote them. */
  heading: string;
  applyLabel: string;
  declineLabel: string;
  /** The event's or document's title: the new one for an add, the current one for a change or a delete. */
  title: string;
  rows: ChangeCardRow[];
  /** Who Google will email, or that nobody will be. Always shown. */
  notice: string;
  /** A delete: the button is drawn as the careful one. */
  destructive: boolean;
}

export type ChangeDecision = 'apply' | 'decline';

/** What the server answers to a press (backend/services/change_cards.py decide). */
export type ChangeStatus = 'applied' | 'declined' | 'failed' | 'expired' | 'invalid';

const ACTION_SHAPE = /^[a-z_]{1,30}$/;

/** The card from a `calendar_card` event, or null when it cannot be drawn (no id, no title, not a known action). Rows without a label or a value are dropped. */
export function parseChangeCard(payload: unknown): ChangeCardData | null {
  if (!payload || typeof payload !== 'object') return null;
  const raw = payload as Record<string, unknown>;
  const id = typeof raw.proposal_id === 'string' ? raw.proposal_id : '';
  const title = typeof raw.title === 'string' ? raw.title.trim() : '';
  const action = typeof raw.action === 'string' ? raw.action : '';
  if (!id || !title || !ACTION_SHAPE.test(action)) return null;
  const rows: ChangeCardRow[] = [];
  if (Array.isArray(raw.rows)) {
    for (const item of raw.rows) {
      if (!item || typeof item !== 'object') continue;
      const row = item as Record<string, unknown>;
      const label = typeof row.label === 'string' ? row.label.trim() : '';
      const value = typeof row.value === 'string' ? row.value.trim() : '';
      if (label && value) rows.push({ label, value });
    }
  }
  return {
    proposal_id: id,
    action,
    heading: typeof raw.heading === 'string' && raw.heading.trim() ? raw.heading.trim() : 'Change',
    applyLabel: typeof raw.apply_label === 'string' && raw.apply_label.trim() ? raw.apply_label.trim() : 'Apply',
    declineLabel: typeof raw.decline_label === 'string' && raw.decline_label.trim() ? raw.decline_label.trim().slice(0, 20) : 'Decline',
    title,
    rows,
    notice: typeof raw.notice === 'string' ? raw.notice.trim() : '',
    destructive: raw.destructive === true || action === 'delete',
  };
}

/** The line shown on the card once the press is answered. `message` is the server's own sentence (what happened, or why nothing did). */
export function outcomeLine(status: ChangeStatus, message: string, action?: string): string {
  if (action === 'send_request') return requestOutcomeLine(status, message);
  if (action === 'start_cloud_task') return cloudOutcomeLine(status, message);
  if (status === 'applied') return message ? `Done. ${message}` : 'Done.';
  if (status === 'declined') return action === 'watch_pr' ? "Okay, I won't watch it." : 'Declined. Nothing was changed.';
  if (status === 'failed') return message ? `Nothing was changed. ${message}` : 'Nothing was changed.';
  // A second press after a lost reply lands here too, and the first may have gone through: so it does not say nothing happened.
  if (status === 'expired') return 'This card is no longer waiting. If you had already pressed it, the change may have been made: check before asking again.';
  return 'That could not be sent.';
}

/** The same for starting a cloud task: a failed start may still have started, so the line says only what the server said. */
function cloudOutcomeLine(status: ChangeStatus, message: string): string {
  if (status === 'applied') return message || 'Started.';
  if (status === 'declined') return 'Declined. No task was started.';
  if (status === 'failed') return message || 'I could not tell whether it started. Look at claude.ai/code before asking again.';
  if (status === 'expired') return 'This card is no longer waiting. If you had already pressed Start, the task may be running: look at claude.ai/code before asking again.';
  return 'That could not be sent.';
}

/** The same for an API request (action `send_request`): a request that failed may still have reached the server, so the line does not claim that nothing happened. */
function requestOutcomeLine(status: ChangeStatus, message: string): string {
  if (status === 'applied') return message ? `Sent. ${message}` : 'Sent.';
  if (status === 'declined') return 'Declined. Nothing was sent.';
  if (status === 'failed') return message || 'The request could not be sent.';
  if (status === 'expired') return 'This card is no longer waiting. If you had already pressed it, the request may have been sent: check before asking again.';
  return 'That could not be sent.';
}

/** A reply's change cards with `card` among them. A second change is another card: the turn may still be waiting on the first. */
export function withChangeCard(cards: ChangeCardData[] | undefined, card: ChangeCardData): ChangeCardData[] {
  return [...(cards ?? []).filter(existing => existing.proposal_id !== card.proposal_id), card];
}
