import { useSyncExternalStore } from 'react';
import type { PageKind } from '../pageSandbox';

/**
 * What the page panel (components/PagePanel.tsx) is showing. A small external store, like shellStore.ts: a code block deep inside a reply opens the panel, and a context value changing
 * would re-render every message.
 */
export interface ShownPage {
  view: 'page';
  /** Changes on every opening, so a page opened again starts again: scripts off. */
  id: number;
  kind: PageKind;
  source: string;
  title: string;
  /** Set for a page read from the connected folder: its path there, what was written into it and what could not be. */
  folder?: { path: string; included: string[]; missing: string[]; note: string };
}

export type PanelContent = ShownPage | { view: 'files' };

interface State {
  /** False where the panel is not offered (the embedded widget). */
  available: boolean;
  content: PanelContent | null;
}

let state: State = { available: false, content: null };
let opened = 0;
const listeners = new Set<() => void>();

function update(partial: Partial<State>): void {
  state = { ...state, ...partial };
  listeners.forEach(listener => listener());
}

export const pagePanel = {
  setAvailable: (available: boolean) => { if (available !== state.available) update(available ? { available } : { available, content: null }); },
  open: (page: Omit<ShownPage, 'view' | 'id'>) => { if (state.available) update({ content: { ...page, view: 'page', id: ++opened } }); },
  openFiles: () => { if (state.available) update({ content: { view: 'files' } }); },
  close: () => { if (state.content) update({ content: null }); },
  get: () => state,
  subscribe,
};

// A declaration, so the object above can name it.
function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** For the many code blocks: only whether pages can be opened, so none of them is drawn again when the panel's content changes. */
export function usePagesAvailable(): boolean {
  return useSyncExternalStore(subscribe, () => state.available, () => state.available);
}

export function usePagePanel(): State {
  return useSyncExternalStore(subscribe, () => state, () => state);
}
