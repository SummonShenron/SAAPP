import { useEffect, useRef } from 'react';
import { requestConversationOpening, type OpeningMessage } from '../api';
import { LOOK_EVERY_MS, watchForFollowUp } from '../components/followUpCheck';

/** Asks again when the tab comes back and every few minutes while it shows. Opening the conversation asks too (Chat.tsx). */
export function useFollowUpCheck(sessionId: string, enabled: boolean, busy: () => boolean, arrived: (message: OpeningMessage) => void): void {
  const latest = useRef({ busy, arrived });
  useEffect(() => { latest.current = { busy, arrived }; });

  useEffect(() => {
    if (!enabled || !sessionId) return;
    const watch = watchForFollowUp<OpeningMessage>({
      ask: signal => requestConversationOpening(sessionId, true, signal),
      hidden: () => document.visibilityState === 'hidden',
      busy: () => latest.current.busy(),
      arrived: message => latest.current.arrived(message),
    });
    const look = () => { void watch.look(); };
    const timer = window.setInterval(look, LOOK_EVERY_MS);
    document.addEventListener('visibilitychange', look);
    return () => {
      watch.end();
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', look);
    };
  }, [sessionId, enabled]);
}
