import { useEffect, useRef, useState } from 'react';
import { requestConversationOpening, requestDueReminder, type OpeningMessage, type ReminderMessage } from '../api';
import { LOOK_EVERY_MS, REMINDER_EVERY_MS, unshown, watchForFollowUp } from '../components/followUpCheck';

/** Asks again when the tab comes back and every few minutes while it shows. Opening the conversation asks too (Chat.tsx).
 * A reminder is asked after every half minute, hidden tab or not, and at its own time when the server says one is about due.
 * True while the reminder that is due now is being written. */
export function useFollowUpCheck(sessionId: string, enabled: boolean, busy: () => boolean, arrived: (message: OpeningMessage) => void, reminded: (message: ReminderMessage) => void): boolean {
  const latest = useRef({ busy, arrived, reminded });
  useEffect(() => { latest.current = { busy, arrived, reminded }; });
  const [writing, setWriting] = useState(false);

  useEffect(() => {
    if (!enabled || !sessionId) return;
    const watch = watchForFollowUp<OpeningMessage>({
      ask: signal => requestConversationOpening(sessionId, true, signal),
      hidden: () => document.visibilityState === 'hidden',
      busy: () => latest.current.busy(),
      arrived: message => latest.current.arrived(message),
    });
    const seen = new Set<string>();
    let soon: number | undefined;
    let dueNow = false;          // this look was set for a reminder's own time, so what is being waited on is Sonic writing it
    const reminders = watchForFollowUp<ReminderMessage[]>({
      ask: async signal => {
        const due = dueNow;
        dueNow = false;
        if (due) setWriting(true);
        try {
          const answer = await requestDueReminder(sessionId, document.visibilityState === 'hidden', signal);
          window.clearTimeout(soon);
          if (typeof answer.next_in === 'number') soon = window.setTimeout(() => { dueNow = document.visibilityState !== 'hidden'; remind(); }, answer.next_in * 1000 + 500);
          const fresh = unshown(seen, answer.message, answer.recent);
          return { message: fresh.length ? fresh : null };
        } finally {
          if (due) setWriting(false);
        }
      },
      hidden: () => false,
      busy: () => latest.current.busy(),
      arrived: messages => messages.forEach(message => latest.current.reminded(message)),
    });
    const remind = () => { void reminders.look(); };
    remind();
    const reminderTimer = window.setInterval(remind, REMINDER_EVERY_MS);
    const look = () => { void watch.look(); remind(); };
    const timer = window.setInterval(() => { void watch.look(); }, LOOK_EVERY_MS);
    document.addEventListener('visibilitychange', look);
    return () => {
      watch.end();
      reminders.end();
      setWriting(false);
      window.clearInterval(timer);
      window.clearInterval(reminderTimer);
      window.clearTimeout(soon);
      document.removeEventListener('visibilitychange', look);
    };
  }, [sessionId, enabled]);
  return writing;
}
