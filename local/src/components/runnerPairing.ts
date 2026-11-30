// The one-time code for pairing a new computer from the Connection panel. It is kept here, outside the panel, because the narrow-screen panel closes and reopens: a code must survive that, or every look
// would make another, and unused codes count toward the person's limit (backend/utils/runner_jobs.py create_pairing). Kept apart from React so it can be tested.
import type { RunnerInfo, RunnerPairing } from '../api';

export interface PairingEntry { pairing: RunnerPairing; knownIds: string[]; }
export interface PairingState { entry: PairingEntry | null; asking: boolean; error: string; }
/** 'waiting' while the code can still be used; 'connected' once a computer that was not there before is answering; 'expired' past its time. */
export type PairingStatus = 'waiting' | 'connected' | 'expired';

const EMPTY: PairingState = { entry: null, asking: false, error: '' };
let state: PairingState = EMPTY;
const listeners = new Set<() => void>();

function update(next: PairingState): void {
  state = next;
  listeners.forEach(listener => listener());
}

export function getPairingState(): PairingState { return state; }

export function subscribePairing(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Drops the code (and any error) from the page. */
export function clearPairing(): void { update(EMPTY); }

export function pairingStatus(entry: PairingEntry, runners: ReadonlyArray<RunnerInfo> | null, now: number): PairingStatus {
  if (runners?.some(runner => runner.connected && !entry.knownIds.includes(runner.id))) return 'connected';
  return Date.parse(entry.pairing.expires_at) <= now ? 'expired' : 'waiting';
}

/** "Runner 2", or the next number no computer of theirs is already called. */
export function nextRunnerName(runners: ReadonlyArray<{ name: string }>): string {
  const taken = new Set(runners.map(runner => runner.name.trim().toLowerCase()));
  let number = runners.length + 1;
  while (taken.has(`runner ${number}`)) number += 1;
  return `Runner ${number}`;
}

/** Asks for a code, unless one is being asked for or the one on screen is still good: one press, one code. `create` is api.createRunnerPairing (the folder goes by name only). Never throws. */
export async function startPairing(
  runners: ReadonlyArray<RunnerInfo>, folderName: string, create: (name: string, folderName: string) => Promise<RunnerPairing>, now: number = Date.now(),
): Promise<void> {
  if (state.asking || (state.entry && pairingStatus(state.entry, runners, now) === 'waiting')) return;
  update({ entry: null, asking: true, error: '' });
  try {
    const pairing = await create(nextRunnerName(runners), folderName);
    update({ entry: { pairing, knownIds: runners.map(runner => runner.id) }, asking: false, error: '' });
  } catch (problem) {
    update({ entry: null, asking: false, error: problem instanceof Error ? problem.message : 'Could not make a code.' });
  }
}
