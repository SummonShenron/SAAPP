import { useEffect, useState, useSyncExternalStore } from 'react';
import { effectiveRunnerPick, readRunnerPick, saveRunnerPick, subscribeRunnerPick } from '../components/runnerPick';

/** The computer picked for checks (components/runnerPick.ts) as React state: [the choice that counts for this list, set it]. Every caller sees a change at once, and so does another open tab. */
export function useRunnerPick(runners: ReadonlyArray<{ id: string }> | null): [string | null, (id: string | null) => void] {
  const stored = useSyncExternalStore(subscribeRunnerPick, readRunnerPick, () => null);
  const [, setOtherTab] = useState(0);
  useEffect(() => {
    const changed = () => setOtherTab(count => count + 1);
    window.addEventListener('storage', changed);
    return () => window.removeEventListener('storage', changed);
  }, []);
  return [effectiveRunnerPick(runners, stored), saveRunnerPick];
}
