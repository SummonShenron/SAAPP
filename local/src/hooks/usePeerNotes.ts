import { useEffect, useState } from 'react';
import { getPeerNotes } from '../api';
import { watchNotes, type PeerNote } from '../components/peerNotes';

const POLL_MS = 30_000;
const NONE: PeerNote[] = [];

/** The messages other agents passed to Sonic that this chat shows. Asked again when the chat gets a message, when the tab comes back, and every half minute for someone who has an agent connected. */
export function usePeerNotes(sessionId: string, enabled: boolean, messageCount: number): PeerNote[] {
  const [held, setHeld] = useState<{ sessionId: string; notes: PeerNote[] }>({ sessionId: '', notes: NONE });

  useEffect(() => {
    if (!enabled || !sessionId) return;
    const hidden = () => document.visibilityState === 'hidden';
    const watch = watchNotes(() => getPeerNotes(sessionId), notes => {
      const ids = notes.map(note => note.id).join();
      // The same notes again keep the same list, so the messages are not drawn again for nothing.
      setHeld(prev => (prev.sessionId === sessionId && prev.notes.map(note => note.id).join() === ids ? prev : { sessionId, notes }));
    }, {
      start: run => window.setInterval(() => { if (!hidden()) run(); }, POLL_MS),
      stop: id => window.clearInterval(id),
    });
    const ask = () => { if (!hidden()) void watch.ask(); };
    ask();
    document.addEventListener('visibilitychange', ask);
    return () => {
      watch.end();
      document.removeEventListener('visibilitychange', ask);
    };
  }, [sessionId, enabled, messageCount]);

  return enabled && held.sessionId === sessionId ? held.notes : NONE;
}
