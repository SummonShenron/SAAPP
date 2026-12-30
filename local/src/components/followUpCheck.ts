/** Looking again, while the chat page is open, for something Sonic has to ask about a plan whose time has passed (backend/utils/follow_ups.py). */

export const LOOK_EVERY_MS = 5 * 60_000;

export interface FollowUpWatch<T> {
  ask: () => Promise<{ message: T | null }>;
  /** Not looked for while the tab is hidden (nothing would be seen) or a reply is being written. */
  hidden: () => boolean;
  busy: () => boolean;
  arrived: (message: T) => void;
}

export function watchForFollowUp<T>(watch: FollowUpWatch<T>) {
  let asking = false;
  let over = false;
  return {
    async look(): Promise<void> {
      if (over || asking || watch.hidden() || watch.busy()) return;
      asking = true;
      try {
        const { message } = await watch.ask();
        if (message && !over) watch.arrived(message);
      } catch {
        /* nothing to say is the usual outcome, and a failed look is tried again later */
      } finally {
        asking = false;
      }
    },
    end(): void {
      over = true;
    },
  };
}
