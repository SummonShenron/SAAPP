import { useEffect, useRef } from 'react';
import { requestConversationOpening, requestDueReminder, type OpeningMessage, type ReminderMessage } from '../api';
import { LOOK_EVERY_MS, REMINDER_EVERY_MS, watchForFollowUp } from '../components/followUpCheck';

/** Asks again when the tab comes back and every few minutes while it shows. Opening the conversation asks too (Chat.tsx).
 * A reminder is asked after every half minute, hidden tab or not, so it is there at its time. */
export function useFollowUpCheck(sessionId: string, enabled: boolean, busy: () => boolean, arrived: (message: OpeningMessage | ReminderMessage) => void): void {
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
    const reminders = watchForFollowUp<ReminderMessage>({
      ask: signal => requestDueReminder(sessionId, signal),
      hidden: () => false,
      busy: () => latest.current.busy(),
      arrived: message => latest.current.arrived(message),
    });
    const remind = () => { void reminders.look(); };
    const reminderTimer = window.setInterval(remind, REMINDER_EVERY_MS);
    const look = () => { void watch.look(); remind(); };
    const timer = window.setInterval(() => { void watch.look(); }, LOOK_EVERY_MS);
    document.addEventListener('visibilitychange', look);
    return () => {
      watch.end();
      reminders.end();
      window.clearInterval(timer);
      window.clearInterval(reminderTimer);
      document.removeEventListener('visibilitychange', look);
    };
  }, [sessionId, enabled]);
}
