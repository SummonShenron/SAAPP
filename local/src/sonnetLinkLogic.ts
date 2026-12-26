/**
 * The words behind Settings, "Home Sonnet" (components/SonnetSettingsCard.tsx; backend/utils/sonnet_link.py, docs/sonic-sonnet-link-plan.md), kept apart from the component so they can be tested without a browser.
 * Home Sonnet is the person's own Claude Code session at home: Sonic cannot call it, so it calls Sonic with the key made there.
 */
import type { HomeSonnetAction, RunnerInfo, SonnetStatus } from './api';
import { agoText, isOlderVersion, parseVersion } from './runnerLogic.ts';      // with the extension: the test runner loads this file directly, and needs it (the build allows it)

/** How often the page looks again while a new key waits for its first use. */
export const POLL_WAITING_MS = 5000;
/** How often it looks after that. */
export const POLL_QUIET_MS = 30000;

/** How long to wait before asking the server again, or null for never (no link here, or no key made). */
export function pollInterval(status: SonnetStatus | null): number | null {
  if (!status || !status.available || !status.has_key) return null;
  return status.last_seen ? POLL_QUIET_MS : POLL_WAITING_MS;
}

/** One sentence on where the connection stands. Home only checks in while its worker is running, so a quiet home is not called broken. */
export function connectionLine(status: SonnetStatus | null, now: number): string {
  if (!status || !status.available) return '';
  if (!status.has_key) return 'Not connected yet.';
  const ago = agoText(status.last_seen, now);
  if (status.connected) return `Connected. Home checked in ${ago || 'just now'}.`;
  if (!ago) return 'A key is made. Nothing from home has used it yet; this page looks again by itself.';
  return `Home last checked in ${ago}.`;
}

/** "1 thread is open, 1 waiting for you." '' when nothing is open. */
export function threadsLine(status: SonnetStatus | null): string {
  const open = status?.open ?? 0;
  if (open < 1) return '';
  const waiting = status?.inbox ?? 0;
  return `${open} thread${open === 1 ? ' is' : 's are'} open${waiting > 0 ? `, ${waiting} waiting for you` : ''}.`;
}

/** The label of the main button. A new key replaces the old one at once, so the button says so. `making` is only while the key is being made. */
export function keyLabel(status: SonnetStatus | null, making: boolean): string {
  if (making) return 'Making a key...';
  return status?.has_key ? 'Make a new key' : 'Make a key';
}

export const REPLACE_NOTE = 'Making a new key stops the old one at once. Home will need the new key before it can reach Sonic again.';

/** The first runner that can run home Sonnet (backend/utils/runner_jobs.py SONNET_SINCE). */
export const SONNET_RUNNER_SINCE = '0.3.0';
/** How often the page looks while something is under way on the computer, and otherwise. */
export const POLL_BUSY_MS = 4000;

const WHY: Record<string, string> = {
  key_refused: 'Its key is no longer accepted (a new one was made, or it was disconnected). Connect it again.',
  history: "The conversation it was to carry can't be used. Connect it again and choose.",
  no_project: 'The project it was reading is no longer on this runner. Connect it again.',
  token_unreadable: "The saved sign-in token can't be read. Connect it again and paste the token.",
  install_failed: 'What it needs could not be installed. See sonnet.log in the .saapp-runner folder on that computer.',
  no_window: "That computer couldn't show the window.",
  crashed: 'It keeps stopping, so it was left. Press Start to try again; sonnet.log in the .saapp-runner folder on that computer says more.',
  no_key: 'The runner could not get its key. Connect it again.',
  not_windows: 'This works on Windows only for now.',
};

/** As the server counts it: a runner that gives no plain version is too old. */
const tooOld = (version: string): boolean => !parseVersion(version) || isOlderVersion(version, SONNET_RUNNER_SINCE);

/** One sentence on home Sonnet on one computer, as its runner last said. */
export function homeRunnerLine(runner: RunnerInfo): string {
  if (tooOld(runner.version)) return 'Update this runner (under Run checks on your machine) to run home Sonnet from here.';
  if (!runner.connected) return 'This runner is not running right now.';
  const home = runner.sonnet;
  if (!home) return "This computer's runner can't run it (Windows only for now).";
  // a change that did not take leaves what was connected before as it was, with the reason still attached
  const kept = (home.state === 'running' || home.state === 'stopped') && home.code && home.code !== 'restarting' ? ` The last change did not take: ${WHY[home.code] ?? 'something went wrong there.'}` : '';
  switch (home.state) {
    case 'off': return 'Not set up on this computer.';
    case 'installing': return 'Installing what it needs. This happens once and can take a few minutes.';
    case 'asking': return 'A window on that computer is waiting for you to finish connecting.';
    case 'running':
      if (home.code === 'restarting') return 'It stopped and is being started again.';
      return `Running${home.project ? `, reading ${home.project}` : ''}${home.history ? ', with a saved conversation' : ''}.${kept}`;
    case 'stopped': return `Stopped.${kept}`;
    default: return WHY[home.code] ?? 'Something went wrong there. Connect it again.';
  }
}

/** The buttons that make sense for a computer: what to ask, and its label. */
export function homeRunnerActions(runner: RunnerInfo): Array<{ action: HomeSonnetAction; label: string }> {
  const home = runner.sonnet;
  if (!runner.connected || !home || tooOld(runner.version)) return [];
  if (home.state === 'installing' || home.state === 'asking') return [];
  if (home.state === 'off') return [{ action: 'connect', label: 'Connect' }];
  if (home.state === 'running') return [{ action: 'stop', label: 'Stop' }, { action: 'connect', label: 'Change' }];
  if (home.state === 'stopped' || home.code === 'crashed') return [{ action: 'start', label: 'Start' }, { action: 'connect', label: 'Change' }];
  return [{ action: 'connect', label: 'Connect again' }];
}

const latestAsk = (runner: RunnerInfo) => [...(runner.requests ?? [])].reverse().find(request => request.kind === 'sonnet');

/** What became of the last thing asked, when there is something to say. */
export function homeRequestLine(runner: RunnerInfo): string {
  switch (latestAsk(runner)?.state) {
    case 'waiting': return 'Waiting for your computer to pick that up...';
    case 'declined': return 'You cancelled on that computer, so nothing changed.';
    case 'expired': return 'Nobody answered on that computer in time.';
    default: return '';
  }
}

/** Whether something asked of a runner is still under way. */
export function homeBusy(runners: ReadonlyArray<RunnerInfo>): boolean {
  return runners.some(runner => {
    const ask = latestAsk(runner)?.state;
    return ask === 'waiting' || ask === 'asked' || runner.sonnet?.state === 'installing' || runner.sonnet?.state === 'asking';
  });
}

/**
 * The PowerShell lines that set up one terminal window at home, in order, then check it. NONE of them holds the key: the second one asks for it with hidden input, so it is never in the history or on screen.
 * Only the address is filled in. home_link/sonnet_say.py and home_link/sonnet_worker.py read these two variables.
 */
export function setupCommands(address: string): { label: string; command: string }[] {
  const base = address.replace(/\/+$/, '').replace(/'/g, "''");
  return [
    { label: 'Where Sonic is', command: `$env:SONNET_LINK_URL = '${base}'` },
    { label: 'Your key (it asks for it with hidden input: run this, then copy the key above and paste it there)', command: "$env:SONNET_LINK_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Key' -AsSecureString)).Password" },
    { label: 'Check that it works', command: 'python home_link\\sonnet_say.py --check' },
    { label: 'First time only: what the worker needs', command: 'python -m venv home_link\\.venv; home_link\\.venv\\Scripts\\python.exe -m pip install -r home_link\\requirements.txt' },
    { label: 'First time only, in your own PowerShell window: sign in with your Claude plan. It prints a token that lasts a year; keep it somewhere safe, such as a password manager', command: 'home_link\\.venv\\Lib\\site-packages\\claude_agent_sdk\\_bundled\\claude.exe setup-token' },
    { label: 'Let home Sonnet answer Sonic (it asks for that token with hidden input; it uses your plan\'s limits, the same ones your own sessions use; Ctrl+C stops it)', command: 'home_link\\.venv\\Scripts\\python.exe home_link\\sonnet_worker.py' },
    { label: 'Ask Sonic something from home (it lands in your inbox here)', command: 'python home_link\\sonnet_say.py "your question"' },
  ];
}
