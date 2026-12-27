// What home Sonnet or Muse passed to Sonic, placed in the chat it belongs to (backend/utils/peer_asks.py). These are not messages of the chat: they are drawn between them and never join the list, so
// nothing that counts or reads messages (approving, editing, branching) sees them.

export interface PeerNote { id: string; peer: string; name: string; text: string; reply: string; at: string }

export interface PlacedNotes { top: PeerNote[]; after: Map<string, PeerNote[]> }

/** Each note goes after the last message sent before it. One older than every message shown goes on top, unless earlier messages are still to be loaded: then it is theirs. */
export function placePeerNotes(shown: ReadonlyArray<{ id: string; sentAt?: string }>, notes: ReadonlyArray<PeerNote>, hasEarlier: boolean): PlacedNotes {
  const placed: PlacedNotes = { top: [], after: new Map() };
  // A message with no time (saved before times were kept) counts as no later than the one before it, and the first ones as older than any note.
  let last = -Infinity;
  const timed = shown.map(message => {
    const own = message.sentAt ? Date.parse(message.sentAt) : NaN;
    if (!Number.isNaN(own)) last = own;
    return { id: message.id, at: last };
  });
  for (const note of notes) {
    const at = Date.parse(note.at);
    let anchor = -1;
    timed.forEach((message, index) => { if (message.at <= at) anchor = index; });
    if (anchor < 0) {
      if (!hasEarlier) placed.top.push(note);
      continue;
    }
    const id = timed[anchor].id;
    placed.after.set(id, [...(placed.after.get(id) ?? []), note]);
  }
  return placed;
}
