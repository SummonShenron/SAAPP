/** Which of the person's sent messages may be edited, and how the server is told which one (POST /api/chat/rewind: backend/utils/conversation_edit.py). Pure.
 *
 * The page does not know saved positions, so a message is named by how many of the person's own messages come after it ("from the end", 0 = their last) plus its words; the server refuses to cut
 * when the saved message there does not carry those words. This module only offers Edit where that count can be trusted.
 */
export const MAX_EDIT_BACK = 5;      // only the last few of their messages can be edited

export interface EditCandidate {
  id: string;
  sender: string;
  steer?: string;
  failure?: unknown;
  images?: unknown[];
  hadFiles?: boolean;
}

/** {message id: its from_end} for the messages that may be edited. Not offered on: a message that carried a file or photo (the edit would drop it silently), a steering message, and anything at or
 * before a failed turn or a steering message that was not taken in (what was saved there cannot be told from here, so the count could be off). */
export function editableBack(messages: EditCandidate[]): Map<string, number> {
  const offered = new Map<string, number>();
  let fromEnd = 0;
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message.failure) break;
    if (message.sender !== 'user') continue;
    if (message.steer && message.steer !== 'applied') break;
    if (fromEnd > MAX_EDIT_BACK) break;
    if (!message.steer && !(message.images && message.images.length) && !message.hadFiles) offered.set(message.id, fromEnd);
    fromEnd += 1;
  }
  return offered;
}

/** The message list after an edit: everything before the edited message (it, and all after it, are what the server cut). Unchanged when the id is not in the list. */
export function keepBefore<T extends { id: string }>(messages: T[], id: string): T[] {
  const at = messages.findIndex(message => message.id === id);
  return at < 0 ? messages : messages.slice(0, at);
}

/** Whether an edited text can be sent: something is written and it differs from the original (spacing aside). */
export function canSaveEdit(original: string, draft: string): boolean {
  const norm = (text: string) => text.replace(/\s+/g, ' ').trim();
  return norm(draft).length > 0 && norm(draft) !== norm(original);
}
