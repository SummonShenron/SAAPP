// Whether the running turn is waiting for the person to answer a card (Apply or Decline on a change, Run on a check, a pick on a question), and what they just answered. The chat page says when a turn starts and
// stops waiting, the cards say what was pressed, and Mini Patchy watches: he checks his watch while it waits (patchyWatch.ts) and hops when they say yes. No React in here, so it can be tested (patchyWatch.test.mjs).

/** What they just said: 'approved' (Apply, Run) or 'noted' (Decline, Cancel, a pick). */
export type CardAnswer = 'approved' | 'noted';

export interface TurnWaiting {
  /** The card the turn is waiting on; null when it is waiting on nothing. */
  cardId: string | null;
  /** Counts that only go up, for Patchy's reactions: how often they said yes, and how often they answered anything else. */
  approved: number;
  noted: number;
}

let state: TurnWaiting = { cardId: null, approved: 0, noted: 0 };
/** A card the page is applying by itself (the person's approval level): it is waited on until it lands, but nobody pressed anything, so there is nothing to react to. */
let quietCard: string | null = null;
const listeners = new Set<() => void>();

function update(next: TurnWaiting): void {
  state = next;
  listeners.forEach(listener => listener());
}

export function readTurnWaiting(): TurnWaiting { return state; }

export function subscribeTurnWaiting(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** The turn is now waiting on this card. */
export function turnAsked(cardId: string, quiet = false): void {
  if (!cardId) return;
  quietCard = quiet ? cardId : null;
  update({ ...state, cardId });
}

/** A card was answered, or turned out to need no answer any more (`answer` null: it expired, or was settled somewhere else). Only the card the turn waits on counts: an old one pressed later says nothing about this turn. */
export function theyAnswered(cardId: string, answer: CardAnswer | null): void {
  if (!cardId || state.cardId !== cardId) return;
  const reaction = quietCard === cardId ? null : answer;
  update({ cardId: null, approved: state.approved + (reaction === 'approved' ? 1 : 0), noted: state.noted + (reaction === 'noted' ? 1 : 0) });
}

/** The turn is no longer waiting, whatever happened to the card: words are arriving, a message was typed into it, or it ended. */
export function turnMovedOn(): void {
  if (state.cardId !== null) update({ ...state, cardId: null });
}
