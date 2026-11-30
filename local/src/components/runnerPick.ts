// The computer the person picked for checks (the Connection panel's "Runner for checks"), remembered in this browser. Everything that talks to a runner reads it from here: the panel, the Terminal, the
// add-folder button and each chat message. null means no choice, and the server picks as it always has (backend/utils/runner_jobs.py connected_runner). Kept apart from React so it can be tested.

export const RUNNER_PICK_KEY = 'saapp.runner.pick';

const listeners = new Set<() => void>();
// The choice when this browser will not store it (private mode, storage full): it then lasts until the page is reloaded.
let unsaved: { value: string | null } | null = null;

export function readRunnerPick(): string | null {
  if (unsaved) return unsaved.value;
  try {
    return localStorage.getItem(RUNNER_PICK_KEY) || null;
  } catch {
    return null;
  }
}

/** Saves the choice (null or '' clears it) and tells everything that shows it. */
export function saveRunnerPick(id: string | null): void {
  const value = id || null;
  try {
    if (value) localStorage.setItem(RUNNER_PICK_KEY, value);
    else localStorage.removeItem(RUNNER_PICK_KEY);
    unsaved = null;
  } catch {
    unsaved = { value };
  }
  listeners.forEach(listener => listener());
}

export function subscribeRunnerPick(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** The choice that counts. One naming a computer that is no longer in the list (removed, or another account's) counts as none, so it cannot silently switch every check off. Before the list has
 *  arrived (null) the stored choice stands. */
export function effectiveRunnerPick(runners: ReadonlyArray<{ id: string }> | null, stored: string | null): string | null {
  if (!stored) return null;
  return runners === null || runners.some(runner => runner.id === stored) ? stored : null;
}

/** The runners a status line speaks about: only the chosen one when there is a choice, otherwise all of them. */
export function runnersInUse<R extends { id: string }>(runners: R[] | null, pick: string | null): R[] | null {
  return runners === null || !pick ? runners : runners.filter(runner => runner.id === pick);
}
