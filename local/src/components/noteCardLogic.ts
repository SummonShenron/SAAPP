/**
 * The logic of the note card (components/NoteCard.tsx): what Sonic's save_note tool put in the person's notes (backend/services/sonic_folder_tools.py), shown under its reply with Undo.
 * Pure, so it can be tested without a page. The server says what was saved; this only refuses what could not be drawn and words what happened.
 */
export type NoteMode = 'created' | 'added' | 'replaced';

export interface NoteCardData {
  note_id: string;
  /** The revision this save made: Undo takes back exactly it, and does nothing if the note has changed since. */
  rev: number;
  title: string;
  /** What this save put there (cut by the server when very long). */
  text: string;
  mode: NoteMode;
  /** A later save in the same reply changed this note again, so this card can no longer take its own change back. */
  superseded?: boolean;
}

/** What the server answers to Undo (backend/utils/sonic_folder.py undo_note). */
export type UndoStatus = 'removed' | 'restored' | 'changed' | 'missing';

const MODES: readonly NoteMode[] = ['created', 'added', 'replaced'];

/** The card from a `note_card` event, or null when it cannot be drawn (no id, no title, no revision, no text). */
export function parseNoteCard(payload: unknown): NoteCardData | null {
  if (!payload || typeof payload !== 'object') return null;
  const raw = payload as Record<string, unknown>;
  const id = typeof raw.note_id === 'string' ? raw.note_id : '';
  const title = typeof raw.title === 'string' ? raw.title.trim() : '';
  const text = typeof raw.text === 'string' ? raw.text : '';
  const rev = typeof raw.rev === 'number' && Number.isInteger(raw.rev) && raw.rev > 0 ? raw.rev : 0;
  const mode = MODES.find(m => m === raw.mode);
  if (!id || !title || !text.trim() || !rev || !mode) return null;
  return { note_id: id, rev, title, text, mode };
}

/** A reply's note cards with one more: an earlier card for the same note is marked superseded. Pure. */
export function withNoteCard(cards: readonly NoteCardData[] | undefined, card: NoteCardData): NoteCardData[] {
  return [...(cards ?? []).map(c => (c.note_id === card.note_id ? { ...c, superseded: true } : c)), card];
}

export function noteHeading(mode: NoteMode): string {
  if (mode === 'added') return 'Added to your note';
  if (mode === 'replaced') return 'Rewrote your note';
  return 'Saved to your notes';
}

/** The line shown once Undo is answered. */
export function undoLine(status: UndoStatus): string {
  if (status === 'removed') return 'Undone. The note was removed.';
  if (status === 'restored') return 'Undone. The note is as it was before.';
  if (status === 'changed') return 'The note has changed since, so nothing was undone. You can edit it in your notes.';
  return 'That note is no longer there.';
}
