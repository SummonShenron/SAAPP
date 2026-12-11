// The Background tasks card's plain logic (components/SessionColumn.tsx, hooks/useBackgroundTasks.ts): what is running because Sonic or the person started it, and how each row is stopped.
import type { BackgroundTasks, BrowserPaneState } from '../api';
import { idleText, shownAddress } from './browserPaneLogic.ts';

/** What stopping a row calls: a preview server on a runner, a running check or command, or the Browser pane. */
export type TaskTarget =
  | { kind: 'server'; runnerId: string; projectId: string; name: string }
  | { kind: 'command'; jobId: string }
  | { kind: 'browser' };

export interface TaskRow {
  id: string;
  kind: TaskTarget['kind'] | 'waiting';
  title: string;
  detail: string;
  /** The button's words: Stop for a process, Close for the browser. */
  stopLabel: string;
  /** True when the row is something worth a second look (a server other computers can reach, a runner that stopped answering). */
  warn: boolean;
  target: TaskTarget;
}

/** Everything running, servers first, then commands, then the cards still waiting for a Run, then the browser. `stopping` holds the ids of rows the person already pressed Stop on. */
export function taskRows(tasks: BackgroundTasks | null | undefined, pane: BrowserPaneState | null | undefined, stopping: ReadonlySet<string> = new Set()): TaskRow[] {
  const rows: TaskRow[] = [];
  for (const s of tasks?.servers ?? []) {
    const id = `server:${s.runner_id}:${s.project_id}:${s.name}`;
    const notes = [s.project_name, s.runner_name];
    if (s.exposed) notes.push('other computers on your network can reach it');
    if (!s.connected) notes.push('its runner is not answering');
    rows.push({ id, kind: 'server', title: `${s.name} on port ${s.port}`, detail: stopping.has(id) ? 'Stopping...' : notes.filter(Boolean).join(' · '), stopLabel: 'Stop', warn: s.exposed || !s.connected,
      target: { kind: 'server', runnerId: s.runner_id, projectId: s.project_id, name: s.name } });
  }
  for (const c of tasks?.commands ?? []) {
    const id = `command:${c.job_id}`;
    rows.push({ id, kind: 'command', title: c.label, detail: stopping.has(id) || c.cancelling ? 'Stopping...' : [c.project_name, 'running now'].filter(Boolean).join(' · '), stopLabel: 'Stop', warn: false,
      target: { kind: 'command', jobId: c.job_id } });
  }
  for (const w of tasks?.waiting ?? []) {
    const id = `waiting:${w.job_id}`;
    rows.push({ id, kind: 'waiting', title: w.label, detail: stopping.has(id) ? 'Cancelling...' : [w.project_name, 'waiting for your Run in the chat'].filter(Boolean).join(' · '), stopLabel: 'Cancel', warn: true,
      target: { kind: 'command', jobId: w.job_id } });
  }
  if (pane?.open) {
    rows.push({ id: 'browser', kind: 'browser', title: 'Browser', detail: stopping.has('browser') ? 'Closing...' : [shownAddress(pane.address) || 'a blank page', idleText(pane.seconds_left)].filter(Boolean).join(' · '), stopLabel: 'Close', warn: false,
      target: { kind: 'browser' } });
  }
  return rows;
}

/** The card's one-line summary when it is folded. */
export function backgroundSummary(rows: readonly TaskRow[]): string {
  const waiting = rows.filter(r => r.kind === 'waiting').length;
  const running = rows.length - waiting;
  if (rows.length === 0) return 'none running';
  return [running > 0 ? `${running} running` : '', waiting > 0 ? `${waiting} waiting for you` : ''].filter(Boolean).join(', ');
}

export const BACKGROUND_EMPTY = 'Nothing is running that Sonic or you started. A server Sonic starts for a preview, a check or command that is running, and the Browser all show up here.';

/** Whether the card is drawn at all: only for an account that can start these (a runner of theirs, or the Browser). */
export function backgroundCardShown(runnerEnabled: boolean, paneAvailable: boolean): boolean {
  return runnerEnabled || paneAvailable;
}
