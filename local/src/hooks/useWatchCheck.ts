import { useEffect, useState } from 'react';
import { motionAllowed, type PatchyEnergy } from '../components/patchyLook';
import { playWatchChecks, type WatchBeat } from '../components/patchyWatch';

/**
 * Which beat of a watch check Patchy is on while `waiting` is true (patchyWatch.ts); 'none' between checks and whenever he is not waiting. Anything that takes him out of the wait (an answer, a poke, the person clicking
 * into the box) starts the quiet before the next check over. A person who asks for less motion never sees one.
 */
export function useWatchCheck(waiting: boolean, energy: PatchyEnergy): WatchBeat {
  const [beat, setBeat] = useState<WatchBeat>('none');
  useEffect(() => {
    if (!waiting || !motionAllowed()) return undefined;
    const stop = playWatchChecks(energy, setBeat);
    return () => { stop(); setBeat('none'); };
  }, [waiting, energy]);
  return waiting && energy !== 'subdued' ? beat : 'none';
}
