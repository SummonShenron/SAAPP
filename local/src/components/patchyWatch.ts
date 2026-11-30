// Mini Patchy checking his watch (MiniPatchy.tsx): while a turn waits on the person (turnWaiting.ts) he sits looking at them, and after a while glances at his wrist, then up at them; in a long wait he also holds the watch to
// his ear, to see whether it is still ticking. It is meant to say "your turn", not "hurry up": the first glance comes only after they have had time to read the card, there is a long rest between two, and a person who is
// low is waited for quietly. These are the timings and the script; hooks/useWatchCheck.ts plays it and MiniPatchy.css draws the head. No React in here, so it can be tested (patchyWatch.test.mjs).

import type { PatchyEnergy } from './patchyLook.ts';

/** How long a turn has to be waiting before he looks at his watch. */
export const WATCH_FIRST_MS = 8000;
/** From the end of one check to the start of the next. */
export const WATCH_REST_MS = 14000;
/** A person who is only starting to lift gets half as many. */
export const EASING_SLOWER = 2;
/** How long the hop after a yes lasts (MiniPatchy.css `.mp-approved` lasts as long). */
export const APPROVED_MS = 900;

/** What he is doing in a check: reading the watch, looking up at the person with it still raised, holding it to his ear. 'none' is between checks. */
export type WatchBeat = 'none' | 'look' | 'up' | 'listen';

export interface WatchStage { beat: Exclude<WatchBeat, 'none'>; ms: number }

const LOOK_THEN_UP: readonly WatchStage[] = [{ beat: 'look', ms: 1700 }, { beat: 'up', ms: 1400 }];
const LISTEN: WatchStage = { beat: 'listen', ms: 1800 };

/** The beats of one check (the first is check 0). From the third on, every other one ends with the watch to his ear. Pure. */
export function watchStages(check: number): readonly WatchStage[] {
  return check >= 2 && check % 2 === 0 ? [...LOOK_THEN_UP, LISTEN] : LOOK_THEN_UP;
}

/** How long before a check: the first counted from the start of the wait, later ones from the end of the last. null: there are none. Pure. */
export function watchDelay(check: number, energy: PatchyEnergy): number | null {
  if (energy === 'subdued') return null;
  return (check === 0 ? WATCH_FIRST_MS : WATCH_REST_MS) * (energy === 'easing' ? EASING_SLOWER : 1);
}

/** Plays his checks for as long as a wait lasts: rests, shows each beat in turn, and again. Returns the stop, after which nothing more is shown. */
export function playWatchChecks(energy: PatchyEnergy, show: (beat: WatchBeat) => void): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  function rest(check: number) {
    const delay = watchDelay(check, energy);
    if (delay !== null) timer = setTimeout(() => play(check, 0), delay);
  }
  function play(check: number, index: number) {
    const stage = watchStages(check)[index];
    if (!stage) {
      show('none');
      rest(check + 1);
      return;
    }
    show(stage.beat);
    timer = setTimeout(() => play(check, index + 1), stage.ms);
  }
  rest(0);
  return () => clearTimeout(timer);
}

/** Where the watch sits along his right arm: 0 is the shoulder, 1 the hand. */
export const WRIST_AT = 0.76;

/** The point on the right arm's curve (shoulder at 76,62; `arm` is [c1x, c1y, c2x, c2y, handX, handY], PatchyParts.tsx) where the watch is strapped on, so it goes wherever the arm does. Pure. */
export function wristPoint(arm: readonly number[]): [number, number] {
  const u = WRIST_AT;
  const m = 1 - u;
  const at = (from: number, c1: number, c2: number, to: number) => Math.round((m * m * m * from + 3 * m * m * u * c1 + 3 * m * u * u * c2 + u * u * u * to) * 100) / 100;
  return [at(76, arm[0], arm[2], arm[4]), at(62, arm[1], arm[3], arm[5])];
}
