// The Held up / Didn't / Not sure buttons under an opener that delivered a letter to later (backend/utils/letters.py), as plain rules so they can be tested (letterReplyLogic.test.mjs).
// The person's tap is the record of whether Sonic's guess held up; Sonic's own opinion is never stored as the outcome.

export type LetterOutcome = 'held' | 'missed' | 'unsure';

/** A letter as the server describes it (GET /api/letters/{id}): only what the buttons need. */
export interface LetterInfo { id: string; kind?: string | null; status?: string | null; outcome?: string | null }

/** The buttons, in order, with the words on them. */
export const LETTER_OUTCOMES: ReadonlyArray<{ outcome: LetterOutcome; label: string }> = [
  { outcome: 'held', label: 'Held up' },
  { outcome: 'missed', label: "Didn't" },
  { outcome: 'unsure', label: 'Not sure' },
];

/** Whether the buttons are shown: a delivered guess with no answer yet (a question has nothing to hold up, and an answer is given once). Pure. */
export function canAnswerLetter(letter: LetterInfo | null | undefined): boolean {
  return !!letter && letter.kind === 'prediction' && letter.status === 'delivered' && !letter.outcome;
}

/** The line shown once it is answered. Pure. */
export function answeredLine(outcome: string | null | undefined): string {
  if (outcome === 'held') return 'You said it held up.';
  if (outcome === 'missed') return "You said it didn't.";
  if (outcome === 'unsure') return 'You said you are not sure.';
  return '';
}
