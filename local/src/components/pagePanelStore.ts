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

/** `files` lists the pages (HTML and drawings) in the connected folder; `browse` lists every file the reader can show; `file` is one of them, open (components/FileReader.tsx). */
export type PanelContent = ShownPage | { view: 'files' } | { view: 'browse' } | { view: 'file'; id: number; path: string };

interface State {
  /** False where the panel is not offered (the embedded widget). */
  available: boolean;
  content: PanelContent | null;
  /** The name of a file with edits not yet saved (the reader's edit box), or null. While set, leaving the panel's content asks first. */
  unsaved: string | null;
}

let state: State = { available: false, content: null, unsaved: null };
let opened = 0;
const listeners = new Set<() => void>();

function update(partial: Partial<State>): void {
  state = { ...state, ...partial };
  listeners.forEach(listener => listener());
}

/** Whether the panel's content may be replaced or closed now. With unsaved edits the person is asked (a window), unless `quiet`: something that was not their doing (Sonic opening a file) never asks, it just does not replace the edit. */
function mayLeave(quiet: boolean): boolean {
  if (!state.unsaved) return true;
  return !quiet && window.confirm(`Discard your unsaved changes to ${state.unsaved}?`);
}

export const pagePanel = {
  // The page itself going away (the chat unmounts): there is nothing left to ask in, so this is the one move that does not confirm. The browser's own "leave this site?" warning covers closing the tab (the reader sets it while edits are unsaved).
  setAvailable: (available: boolean) => { if (available !== state.available) update(available ? { available } : { available, content: null, unsaved: null }); },
  open: (page: Omit<ShownPage, 'view' | 'id'>) => { if (state.available && mayLeave(false)) update({ content: { ...page, view: 'page', id: ++opened }, unsaved: null }); },
  openFiles: () => { if (state.available && mayLeave(false)) update({ content: { view: 'files' }, unsaved: null }); },
  openBrowse: () => { if (state.available && mayLeave(false)) update({ content: { view: 'browse' }, unsaved: null }); },
  /** A file from the connected folder, by its path there. Opened again, it starts again (the reader is keyed by `id`). `quiet`: not the person's own doing, so it never replaces unsaved edits. */
  openFile: (path: string, quiet = false) => { if (state.available && mayLeave(quiet)) update({ content: { view: 'file', id: ++opened, path }, unsaved: null }); },
  close: () => { if (state.content && mayLeave(false)) update({ content: null, unsaved: null }); },
  /** The reader says it holds edits not yet saved (the file's name), or none. */
  setUnsaved: (name: string | null) => { if (name !== state.unsaved) update({ unsaved: name }); },
  /** For a move inside the reader that does not go through the store (a link to another file): true when it may go ahead. */
  confirmLeave: () => mayLeave(false),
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
