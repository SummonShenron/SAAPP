/** The words behind home Sonnet's second look on a change card (components/SonnetSecondLook.tsx; backend/services/sonnet_consult.py `open_look`, docs/sonic-sonnet-link-plan.md). Pure, so it is tested without a browser. */

export const LOOK_POLL_MS = 5_000;
/** How long the card keeps asking. The server drops a look nobody picked up after 90 s, and the home worker gives one 75 s. */
export const LOOK_GIVE_UP_MS = 4 * 60_000;

export type Look = { state: 'waiting' } | { state: 'done'; text: string } | { state: 'none' };

export const LOOK_WAITING = 'Reading the change...';
export const LOOK_NONE = 'No second look this time: home Sonnet did not answer.';

/** What the thread says so far: home Sonnet's words once it has said them; still waiting while the thread is open; otherwise there is none. */
export function lookOf(response: unknown): Look {
  const thread = response as { status?: unknown; messages?: unknown } | null;
  const messages = Array.isArray(thread?.messages) ? (thread!.messages as Array<{ from?: unknown; text?: unknown } | null>) : [];
  const said = messages.find(message => message?.from === 'sonnet' && typeof message.text === 'string' && message.text.trim());
  if (said) return { state: 'done', text: String(said.text).trim() };
  return thread?.status === 'waiting' || thread?.status === 'working' ? { state: 'waiting' } : { state: 'none' };
}
