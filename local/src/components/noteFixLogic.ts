/**
 * The logic of the card shown when someone disputes what Sonic said about them (components/NoteFixCard.tsx): the saved items that may be where it came from (backend/utils/note_fix.py).
 * Pure, so it can be tested without a page.
 */
export interface NoteFixItem {
  /** "note": a note from a past conversation. "fact": a saved memory. Each is deleted through its own endpoint. */
  kind: 'note' | 'fact';
  id: string;
  text: string;
  /** "about 4 days ago" for a note with a usable time. */
  when: string;
}

/** The items from a `note_fix` event, or null when there is nothing that can be drawn. */
export function parseNoteFix(payload: unknown): NoteFixItem[] | null {
  if (!payload || typeof payload !== 'object') return null;
  const raw = (payload as Record<string, unknown>).items;
  if (!Array.isArray(raw)) return null;
  const items: NoteFixItem[] = [];
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue;
    const { kind, id, text, when } = entry as Record<string, unknown>;
    if ((kind !== 'note' && kind !== 'fact') || typeof id !== 'string' || !id || typeof text !== 'string' || !text.trim()) continue;
    items.push({ kind, id, text: text.trim(), when: typeof when === 'string' ? when : '' });
  }
  return items.length ? items : null;
}

/** The line under an item's text. */
export function sourceLabel(item: NoteFixItem): string {
  const source = item.kind === 'fact' ? 'Saved memory' : 'Conversation note';
  return item.when ? `${source}, ${item.when}` : source;
}
