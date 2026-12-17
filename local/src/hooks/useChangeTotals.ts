import { useEffect } from 'react';
import { api } from '../api';
import { readChangeList, runRead, summaryText } from '../components/changesLogic';

const sleep = (ms: number) => new Promise<void>(resolve => window.setTimeout(resolve, ms));

/**
 * The "3 files, +120 −30" in the session column's Changes card, read WITHOUT opening the Changes panel (it used to appear only after "Show changes" had loaded the panel). It reads the project's list of
 * changes through the runner when there is a project, again each time `stamp` goes up (Sonic finished a reply, which may have changed files), and not while the panel is open (`paused`): the panel reads
 * the list itself and reports it. It reads the list only, never a file's lines. A read that fails or finds no repository leaves the totals as they were: this is a convenience, never an error to show.
 */
export function useChangeTotals(target: { runnerId: string; projectId: string } | null, stamp: number, paused: boolean, onText: (text: string) => void): void {
  const runnerId = target?.runnerId ?? '';
  const projectId = target?.projectId ?? '';
  useEffect(() => {
    if (!runnerId || !projectId || paused) return undefined;
    let live = true;
    void (async () => {
      try {
        const stopped = () => !live;                     // a newer read, the panel opening or another project: the job on the runner is cancelled, not polled to the end
        const { result } = await readChangeList(base => runRead({
          start: () => api.readBranchChanges(runnerId, projectId, { base }),
          get: api.getRunnerJob,
          cancel: api.cancelRunnerJob,
          sleep,
          stopped,
        }), stopped);
        if (live && result.ok) onText(summaryText(result.summary.files));
      } catch {
        /* the runner is busy or away: the totals stay as they were */
      }
    })();
    return () => { live = false; };
  }, [runnerId, projectId, stamp, paused, onText]);
}
