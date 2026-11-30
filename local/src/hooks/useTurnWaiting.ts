import { useSyncExternalStore } from 'react';
import { readTurnWaiting, subscribeTurnWaiting, type TurnWaiting } from '../components/turnWaiting';

/** What the running turn is waiting on, and what the person just answered (components/turnWaiting.ts). */
export function useTurnWaiting(): TurnWaiting {
  return useSyncExternalStore(subscribeTurnWaiting, readTurnWaiting, readTurnWaiting);
}
