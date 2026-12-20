import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Icon from './icons';
import MarkdownFile, { CodeView } from './MarkdownFile';
import { pagePanel } from './pagePanelStore';
import {
  MAX_READ_BYTES, buildTree, fileKind, folderOf, languageOf, resolveInFolder, sizeText, splitFrontMatter, type TextFile, type TreeNode,
} from '../folderFiles';
import type { FolderSource } from '../folderSource';
import { boxText, editBlock, saveFailure } from '../paneEdit';
import { isSecretName } from '../localWorkspace';
import './__styles__/FileReader.css';

// The file reader in the side panel (components/PagePanel.tsx): every text file in the connected folder, listed as a tree, opened for reading. A markdown file is drawn the way a reply is
// (components/MarkdownFile.tsx), anything else as highlighted source, a picture as a picture. Nothing is uploaded and Sonic is not asked.
//
// WHERE THE FOLDER COMES FROM (folderSource.ts): the browser's own folder, read from the person's disk (it follows the file as it changes, and a text file can be edited and saved), or the copy of a folder
// their runner sent, read back from the server (text only, read-only, as fresh as the runner's last send).
//
// EDITING goes through the same apply as Sonic's edits (paneEdit.ts, `onSave`): refused if the file changed on disk since it was opened, all-or-nothing, with Undo. Edits not yet saved are never lost silently:
// leaving the file (a link, All files, close, Esc) asks first (pagePanelStore.ts), and Sonic opening another file never replaces them.

const NO_FOLDER = 'Connect a folder first (Connection, in the side column).';
const PAGES_NEED_BROWSER = 'Pages open from a folder connected in this browser. This folder was sent by your runner, so only its text files can be read here.';
const CHECK_EVERY_MS = 2000;
const RELIST_AFTER_MS = 5000;

/** What a save reports (hooks/useLocalWorkspace.ts applyEdits' ApplyResult). */
export type SaveOutcome = { ok: true } | { ok: false; errors: string[] };

interface Folder {
  getSource: () => FolderSource | null;
  /** Opens an HTML page or drawing from the folder as a page (the reader never runs one). */
  onOpenPage: (path: string) => Promise<void>;
}

function problemText(error: unknown): string {
  return error instanceof Error && error.message ? error.message : 'That did not work. Reconnect the folder and try again.';
}

const CloseButton = () => (
  <button type="button" className="pp-icon" onClick={pagePanel.close} aria-label="Close the files" title="Close (Esc)"><Icon name="close" size={16} /></button>
);

function Branch({ nodes, depth, open, toggle, pick }: { nodes: TreeNode[]; depth: number; open: Set<string>; toggle: (path: string) => void; pick: (path: string) => void }) {
  return (
    <ul className="fr-tree">
      {nodes.map(node => (
        <li key={node.path}>
          {node.children ? (
            <>
              <button type="button" className="fr-folder" style={{ paddingLeft: 8 + depth * 14 }} aria-expanded={open.has(node.path)} onClick={() => toggle(node.path)}>
                <span className="fr-caret" aria-hidden="true">{open.has(node.path) ? '▾' : '▸'}</span>{node.name}
              </button>
              {open.has(node.path) && <Branch nodes={node.children} depth={depth + 1} open={open} toggle={toggle} pick={pick} />}
            </>
          ) : (
            <button type="button" className="fr-file" style={{ paddingLeft: 8 + depth * 14 + 14 }} onClick={() => pick(node.path)} title={node.path}>{node.name}</button>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Every file in the connected folder the reader can show, to pick one from. */
export function FolderBrowser({ getSource, onOpenPage }: Folder) {
  const [list, setList] = useState<{ files: string[]; more: boolean } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [needsAccess, setNeedsAccess] = useState(false);
  const [filter, setFilter] = useState('');
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const listedAt = useRef(0);

  const load = useCallback(async (ask: boolean) => {
    const source = getSource();
    if (!source) { setProblem(NO_FOLDER); return; }
    try {
      if (!(await source.access(ask))) { setNeedsAccess(true); return; }
      setNeedsAccess(false);
      setProblem(null);
      setList(await source.list());
      listedAt.current = Date.now();
    } catch (error) {
      setProblem(problemText(error));
    }
  }, [getSource]);

  // Once, when the list opens; and again when the tab is looked at, so a file made or removed meanwhile (by Sonic, an editor, git) shows without pressing Refresh.
  const loaded = useRef(false);
  useEffect(() => {
    if (loaded.current) return;
    loaded.current = true;
    void load(false);
  }, [load]);
  useEffect(() => {
    const again = () => { if (document.visibilityState !== 'hidden' && listedAt.current && Date.now() - listedAt.current > RELIST_AFTER_MS) void load(false); };
    window.addEventListener('focus', again);
    document.addEventListener('visibilitychange', again);
    return () => { window.removeEventListener('focus', again); document.removeEventListener('visibilitychange', again); };
  }, [load]);

  const pick = async (path: string) => {
    if (fileKind(path) === 'page') {
      try { await onOpenPage(path); } catch (error) { setProblem(problemText(error)); }
      return;
    }
    pagePanel.openFile(path);
  };
  const toggle = (path: string) => setOpen(previous => {
    const next = new Set(previous);
    if (!next.delete(path)) next.add(path);
    return next;
  });

  const tree = useMemo(() => buildTree(list?.files ?? []), [list]);
  const words = filter.trim().toLowerCase();
  const shown = words ? (list?.files ?? []).filter(path => path.toLowerCase().includes(words)) : [];
  const fromRunner = getSource()?.kind === 'server';
  return (
    <>
      <header className="pp-head">
        <span className="pp-title">Files in your folder</span>
        <button type="button" className="pp-btn" onClick={() => { setList(null); void load(true); }} title="Read the folder again">Refresh</button>
        <CloseButton />
      </header>
      <div className="pp-files">
        {fromRunner && <p className="pp-note">This folder was sent by your runner. Its text files can be read here, as of its last send; pictures and pages are not part of that copy.</p>}
        {problem && <p className="pp-note" role="alert">{problem}</p>}
        {needsAccess && <button type="button" className="pp-btn" onClick={() => void load(true)}>Allow reading the folder</button>}
        {!list && !problem && !needsAccess && <p className="pp-note">Looking through the folder...</p>}
        {list && list.files.length === 0 && <p className="pp-note">No text files, documents or pictures were found in this folder.</p>}
        {list && list.files.length > 0 && (
          <>
            <input className="pp-filter" value={filter} onChange={event => setFilter(event.target.value)} placeholder="Filter by name, for example .md" aria-label="Filter files by name" spellCheck={false} />
            {words ? (
              <>
                <ul className="fr-tree">
                  {shown.map(path => <li key={path}><button type="button" className="fr-file" onClick={() => void pick(path)}>{path}</button></li>)}
                </ul>
                {shown.length === 0 && <p className="pp-note">Nothing matches that.</p>}
              </>
            ) : <Branch nodes={tree} depth={0} open={open} toggle={toggle} pick={path => void pick(path)} />}
            {list.more && <p className="pp-note">Only the first {list.files.length} files are listed. Filter by name to find others.</p>}
          </>
        )}
      </div>
    </>
  );
}

type Loaded =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  /** `stamp`: "size:modified" when it was read (undefined where the folder has none), so a later change on disk can be seen. */
  | { status: 'text'; file: TextFile; stamp: string | null | undefined }
  | { status: 'image'; url: string };

/** One file from the folder, open. Links in a document to its sibling files open here too, with a way back. */
export function FileView({ path: first, getSource, onOpenPage, onSave }: Folder & { path: string; onSave?: (path: string, before: string, after: string) => Promise<SaveOutcome> }) {
  const [path, setPath] = useState(first);
  const [trail, setTrail] = useState<string[]>([]);
  const [reloads, setReloads] = useState(0);
  // What was read, and for which file. A new reading of the SAME file (Reload, or the file changed on disk) keeps showing the old text until the new arrives, so the page does not flash or lose its place.
  const [result, setResult] = useState<{ path: string; loaded: Loaded } | null>(null);
  const loaded: Loaded = result && result.path === path ? result.loaded : { status: 'loading' };
  const setLoaded = useCallback((next: Loaded) => setResult({ path, loaded: next }), [path]);
  const [tab, setTab] = useState<'rendered' | 'source'>('rendered');
  const [copied, setCopied] = useState(false);
  // Editing: `editing` is whether the box is open; `draft` is what was typed (null until the first keystroke, so the box shows the file as last read, and a reload before any typing just updates it).
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [editNote, setEditNote] = useState<string | null>(null);
  const [savedNote, setSavedNote] = useState(false);
  const [changedOnDisk, setChangedOnDisk] = useState(false);
  const kind = fileKind(path);
  const name = path.slice(path.lastIndexOf('/') + 1);
  const text = loaded.status === 'text' ? loaded.file.text : '';
  const boxValue = draft ?? boxText(text);
  const dirty = editing && draft !== null && draft !== boxText(text);
  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  useEffect(() => {
    let live = true;
    let made: string | null = null;
    void (async () => {
      try {
        const source = getSource();
        if (!source) throw new Error(NO_FOLDER);
        if (!(await source.access(true))) throw new Error('The browser did not allow reading the folder.');
        if (fileKind(path) === 'page') {      // an HTML page or a drawing opens as a page, in its sandbox
          if (source.kind === 'server') throw new Error(PAGES_NEED_BROWSER);
          await onOpenPage(path);
          return;
        }
        if (fileKind(path) === 'image') {
          const url = await source.readImage(path);
          if (!url) throw new Error(source.kind === 'server' ? 'Pictures are not part of the copy your runner sent.' : 'That picture could not be shown (it may be missing, hidden, or over 5 MB).');
          made = url;
          if (live) setLoaded({ status: 'image', url }); else URL.revokeObjectURL(url);
          return;
        }
        // The stamp is read BEFORE the text: a file changed in between is then seen as changed by the next check, never missed.
        const stamp = source.stamp ? await source.stamp(path) : undefined;
        const file = await source.readText(path);
        if (live) { setLoaded({ status: 'text', file, stamp }); setChangedOnDisk(false); }
      } catch (error) {
        if (live) setLoaded({ status: 'error', message: problemText(error) });
      }
    })();
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [path, reloads, getSource, onOpenPage, setLoaded]);

  // Following the file: while it is open and shown, its stamp is checked every couple of seconds (and when the tab is looked at). A change reloads it; with edits not yet saved it only says so.
  const loadedStamp = loaded.status === 'text' ? loaded.stamp : undefined;
  useEffect(() => {
    if (loadedStamp === undefined) return undefined;
    const source = getSource();
    if (!source?.stamp) return undefined;
    let live = true;
    let busy = false;
    const check = async () => {
      if (busy || document.visibilityState === 'hidden') return;
      busy = true;
      try {
        const now = await source.stamp!(path);
        if (live && now !== loadedStamp) { if (dirtyRef.current) setChangedOnDisk(true); else setReloads(count => count + 1); }
      } catch {
        // cannot be checked right now (access lapsed): the next check tries again
      } finally {
        busy = false;
      }
    };
    const timer = setInterval(() => void check(), CHECK_EVERY_MS);
    window.addEventListener('focus', check);
    return () => { live = false; clearInterval(timer); window.removeEventListener('focus', check); };
  }, [loadedStamp, path, getSource]);

  // Unsaved edits: the panel asks before anything replaces them (pagePanelStore.ts), and so does closing the tab.
  useEffect(() => { pagePanel.setUnsaved(dirty ? name : null); }, [dirty, name]);
  useEffect(() => () => pagePanel.setUnsaved(null), []);
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const here = folderOf(path);
  const resolve = useCallback((ref: string) => resolveInFolder(here, ref, isSecretName), [here]);
  const loadImage = useCallback(async (imagePath: string) => getSource()?.readImage(imagePath) ?? null, [getSource]);
  const closeEditor = () => { setEditing(false); setDraft(null); };
  const goTo = (next: string, from: string | null): boolean => {
    if (!pagePanel.confirmLeave()) return false;
    closeEditor();
    setEditNote(null);
    setSavedNote(false);
    setChangedOnDisk(false);
    if (from !== null) setTrail(previous => [...previous, from]);
    setPath(next);
    setTab('rendered');
    return true;
  };
  const openPath = useCallback((next: string) => { goTo(next, path); }, [path]);      // eslint-disable-line react-hooks/exhaustive-deps
  const back = () => {
    const previous = trail[trail.length - 1];
    if (previous === undefined) return;
    if (goTo(previous, null)) setTrail(trail.slice(0, -1));
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(editing ? boxValue : text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setLoaded({ status: 'error', message: 'Copying was blocked by the browser.' });
    }
  };

  const canEdit = editBlock(path, loaded.status === 'text' ? loaded.file : { text: '', truncated: false }, loaded.status === 'text' && getSource()?.kind === 'browser' && !!onSave);
  const startEdit = () => {
    if (loaded.status !== 'text') return;
    setEditing(true);
    setDraft(null);
    setEditNote(null);
    setSavedNote(false);
  };
  const save = async () => {
    if (!editing || draft === null || !onSave || saving || !dirty) return;
    setSaving(true);
    setEditNote(null);
    try {
      const outcome = await onSave(path, text, draft);
      if (outcome.ok) {
        closeEditor();
        setSavedNote(true);
        setChangedOnDisk(false);
        setReloads(count => count + 1);
      } else {
        setEditNote(saveFailure(outcome.errors));
      }
    } catch (error) {
      setEditNote(saveFailure([problemText(error)]));
    } finally {
      setSaving(false);
    }
  };
  const discard = () => {
    if (dirty && !window.confirm('Discard your unsaved changes?')) return;
    closeEditor();
    setEditNote(null);
    setChangedOnDisk(false);
  };
  const loadNewVersion = () => {
    if (!window.confirm('Replace what is in the box with the file as it is on disk now? Your unsaved changes will be lost.')) return;
    closeEditor();
    setEditNote(null);
    setChangedOnDisk(false);
    setReloads(count => count + 1);
  };

  const split = useMemo(() => (kind === 'markdown' ? splitFrontMatter(text) : { front: null, body: text }), [kind, text]);
  const fromRunner = getSource()?.kind === 'server';
  return (
    <>
      <header className="pp-head">
        <span className="pp-title" title={path}>{name}{dirty ? ' •' : ''}</span>
        {kind === 'markdown' && loaded.status === 'text' && !editing && (
          <span className="pp-tabs" role="group" aria-label="Show the document or its source">
            <button type="button" aria-pressed={tab === 'rendered'} onClick={() => setTab('rendered')}>Rendered</button>
            <button type="button" aria-pressed={tab === 'source'} onClick={() => setTab('source')}>Source</button>
          </span>
        )}
        <CloseButton />
      </header>
      <div className="pp-bar">
        {trail.length > 0 && <button type="button" className="pp-btn" onClick={back}>Back</button>}
        <span className="pp-path">{path}</span>
        {loaded.status === 'text' && !editing && canEdit.allowed && <button type="button" className="pp-btn" onClick={startEdit}>Edit</button>}
        {editing && <button type="button" className="pp-btn pp-run" disabled={!dirty || saving} onClick={() => void save()}>{saving ? 'Saving...' : 'Save'}</button>}
        {editing && <button type="button" className="pp-btn" disabled={saving} onClick={discard}>{dirty ? 'Discard' : 'Done'}</button>}
        {loaded.status === 'text' && <button type="button" className="pp-btn" onClick={() => void copy()}>{copied ? 'Copied!' : 'Copy'}</button>}
        {!editing && <button type="button" className="pp-btn" onClick={() => setReloads(count => count + 1)} title={fromRunner ? 'Read the file again from the server' : 'Read the file again from disk'}>{fromRunner ? 'Reload' : 'Reload from disk'}</button>}
        <button type="button" className="pp-btn" onClick={pagePanel.openBrowse}>All files</button>
      </div>

      {fromRunner && loaded.status === 'text' && <p className="pp-note">Sent by your runner, as of its last send. Read-only here.</p>}
      {loaded.status === 'text' && !editing && !canEdit.allowed && canEdit.why && <p className="pp-note">{canEdit.why}</p>}
      {savedNote && !editing && <p className="pp-note">Saved. To take it back, use "Undo last applied edit" in the folder menu.</p>}
      {changedOnDisk && editing && (
        <p className="pp-note pp-warn" role="alert">
          This file changed on disk after you opened it, so saving will be refused rather than overwrite it. Copy your text if you want to keep it, then{' '}
          <button type="button" className="pp-linkish" onClick={loadNewVersion}>load the new version</button>.
        </p>
      )}
      {editNote && <p className="pp-note pp-warn" role="alert">{editNote}</p>}
      {loaded.status === 'loading' && <p className="pp-note">Opening the file...</p>}
      {loaded.status === 'error' && <p className="pp-note pp-warn" role="alert">{loaded.message}</p>}
      {loaded.status === 'text' && loaded.file.truncated && (
        <p className="pp-note pp-warn">This file is {sizeText(loaded.file.size)}, so only the first {sizeText(MAX_READ_BYTES)} is shown.</p>
      )}
      {loaded.status === 'image' && <div className="fr-scroll fr-imagebox"><img className="fr-img" src={loaded.url} alt={name} /></div>}
      {editing && (
        <textarea
          className="fr-edit"
          value={boxValue}
          onChange={event => setDraft(event.target.value)}
          onKeyDown={event => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); void save(); } }}
          aria-label={`Edit ${name}`}
          spellCheck={false}
          autoFocus
        />
      )}
      {loaded.status === 'text' && !editing && (
        <div className="fr-scroll">
          {kind === 'markdown' && tab === 'rendered' ? (
            <>
              {split.front !== null && (
                <details className="fr-front">
                  <summary>Front matter</summary>
                  <pre>{split.front}</pre>
                </details>
              )}
              <MarkdownFile key={path} text={split.body} resolve={resolve} openPath={openPath} loadImage={loadImage} />
            </>
          ) : kind === 'markdown' || kind === 'code' ? (
            <CodeView language={kind === 'markdown' ? 'markdown' : languageOf(path)} code={text} />
          ) : <pre className="fr-plain">{text}</pre>}
        </div>
      )}
    </>
  );
}
