// The Browser pane's plain logic (components/BrowserPane.tsx), kept apart so it can be tested without a browser.

/** How often the pane tells the server it is still on screen. */
export const PING_MS = 60_000;
/** Something done in the pane (or on the page around it) within this long counts as activity: only activity keeps the pane from closing when idle. */
export const ACTIVE_WINDOW_MS = 60_000;

/** Whether the person did something lately: a click or key on the page, or focus inside the pane's live view (where the page cannot see their clicks). */
export function isActive(lastInteraction: number, now: number, focusInPane: boolean): boolean {
  return focusInPane || now - lastInteraction < ACTIVE_WINDOW_MS;
}

/** The sentence shown when their last pane closed on its own, or '' when it did not. */
export function closedReasonText(reason: string | undefined): string {
  switch (reason) {
    case 'idle': return 'The browser closed after 10 minutes with nothing done in it. Any sign-in ended with it.';
    case 'time_limit': return 'The browser reached its time limit and closed. Any sign-in ended with it; open it again to carry on.';
    case 'ended': return 'The browser ended on its own. Open it again to carry on.';
    case 'server_stopped': return 'The browser closed because the server restarted. Open it again to carry on.';
    default: return '';
  }
}

/** "Closes in 9 min if idle", shown under the address bar, or when the session limit comes first, that it will close whatever is done; '' when not known. */
export function idleText(secondsLeft: number | undefined, endsBy?: string): string {
  if (secondsLeft == null || !Number.isFinite(secondsLeft)) return '';
  if (endsBy === 'time_limit') {
    const when = secondsLeft < 60 ? 'under a minute' : `${Math.floor(secondsLeft / 60)} min`;
    return `Session limit: closes in ${when}`;
  }
  if (secondsLeft < 60) return 'Closes in under a minute if nothing is done';
  return `Closes in ${Math.floor(secondsLeft / 60)} min if nothing is done`;
}

/** What the address bar shows for an address the server reported: without the https:// a person would not type. */
export function shownAddress(address: string | undefined): string {
  return (address || '').replace(/^https:\/\//, '');
}
