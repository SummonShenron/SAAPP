/**
 * The logic of the A/B card (components/AbPickCard.tsx): two replies to the same message, side by side, and a tap to say which reads better (backend/utils/ab_picks.py).
 * Pure, so it can be tested without a page. The server decides everything that matters (which turns, the order the two are shown in, what is kept); this only refuses what could not be drawn.
 */
export interface AbPickData {
  choice_id: string;
  question: string;
  /** The two replies in the order they are shown. The server shuffled them, and never says which one the person read as it streamed. */
  replies: [string, string];
}

/** What the page answers with: the position of a reply on the card (0 or 1), or one of these two. They match backend/utils/ab_picks.py (_POSITION). */
export const NEITHER = 2;
export const SKIP = 3;

/** The card from an `ab_pick` event, or null when it is not one that can be drawn (no id, or not two non-empty replies), or when the event takes a card away. */
export function parseAbPick(payload: unknown): AbPickData | null {
  if (!payload || typeof payload !== 'object') return null;
  const raw = payload as Record<string, unknown>;
  if (raw.closed === true) return null;
  const id = typeof raw.choice_id === 'string' ? raw.choice_id : '';
  if (!id || !Array.isArray(raw.replies) || raw.replies.length !== 2) return null;
  const [first, second] = raw.replies;
  if (typeof first !== 'string' || typeof second !== 'string' || !first.trim() || !second.trim()) return null;
  const question = typeof raw.question === 'string' && raw.question.trim() ? raw.question.trim() : 'Which reads better?';
  return { choice_id: id, question, replies: [first, second] };
}

/** The id of the card an `ab_pick` event takes away again (the turn stopped waiting for it), or null when the event is not that. */
export function closedAbPick(payload: unknown): string | null {
  if (!payload || typeof payload !== 'object') return null;
  const raw = payload as Record<string, unknown>;
  return raw.closed === true && typeof raw.choice_id === 'string' && raw.choice_id ? raw.choice_id : null;
}

/** What the card does with the server's reply to a tap: it was taken, or nobody is waiting any more (the turn ended or timed out). */
export function afterAnswer(status: 'recorded' | 'no_waiter' | 'invalid'): 'answered' | 'expired' {
  return status === 'recorded' ? 'answered' : 'expired';
}

/** The line shown on the card once it is answered. */
export function answerLine(index: number): string {
  if (index === 0) return 'Kept reply A.';
  if (index === 1) return 'Kept reply B.';
  if (index === NEITHER) return 'Neither. The reply you read first stays.';
  return 'Skipped. The reply you read first stays.';
}
