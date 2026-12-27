// The words and states of the session column (components/SessionColumn.tsx), kept apart from React so they can be tested. Nothing here reads anything but what the page already has.
import type { CodePlan, MemorySources, RunnerInfo } from '../api';

export type Tone = 'ok' | 'warn' | 'off';
export interface Line { tone: Tone; text: string; detail: string; }

/** How long ago, in a few words: "just now", "12s ago", "3 min ago", "2 h ago". "" when there is no time or it is not a time. */
export function lastSeenText(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return '';
  const seen = new Date(iso);
  if (Number.isNaN(seen.getTime())) return '';
  const seconds = Math.max(0, Math.round((now.getTime() - seen.getTime()) / 1000));
  if (seconds < 5) return 'just now';
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} d ago`;
}

/** The runner on the person's computer, as one line: connected (with its project and when it last answered), set up but not answering, or not set up. `null` runners means not asked yet. */
export function runnerLine(runners: RunnerInfo[] | null, now: Date = new Date()): Line {
  if (runners === null) return { tone: 'off', text: 'Checking the runner', detail: '' };
  if (runners.length === 0) return { tone: 'off', text: 'No runner set up', detail: 'The Connections page has the steps to run checks on your machine.' };
  const live = runners.find(r => r.connected);
  if (live) {
    const project = live.projects[0]?.name;
    const seen = lastSeenText(live.last_seen, now);
    return { tone: 'ok', text: 'Runner connected', detail: [project, seen].filter(Boolean).join(' · ') };
  }
  const seen = lastSeenText(runners[0].last_seen, now);
  return { tone: 'warn', text: 'Runner not answering', detail: seen ? `Last seen ${seen}` : 'Start it on your computer.' };
}

/** The link the "Start runner" button opens. The runner registers it with Windows when it installs its start-at-login entry (runner/src/saapp_runner/service.py), and what it runs is fixed: start the runner. */
export const RUNNER_START_LINK = 'saapp-runner://start';

/** The command that sets the runner up to start by itself, with the runner's own Python: the setup file installs the runner in `~/.saapp-runner/venv`, whose Scripts folder is not on the PATH, so a bare
 *  `saapp-runner install-service` does nothing there. One for PowerShell (the `&` and `$env:`) and one for Command Prompt. */
export const RUNNER_INSTALL_POWERSHELL = '& "$env:USERPROFILE\\.saapp-runner\\venv\\Scripts\\python.exe" -m saapp_runner install-service';
export const RUNNER_INSTALL_CMD = '"%USERPROFILE%\\.saapp-runner\\venv\\Scripts\\python.exe" -m saapp_runner install-service';

/** How long the button waits for the runner to connect after a press before it says it did not (the page asks every few seconds for this long: hooks/useRunnerPing.ts). */
export const RUNNER_START_WAIT_MS = 45_000;

export type RunnerStartPhase = 'idle' | 'starting' | 'failed';

/**
 * Where the "Start runner" button is. `attempt` is the last press: `seen` is when the runner was last seen at that moment, and `failed` is set when the wait ran out. A runner that has reported since
 * the press (its last-seen time moved on) is back, so the button is idle again and the row itself says "Runner connected"; no press, or an old one, is idle.
 */
export function runnerStartPhase(attempt: { seen: string; failed: boolean } | null, lastSeen: string): RunnerStartPhase {
  if (!attempt || attempt.seen !== lastSeen) return 'idle';
  return attempt.failed ? 'failed' : 'starting';
}

/** Whether the "Start runner" button is offered: only where the runner can have registered the link, which is Windows (the runner's entries on macOS and Linux restart it by themselves). */
export function canStartRunnerFromLink(userAgent: string): boolean {
  return /Windows/i.test(userAgent || '') && !/Mobile|Android/i.test(userAgent || '');
}

/** The connected folder, as one line. */
export function folderLine(status: string, name: string | null, fileCount: number | null): Line {
  const where = name ?? '';
  switch (status) {
    case 'connected': return { tone: 'ok', text: 'Folder in sync', detail: [where, fileCount !== null ? `${fileCount} files` : ''].filter(Boolean).join(' · ') };
    case 'syncing': return { tone: 'warn', text: 'Syncing the folder', detail: where };
    case 'not-uploaded': return { tone: 'warn', text: 'Not on the server yet', detail: `${where}${where ? ' · ' : ''}it uploads when you send a message` };
    case 'needs-permission': return { tone: 'warn', text: 'Reconnect the folder', detail: where };
    case 'error': return { tone: 'warn', text: 'Folder sync failed', detail: where };
    default: return { tone: 'off', text: 'No folder connected', detail: '' };
  }
}

/** The one folder card (2026-11-12): while a folder is open, the Connection card shows it as ONE thing with two abilities, "Files" (Sonic reading the folder: the browser's upload) and "Run" (the runner running checks in
 *  it), each on its own line, instead of an unrelated runner row and folder row. `runKind` says which help belongs under the Run line. null when no folder is open (the runner row and "No folder connected" stay as they were). */
export type RunKind = 'checking' | 'none' | 'not_answering' | 'needs_project' | 'ready' | 'choose';
export interface FolderCard { files: Line; run: Line; runKind: RunKind; }
const FILES_TEXT: Record<string, string> = {
  connected: 'Files · in sync', syncing: 'Files · syncing', 'not-uploaded': 'Files · not on the server yet', 'needs-permission': 'Files · reconnect the folder', error: 'Files · sync failed',
};
export function folderCard(runners: RunnerInfo[] | null, folderStatus: string, folderName: string | null, fileCount: number | null, now: Date = new Date(), chosenRunnerId: string | null = null): FolderCard | null {
  const name = (folderName ?? '').trim();
  if (!name || !(folderStatus in FILES_TEXT)) return null;
  const files: Line = { ...folderLine(folderStatus, folderName, fileCount), text: FILES_TEXT[folderStatus] };
  if (runners === null) return { files, run: { tone: 'off', text: 'Run · checking the runner', detail: '' }, runKind: 'checking' };
  if (runners.length === 0) return { files, run: { tone: 'off', text: 'Run · no runner set up', detail: 'The Connections page has the steps to run checks on your machine.' }, runKind: 'none' };
  // A chosen runner ("Runner for checks") is the only one checked; with none chosen, every connected runner is, as before.
  const chosen = chosenRunnerId !== null ? runners.find(r => r.id === chosenRunnerId) : undefined;
  const live = chosenRunnerId !== null ? runners.filter(r => r.id === chosenRunnerId && r.connected) : runners.filter(r => r.connected);
  if (live.length === 0) {
    const shown = chosen ?? runners[0];
    const seen = lastSeenText(shown.last_seen, now);
    const named = chosen?.name ? `${chosen.name} · ` : '';
    return { files, run: { tone: 'warn', text: 'Run · runner not answering', detail: seen ? `${named}Last seen ${seen}` : `${named}Start it on your computer.` }, runKind: 'not_answering' };
  }
  const wanted = name.toLowerCase();
  // Two connected computers with this folder and no pick: the card asks which one, rather than guessing (the server refuses to guess too: runner_jobs.connected_runner).
  const matching = live.filter(r => (r.projects ?? []).some(p => p.name.toLowerCase() === wanted));
  if (matching.length > 1 && chosenRunnerId === null) return { files, run: { tone: 'warn', text: 'Run · choose a runner', detail: 'More than one of your computers has this folder. Pick one in Runner for checks.' }, runKind: 'choose' };
  for (const runner of matching) {
    const project = (runner.projects ?? []).find(p => p.name.toLowerCase() === wanted);
    if (project) return { files, run: { tone: 'ok', text: 'Run · ready', detail: [project.name, lastSeenText(runner.last_seen, now)].filter(Boolean).join(' · ') }, runKind: 'ready' };
  }
  // The server's own fallback (runner_jobs.connected_runner): with exactly one runner and one project, a check goes to that project even when its name differs from the open folder. That is not "ready" for THIS folder, so
  // the card says which project the checks would use and the button to add this folder stays (the same rule as runnerProjectOffer).
  if (live.length === 1 && (live[0].projects ?? []).length === 1) {
    return { files, run: { tone: 'warn', text: `Run · would use "${live[0].projects[0].name}"`, detail: `${live[0].name || 'Your runner'} does not know "${name}"` }, runKind: 'needs_project' };
  }
  return { files, run: { tone: 'warn', text: 'Run · not added yet', detail: `${live[0].name || 'Your runner'} does not know "${name}"` }, runKind: 'needs_project' };
}

/** Whether the person may pair one more runner: not once they already have the most allowed (`max`). `message` is the line the Connection card shows when pairing is refused, and it names the maximum. */
export function runnerPairingAllowed(runnerCount: number, max: number): { allowed: boolean; message: string } {
  if (runnerCount < max) return { allowed: true, message: '' };
  return { allowed: false, message: `You already have the most runners allowed (${max}), so a new one cannot be paired.` };
}

/** What the Connection card offers about the runner for the folder that is open (2026-11-12, one pick instead of two): the page sends only the folder's NAME and a window on the person's computer asks them to confirm it (the browser
 *  never gives a path, so a second step there cannot be skipped). `offer` is the button; `waiting` is the window being open; the others are how the last ask ended, each with the button to try again. */
export type RunnerProjectKind = 'offer' | 'waiting' | 'declined' | 'no_picker' | 'error' | 'expired';
export interface RunnerProjectOffer { kind: RunnerProjectKind; runnerId: string; runnerName: string; folderName: string; }
const FOLDER_STATUSES_WITH_A_FOLDER = ['connected', 'syncing', 'not-uploaded', 'needs-permission', 'error'];

/** The offer for the open folder, or null: no folder, no runner answering (those rows have their own help), or a connected runner that already has a project named like the folder (case aside, as the server matches it:
 *  runner_jobs.connected_runner). With several runners connected the first one is asked. A request that finished as "added" is no longer shown (the project is about to be listed); if the project is later removed the offer comes back. */
export function runnerProjectOffer(runners: RunnerInfo[] | null, folderStatus: string, folderName: string | null, chosenRunnerId: string | null = null): RunnerProjectOffer | null {
  const name = (folderName ?? '').trim();
  if (!name || !runners || !FOLDER_STATUSES_WITH_A_FOLDER.includes(folderStatus)) return null;
  // With a pick, only the picked computer is asked: a computer without the folder gets the add-folder button even when another one has it.
  const live = runners.filter(r => r.connected && (chosenRunnerId === null || r.id === chosenRunnerId));
  if (live.length === 0) return null;
  const wanted = name.toLowerCase();
  if (live.some(r => (r.projects ?? []).some(p => p.name.toLowerCase() === wanted))) return null;
  const runner = live[0];
  // Only the asks to ADD a project: a request to send a project's files (kind 'files') carries the project's name too and says nothing about whether the runner knows the folder.
  const last = [...(runner.requests ?? [])].reverse().find(r => !r.kind && r.name.toLowerCase() === wanted);
  let kind: RunnerProjectKind = 'offer';
  if (last) kind = last.state === 'waiting' || last.state === 'asked' ? 'waiting' : last.state === 'added' || last.state === 'shared' ? 'offer' : last.state;
  return { kind, runnerId: runner.id, runnerName: runner.name, folderName: name };
}

/** The sentence under the button for each state. */
export function runnerProjectHint(offer: RunnerProjectOffer): string {
  switch (offer.kind) {
    case 'waiting': return 'A window on your computer asks you to choose the folder. It stays open for a few minutes.';
    case 'declined': return 'The window on your computer was closed without choosing a folder.';
    case 'no_picker': return 'The runner could not open a window on your computer. In a terminal there, run: saapp-runner add-project --root <your folder>';
    case 'expired': return 'The window on your computer timed out before a folder was chosen.';
    case 'error': return 'The runner could not add that folder. Check it on your computer, then try again.';
    default: return `Your runner does not know "${offer.folderName}" yet. Pressing this opens a window on your computer to confirm or choose it; only the folder's name is sent from here.`;
  }
}

/** How far the approved plan is: "1 of 3 steps". */
export function planProgress(plan: CodePlan): { done: number; total: number; label: string } {
  const total = plan.steps.length;
  const done = plan.steps.filter(step => step.status === 'done').length;
  return { done, total, label: `${done} of ${total} ${total === 1 ? 'step' : 'steps'}` };
}

/** What the last reply drew on from memory, in a few words ("4 facts, 1 note"); "" when it used none. */
export function memoryLine(memory: MemorySources | null | undefined): string {
  if (!memory) return '';
  const facts = memory.facts?.length ?? 0;
  const notes = memory.notes?.length ?? 0;
  const parts = [facts ? `${facts} ${facts === 1 ? 'fact' : 'facts'}` : '', notes ? `${notes} ${notes === 1 ? 'note' : 'notes'}` : ''].filter(Boolean);
  return parts.join(', ');
}

/** 38,200 as "38k", 1,048,576 as "1.0M", 950 as "950": tokens in a few characters. */
export function formatTokens(count: number): string {
  if (!Number.isFinite(count) || count < 0) return '0';
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(1)}M`;
  if (count >= 10_000) return `${Math.round(count / 1000)}k`;
  if (count >= 1000) return `${(count / 1000).toFixed(1)}k`;
  return String(Math.round(count));
}

/** What a conversation and its last reply used (backend/utils/turn_tokens.py: the `tokens` event, and `token_usage` on a conversation). `costUsd` is null unless the server sent one (admins only). */
export interface TokenCounts { in: number; cached: number; out: number; costUsd: number | null; }
export interface TokenUsage { last: TokenCounts; conversation: TokenCounts; replies: number; }

function readCounts(raw: any): TokenCounts | null {
  const whole = (value: unknown) => typeof value === 'number' && Number.isFinite(value) && value >= 0;
  if (!raw || !whole(raw.in) || !whole(raw.cached) || !whole(raw.out)) return null;
  return { in: raw.in, cached: raw.cached, out: raw.out, costUsd: whole(raw.cost_usd) ? raw.cost_usd : null };
}

/** The server's figures, or null for anything that is not them. */
export function readTokenUsage(raw: any): TokenUsage | null {
  const last = readCounts(raw?.last);
  const conversation = readCounts(raw?.conversation);
  const replies = raw?.replies;
  return last && conversation && Number.isInteger(replies) && replies > 0 ? { last, conversation, replies } : null;
}

/** "<0.1¢", "4.1¢", "$1.23". */
export function formatCost(usd: number): string {
  const cents = usd * 100;
  if (cents < 0.1) return '<0.1¢';
  return cents < 100 ? `${cents.toFixed(1)}¢` : `$${usd.toFixed(2)}`;
}

/** One piece of a line; `tone` colours it (green for what went in, red for what came out). The words stay, so the colour is never the only way to tell them apart. */
export interface TokenPart { text: string; tone?: 'in' | 'out'; }
export interface TokenRow { label: string; parts: TokenPart[]; }

const inAndOut = (counts: TokenCounts): TokenPart[] => [{ text: `${formatTokens(counts.in)} in`, tone: 'in' }, { text: `${formatTokens(counts.out)} out`, tone: 'out' }];

/** The card's lines; the parts of a line are shown with " · " between them. */
export function tokenRows(usage: TokenUsage): TokenRow[] {
  const { last, conversation } = usage;
  const rows: TokenRow[] = [{ label: 'This conversation', parts: inAndOut(conversation) }, { label: 'Last reply', parts: inAndOut(last) }];
  if (last.cached > 0) rows.push({ label: 'Last reply from cache', parts: [{ text: formatTokens(last.cached) }] });
  if (conversation.costUsd !== null) rows.push({ label: 'Estimated cost', parts: [{ text: formatCost(conversation.costUsd) }, ...(last.costUsd !== null ? [{ text: `last ${formatCost(last.costUsd)}` }] : [])] });
  return rows;
}

/** What shows with the card collapsed: the conversation's tokens in (green) and out (red). `words` false is for the narrow strip, which has room for the numbers only (its label says which is which). */
export function tokenSummary(usage: TokenUsage, words = true): TokenPart[] {
  const parts = inAndOut(usage.conversation);
  return words ? parts : parts.map(part => ({ ...part, text: formatTokens(part.tone === 'in' ? usage.conversation.in : usage.conversation.out) }));
}

/** What the number covers, said under it: older replies and background work are not in it. */
export function tokenNote(usage: TokenUsage): string {
  return `Counted over ${usage.replies} ${usage.replies === 1 ? 'reply' : 'replies'}: the model calls that wrote them. Background memory work is not included.`;
}

export const TOKENS_EMPTY = 'Counted from your next reply.';

/** Record and Stop (the Tokens card): a stretch of one conversation, measured as the difference between its totals at the two presses. `to` is null while it is still recording. */
export interface TokenMark { in: number; out: number; replies: number; costUsd: number; }
export interface TokenRecording { from: TokenMark; to: TokenMark | null; }

/** The conversation's totals now; a conversation with nothing counted yet stands at zero. */
export function tokenMark(usage: TokenUsage | null): TokenMark {
  return usage
    ? { in: usage.conversation.in, out: usage.conversation.out, replies: usage.replies, costUsd: usage.conversation.costUsd ?? 0 }
    : { in: 0, out: 0, replies: 0, costUsd: 0 };
}

export const isRecording = (recording: TokenRecording | null | undefined): boolean => !!recording && !recording.to;

/** One button: it stops a recording that is running, and otherwise starts a new one (the last result is replaced). */
export function pressRecord(recording: TokenRecording | null, usage: TokenUsage | null): TokenRecording {
  return recording && !recording.to ? { from: recording.from, to: tokenMark(usage) } : { from: tokenMark(usage), to: null };
}

/** The recording's lines, in exact counts since it is for measuring. While it runs, it is measured up to the totals now. A cost shows only when the server sends one (admins only). */
export function recordingRows(recording: TokenRecording, usage: TokenUsage | null): TokenRow[] {
  const { from } = recording;
  const end = recording.to ?? tokenMark(usage);
  const since = (key: keyof TokenMark) => Math.max(0, end[key] - from[key]);
  const replies = since('replies');
  const exact = (count: number) => count.toLocaleString('en-US');
  const rows: TokenRow[] = [{
    label: `${recording.to ? 'Recorded' : 'Recording'} (${replies} ${replies === 1 ? 'reply' : 'replies'})`,
    parts: [{ text: `${exact(since('in'))} in`, tone: 'in' }, { text: `${exact(since('out'))} out`, tone: 'out' }],
  }];
  if (since('costUsd') > 0) rows.push({ label: 'Recorded cost', parts: [{ text: formatCost(since('costUsd')) }] });
  return rows;
}

const MAX_RECORDINGS = 20;

/** The recordings kept in this browser, by conversation; anything unreadable is none. */
export function readRecordings(raw: string | null): Record<string, TokenRecording> {
  const isMark = (mark: any) => !!mark && ['in', 'out', 'replies', 'costUsd'].every(key => typeof mark[key] === 'number' && Number.isFinite(mark[key]) && mark[key] >= 0);
  try {
    const parsed = JSON.parse(raw ?? '{}');
    return Object.fromEntries(Object.entries(parsed ?? {}).filter(([, value]: [string, any]) => isMark(value?.from) && (value.to === null || isMark(value.to)))) as Record<string, TokenRecording>;
  } catch {
    return {};
  }
}

/** The same recordings with this conversation's one put last; only the newest few are kept. */
export function withRecording(all: Record<string, TokenRecording>, sessionId: string, recording: TokenRecording): Record<string, TokenRecording> {
  const others = Object.entries(all).filter(([key]) => key !== sessionId);
  return Object.fromEntries([...others, [sessionId, recording]].slice(-MAX_RECORDINGS));
}

/** What the server says about how full the model's context window got on the last turn (counts only: `context` event, backend/utils/context_window.py). */
export interface ContextUse { used: number; window: number; fraction: number; }
export type GaugeLevel = 'ok' | 'notice' | 'throttled';

/** The context ring: how full (as the fraction the server worked out, kept between 0 and 1), the colour level, and the words. null when the figures are not real numbers. */
export function contextGauge(use: ContextUse | null): { fraction: number; level: GaugeLevel; text: string } | null {
  if (!use || !Number.isFinite(use.used) || !Number.isFinite(use.window) || use.window <= 0 || use.used <= 0) return null;
  const fraction = Math.min(1, Math.max(0, use.used / use.window));
  const level: GaugeLevel = fraction >= 0.85 ? 'throttled' : fraction >= 0.6 ? 'notice' : 'ok';
  return { fraction, level, text: `Biggest request last turn: ${formatTokens(use.used)} of ${formatTokens(use.window)} tokens` };
}

export interface Option { value: string; label: string; hint: string; }

/** How edits Sonic proposes to the folder are approved (editApproval.ts ApprovalLevel), as a list to pick from instead of one item to cycle through. */
export const APPROVAL_OPTIONS: Option[] = [
  { value: 'ask', label: 'Ask me every time', hint: 'Every change waits for you to press Apply.' },
  { value: 'sonic', label: 'Automatic in .sonic/ only', hint: "Changes in .sonic/ (Sonic's notes and tests) are applied at once. Everything else still asks." },
  { value: 'session', label: 'Automatic this session', hint: 'Every change is applied at once until you close this tab. Each one is shown with Undo.' },
];

/** What happens in the person's own git after Sonic commits (localGit/commitResult.ts LocalGitMode). */
export const GIT_OPTIONS: Option[] = [
  { value: 'off', label: 'Leave it to me', hint: 'No button after a commit.' },
  { value: 'button', label: 'Offer a button', hint: 'A button after Sonic commits brings it into your own repository (experimental).' },
  { value: 'auto', label: 'Update automatically', hint: 'Your repository is brought up to date after each commit (experimental).' },
];

/** The one thing to press to bring the folder to a working state, by status; null when there is nothing to press (connected: the options below apply; syncing: wait). */
export function folderPrimaryLabel(status: string): string | null {
  switch (status) {
    case 'disconnected': return 'Connect a folder';
    case 'needs-permission': return 'Reconnect the folder';
    case 'not-uploaded': return 'Upload it now';
    case 'error': return 'Try again';
    default: return null;
  }
}

const MAX_COLLAPSED = 20;

/** Which cards are folded, read back from what was saved (a JSON list of card ids). Anything else, or nothing, means none are. Never throws. */
export function parseCollapsed(raw: string | null | undefined): Set<string> {
  try {
    const list = JSON.parse(raw ?? '[]');
    return new Set(Array.isArray(list) ? list.filter((id): id is string => typeof id === 'string' && id.length > 0 && id.length <= 40).slice(0, MAX_COLLAPSED) : []);
  } catch {
    return new Set();
  }
}

/** The folded cards with one card's state flipped. The set passed in is not changed. */
export function toggleCollapsed(current: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(current);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
}

export function serializeCollapsed(collapsed: ReadonlySet<string>): string {
  return JSON.stringify([...collapsed].slice(0, MAX_COLLAPSED));
}

export type FolderLight = 'on' | 'syncing' | 'pending' | 'warn' | 'error';

/** The light the folder button beside the message box used to carry, now on the Connection card's header when it is folded: green when connected, pulsing while it syncs, hollow when the server has no copy yet,
 *  amber when it needs to be reconnected, red when the sync failed. null (no light) when no folder is connected. */
export function folderLight(status: string): FolderLight | null {
  switch (status) {
    case 'connected': return 'on';
    case 'syncing': return 'syncing';
    case 'not-uploaded': return 'pending';
    case 'needs-permission': return 'warn';
    case 'error': return 'error';
    default: return null;
  }
}

export interface ScopeChoice { value: string; label: string; }

/** What a scope reads as: "All" for the default (every knowledge base the person may use: app.py's target_scope), the knowledge base's name when it is one they can use, else the raw id. */
export function scopeLabel(selected: string, allowed: { id: string; display_name: string }[]): string {
  const known = allowed.find(item => item.id === selected);
  if (known) return known.display_name;
  return selected || 'All';
}

/** The scopes to pick from: "All" first (the way back to the default, which the old picker never offered), then each knowledge base the person may use. A guest is pinned to their one sandbox scope: no "All". */
export function scopeChoices(allowed: { id: string; display_name: string }[], guest: boolean): ScopeChoice[] {
  const named = allowed.map(item => ({ value: item.id, label: item.display_name }));
  return guest ? named : [{ value: 'All', label: 'All' }, ...named];
}

/** "Context 40% · Usage 12%": the gauges in a few words, for a folded card's header and for the rail's rings. "" when there is no gauge to show. */
export function gaugeSummary(context: { fraction: number } | null, usage: { fraction: number } | null): string {
  const percent = (fraction: number) => `${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`;
  return [context && `Context ${percent(context.fraction)}`, usage && `Usage ${percent(usage.fraction)}`].filter(Boolean).join(' · ');
}

/** The colour of a gauge ring by its level, the same for the column's rings and the phone strip's small ones. */
export const LEVEL_COLOR: Record<string, string> = { ok: 'var(--usage-ok, #2f7de1)', notice: '#f59e0b', throttled: '#f97316', blocked: 'var(--accent-danger)' };

// ---- The runner nudge (2026-11-05): "Run checks on your machine" lives in the Account settings, which is easy to miss. Where no runner is set up, the session column and the phone strip say so once, with a button
// that opens it. The person can say "Not now", and the nudge stays away for a week. Pure: the page keeps the time and the storage.

export const RUNNER_NUDGE_KEY = 'runner_nudge_dismissed_until';
export const RUNNER_NUDGE_DAYS = 7;
export const RUNNER_NUDGE_TITLE = 'Set up the runner';
export const RUNNER_NUDGE_TEXT = 'The runner lets Sonic run your tests and checks on your own computer, after you approve each one. It is not set up yet, and the steps are on the Connections page.';

/** When "Not now" lasts until, as a time in milliseconds. */
export function nudgeDismissedUntil(now: number): number {
  return now + RUNNER_NUDGE_DAYS * 24 * 60 * 60 * 1000;
}

/** The stored "dismissed until" time, or null for anything that is not a time. */
export function parseNudgeDismissed(raw: string | null): number | null {
  const value = raw === null ? Number.NaN : Number(raw);
  return Number.isFinite(value) && value > 0 ? value : null;
}

/** Whether to show the nudge: the person can have a runner (not a guest), the page has asked and found none (not while it is still asking, and not when one is set up but not answering: that has its own Start button),
 *  and they have not said "Not now" within the last week. */
export function runnerNudgeVisible(runnerEnabled: boolean, runners: RunnerInfo[] | null, dismissedUntil: number | null, now: number): boolean {
  if (!runnerEnabled || runners === null || runners.length > 0) return false;
  return !(dismissedUntil !== null && dismissedUntil > now);
}
