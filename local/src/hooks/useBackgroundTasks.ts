import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type BackgroundTasks, type BrowserPaneState } from '../api';
import { taskRows, type TaskRow } from '../components/backgroundTasksLogic';

const POLL_MS = 10_000;
/** How long a row says "Stopping..." after Stop was pressed, if it is still listed (a runner takes a few seconds to end a server). */
const STOPPING_MS = 20_000;

/**
 * The Background tasks card's data (components/SessionColumn.tsx): the preview servers and running commands on the person's computers, and their Browser pane, refreshed every ten seconds while
 * the column is on screen and again whenever `refreshKey` changes (the page passes whether a reply is being written, so the list is read as soon as Sonic has finished a turn that started
 * something). Stop and Close call the existing endpoints; nothing here starts anything.
 */
export function useBackgroundTasks(enabled: boolean, runnerEnabled: boolean, paneAvailable: boolean, refreshKey: unknown) {
  const [tasks, setTasks] = useState<BackgroundTasks | null>(null);
  const [pane, setPane] = useState<BrowserPaneState | null>(null);
  const [stopping, setStopping] = useState<ReadonlySet<string>>(new Set());
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);

  const refresh = useCallback(async () => {
    const [list, browser] = await Promise.allSettled([
      runnerEnabled ? api.getBackgroundTasks() : Promise.resolve(null),
      paneAvailable ? api.getBrowserPane() : Promise.resolve(null),
    ]);
    if (!live.current) return;
    if (list.status === 'fulfilled') setTasks(list.value);
    if (browser.status === 'fulfilled') setPane(browser.value);
    setError(list.status === 'rejected' || browser.status === 'rejected' ? 'Could not check what is running. Showing what was seen last.' : '');
  }, [runnerEnabled, paneAvailable]);

  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') void refresh(); }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [enabled, refresh, refreshKey]);

  const rows: TaskRow[] = taskRows(tasks, pane, stopping);

  const stop = useCallback(async (row: TaskRow) => {
    setError('');
    setStopping(prev => new Set(prev).add(row.id));
    window.setTimeout(() => { if (live.current) setStopping(prev => { const next = new Set(prev); next.delete(row.id); return next; }); }, STOPPING_MS);
    try {
      const target = row.target;
      if (target.kind === 'server') await api.stopRunnerServer(target.runnerId, target.projectId, target.name);
      else if (target.kind === 'command') await api.cancelRunnerJob(target.jobId);
      else await api.closeBrowserPane();
    } catch (problem) {
      if (live.current) {
        setError((problem as Error).message || 'That could not be stopped.');
        setStopping(prev => { const next = new Set(prev); next.delete(row.id); return next; });
      }
    }
    await refresh();
    window.setTimeout(() => { if (live.current) void refresh(); }, 3000);
  }, [refresh]);

  const stopAll = useCallback(async () => {
    setBusy(true);
    try {
      for (const row of taskRows(tasks, pane)) await stop(row);
    } finally {
      if (live.current) setBusy(false);
    }
  }, [tasks, pane, stop]);

  return { rows, error, busy, stop, stopAll };
}
