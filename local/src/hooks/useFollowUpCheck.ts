import { useEffect, useRef, useState } from 'react';
import { requestConversationOpening, requestDueReminder, type OpeningMessage, type ReminderMessage } from '../api';
import { LOOK_EVERY_MS, REMINDER_EVERY_MS, dueClock, postedIn, soonClock, watchForFollowUp } from '../components/followUpCheck';

/** Asks again when the tab comes back and every few minutes while it shows. Opening the conversation asks too (Chat.tsx).
 * A reminder is asked after every half minute, hidden tab or not, and at its own time when the server says one is about due.
 * The same look brings the reply for a run in the background, and comes round sooner while one is going.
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
    const clock = dueClock(() => remind());
    const soon = soonClock(() => remind());
    const reminders = watchForFollowUp<ReminderMessage[]>({
      ask: async signal => {
        const due = clock.take() && document.visibilityState !== 'hidden';          // what is then waited on is Sonic writing it
        if (due) setWriting(true);
        try {
          const answer = await requestDueReminder(sessionId, document.visibilityState === 'hidden', signal);
          clock.expect(answer.next_in);
          soon.expect(answer.running);
          const posted = postedIn(answer);          // the page skips what its chat already shows
          return { message: posted.length ? posted : null };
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
      clock.end();
      soon.end();
      document.removeEventListener('visibilitychange', look);
    };
  }, [sessionId, enabled]);
  return writing;
}
