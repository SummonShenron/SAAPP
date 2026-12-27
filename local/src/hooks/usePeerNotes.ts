import { useEffect, useState } from 'react';
import { getPeerNotes } from '../api';
import type { PeerNote } from '../components/peerNotes';

const POLL_MS = 30_000;
const NONE: PeerNote[] = [];

/** The messages other agents passed to Sonic that this chat shows. Asked again when the chat gets a message, when the tab comes back, and every half minute for someone who has an agent connected. */
export function usePeerNotes(sessionId: string, enabled: boolean, messageCount: number): PeerNote[] {
  const [held, setHeld] = useState<{ sessionId: string; notes: PeerNote[] }>({ sessionId: '', notes: NONE });

  useEffect(() => {
    if (!enabled || !sessionId) return;
    let cancelled = false;
    let timer: number | undefined;
    const ask = async () => {
      if (document.visibilityState === 'hidden') return;
      try {
        const found = await getPeerNotes(sessionId);
        if (cancelled) return;
        const ids = found.notes.map(note => note.id).join();
        // The same notes again keep the same list, so the messages are not drawn again for nothing.
        setHeld(prev => (prev.sessionId === sessionId && prev.notes.map(note => note.id).join() === ids ? prev : { sessionId, notes: found.notes }));
        if (found.watch && timer === undefined) timer = window.setInterval(ask, POLL_MS);
      } catch { /* the next time asks again */ }
    };
    void ask();
    document.addEventListener('visibilitychange', ask);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', ask);
    };
  }, [sessionId, enabled, messageCount]);

  return enabled && held.sessionId === sessionId ? held.notes : NONE;
}
