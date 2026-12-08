/** Which of Sonic's replies may be branched into a new conversation, and how the server is told which one (POST /api/chat/fork: backend/utils/conversation_fork.py). Pure.
 *
 * The page does not know saved positions, so a reply is named by how many of Sonic's replies come after it ("from the end", 0 = its last) plus how it begins; the server refuses to copy when the
 * saved reply there does not begin the same way. Only replies the server really saved are counted: a failure notice or a "still working" line is drawn by this page and is not in the saved conversation.
 */
export const MAX_BRANCH_BACK = 999;      // the server's limit on how far back a reply can be named

export interface BranchCandidate {
  id: string;
  sender: string;
  text: string;
  streaming?: boolean;
  failure?: unknown;
}

/** {reply id: its from_end} for the replies that may be branched from. `isPageOnly` says which of the page's own replies were never saved (they are not counted). */
export function branchableBack(messages: BranchCandidate[], isPageOnly: (message: BranchCandidate) => boolean): Map<string, number> {
  const offered = new Map<string, number>();
  let fromEnd = 0;
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message.sender !== 'ai' || message.failure || isPageOnly(message)) continue;
    if (fromEnd > MAX_BRANCH_BACK) break;
    if (message.text.trim() && !message.streaming) offered.set(message.id, fromEnd);
    fromEnd += 1;
  }
  return offered;
}
