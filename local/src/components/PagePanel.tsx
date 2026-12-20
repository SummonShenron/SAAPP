import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Icon from './icons';
import { pagePanel, type PanelContent, type ShownPage } from './pagePanelStore';
import { SANDBOX, asksForOutside, downloadName, frameDocument, hasScripts, pageTitle, previewPage, runPage, type PageMode } from '../pageSandbox';
import { listPageFiles, readPage } from '../localPages';
import { FileView, FolderBrowser, type SaveOutcome } from './FileReader';
import type { FolderSource } from '../folderSource';
import { hasReadPermission, isSecretName, type FsDirectoryHandle } from '../localWorkspace';
import './__styles__/PagePanel.css';

interface Props {
  content: PanelContent;
  scheme: 'light' | 'dark';
  /** The connected folder, or null when none is. Read when needed, so a folder connected after the panel opened is found. */
  getFolder: () => FsDirectoryHandle | null;
  /** What the file reader reads: the folder in this browser, or the copy of one the person's runner sent (null when there is neither). Read when needed. */
  getSource: () => FolderSource | null;
  /** Saves an edit made in the reader through the same apply as Sonic's edits (undefined where this browser holds no folder to write to). */
  onSave?: (path: string, before: string, after: string) => Promise<SaveOutcome>;
}

const NO_FOLDER = 'Connect a folder first (Connection, in the side column).';

async function openFromFolder(handle: FsDirectoryHandle, path: string): Promise<void> {
  const page = await readPage(handle, path, isSecretName);
  pagePanel.open({
    kind: page.kind,
    source: page.source,
    title: pageTitle(page.source, path.split('/').pop()),
    folder: { path, included: page.included, missing: page.missing, note: page.note },
  });
}

function problemText(error: unknown): string {
  return error instanceof Error && error.message ? error.message : 'That did not work. Reconnect the folder and try again.';
}

const CloseButton = () => (
  <button type="button" className="pp-icon" onClick={pagePanel.close} aria-label="Close the page" title="Close (Esc)"><Icon name="close" size={16} /></button>
);

/** The pages in the connected folder, to pick one from. */
function FolderPages({ getFolder }: { getFolder: Props['getFolder'] }) {
  const [list, setList] = useState<{ files: string[]; more: boolean } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [needsAccess, setNeedsAccess] = useState(false);
  const [filter, setFilter] = useState('');

  const load = useCallback(async (ask: boolean) => {
    const handle = getFolder();
    if (!handle) { setProblem(NO_FOLDER); return; }
    try {
      if (!(await hasReadPermission(handle, ask))) { setNeedsAccess(true); return; }
      setNeedsAccess(false);
      setProblem(null);
      setList(await listPageFiles(handle));
    } catch (error) {
      setProblem(problemText(error));
    }
  }, [getFolder]);

  // Once, when the list opens.
  const loaded = useRef(false);
  useEffect(() => {
    if (loaded.current) return;
    loaded.current = true;
    void load(false);
  }, [load]);

  const open = async (path: string) => {
    const handle = getFolder();
    if (!handle) { setProblem(NO_FOLDER); return; }
    try {
      if (!(await hasReadPermission(handle, true))) { setNeedsAccess(true); return; }
      await openFromFolder(handle, path);
    } catch (error) {
      setProblem(problemText(error));
    }
  };

  const shown = list?.files.filter(path => path.toLowerCase().includes(filter.trim().toLowerCase())) ?? [];
  return (
    <>
      <header className="pp-head">
        <span className="pp-title">Pages in your folder</span>
        <CloseButton />
      </header>
      <div className="pp-files">
        {problem && <p className="pp-note" role="alert">{problem}</p>}
        {needsAccess && <button type="button" className="pp-btn" onClick={() => void load(true)}>Allow reading the folder</button>}
        {!list && !problem && !needsAccess && <p className="pp-note">Looking for pages...</p>}
        {list && list.files.length === 0 && <p className="pp-note">No .html or .svg files were found in this folder.</p>}
        {list && list.files.length > 0 && (
          <>
            <input className="pp-filter" value={filter} onChange={e => setFilter(e.target.value)} placeholder="Filter by name" aria-label="Filter pages by name" spellCheck={false} />
            <ul>
              {shown.map(path => <li key={path}><button type="button" onClick={() => void open(path)}>{path}</button></li>)}
            </ul>
            {list.more && <p className="pp-note">Only the first {list.files.length} are listed.</p>}
          </>
        )}
      </div>
    </>
  );
}

function Page({ page, scheme, getFolder }: { page: ShownPage; scheme: Props['scheme']; getFolder: Props['getFolder'] }) {
  // Every opening starts with scripts off: this component is remounted for each one (keyed by page.id).
  const [mode, setMode] = useState<PageMode>('preview');
  const [tab, setTab] = useState<'page' | 'source'>('page');
  const [runs, setRuns] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const { source, kind, title, folder } = page;

  const frame = useMemo(
    () => frameDocument(mode === 'run' ? runPage(source, kind) : previewPage(source, kind), mode, scheme),
    [mode, source, kind, scheme],
  );
  const runnable = hasScripts(source);

  const download = () => {
    const url = URL.createObjectURL(new Blob([source], { type: kind === 'svg' ? 'image/svg+xml' : 'text/html' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = downloadName(title, kind);
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(source);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setProblem('Copying was blocked by the browser.');
    }
  };

  const reload = async () => {
    const handle = getFolder();
    if (!folder || !handle) { setProblem(NO_FOLDER); return; }
    try {
      if (!(await hasReadPermission(handle, true))) { setProblem('The browser did not allow reading the folder.'); return; }
      await openFromFolder(handle, folder.path);
    } catch (error) {
      setProblem(problemText(error));
    }
  };

  return (
    <>
      <header className="pp-head">
        <span className="pp-title" title={folder?.path ?? title}>{title}</span>
        <span className="pp-tabs" role="group" aria-label="Show the page or its source">
          <button type="button" aria-pressed={tab === 'page'} onClick={() => setTab('page')}>Page</button>
          <button type="button" aria-pressed={tab === 'source'} onClick={() => setTab('source')}>Source</button>
        </span>
        <button type="button" className="pp-icon" onClick={download} aria-label="Download the page" title="Download"><Icon name="download" size={16} /></button>
        <CloseButton />
      </header>

      {folder && (
        <div className="pp-bar">
          <span className="pp-path">{folder.path}</span>
          <button type="button" className="pp-btn" onClick={() => void reload()}>Reload from disk</button>
          <button type="button" className="pp-btn" onClick={pagePanel.openFiles}>Other pages</button>
          <button type="button" className="pp-btn" onClick={pagePanel.openBrowse}>All files</button>
        </div>
      )}
      {runnable && tab === 'page' && (
        <div className="pp-bar">
          {mode === 'preview' ? (
            <>
              <button type="button" className="pp-btn pp-run" onClick={() => setMode('run')}>Run</button>
              <span className="pp-why">Scripts are off. A running page can't see your account or this app, but one written to misbehave could send out what is inside it.</span>
            </>
          ) : (
            <>
              <button type="button" className="pp-btn" onClick={() => setRuns(n => n + 1)}>Restart</button>
              <button type="button" className="pp-btn" onClick={() => setMode('preview')}>Stop</button>
              <span className="pp-why">Running.</span>
            </>
          )}
        </div>
      )}
      {asksForOutside(source) && <p className="pp-note pp-warn">This page asks for files from the internet. Those are blocked here, so parts of it may be missing.</p>}
      {folder?.note && <p className="pp-note pp-warn">{folder.note}</p>}
      {folder && (folder.included.length > 0 || folder.missing.length > 0) && (
        <details className="pp-included">
          <summary>{folder.included.length} file{folder.included.length === 1 ? '' : 's'} from your folder written in{folder.missing.length > 0 ? `, ${folder.missing.length} left out` : ''}</summary>
          <ul>
            {folder.included.map(path => <li key={path}>{path}</li>)}
            {folder.missing.map(path => <li key={`missing-${path}`} className="pp-missing">{path} (left out)</li>)}
          </ul>
        </details>
      )}
      {problem && <p className="pp-note pp-warn" role="alert">{problem}</p>}

      {tab === 'page' ? (
        // The key makes a new frame whenever the way it is shown changes, so the sandbox is in place before anything loads. Never add allow-same-origin here.
        <iframe key={`${mode}-${runs}-${scheme}`} className="pp-frame" title={title} sandbox={SANDBOX[mode]} srcDoc={frame} />
      ) : (
        <div className="pp-source">
          <button type="button" className="pp-btn pp-copy" onClick={() => void copy()}>{copied ? 'Copied!' : 'Copy'}</button>
          <pre>{source}</pre>
        </div>
      )}
    </>
  );
}

/**
 * The page panel: a blade at the right of the page showing an HTML page or drawing, from a reply or from the connected folder. How the page is kept away from the app is in pageSandbox.ts.
 */
export const PagePanel: React.FC<Props> = ({ content, scheme, getFolder, getSource, onSave }) => {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') pagePanel.close(); };      // with unsaved edits the store asks first
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  // A page chosen in the reader opens here, in the sandbox (the reader never runs one).
  const openPage = useCallback(async (path: string) => {
    // A page is drawn from a folder read in this browser; a folder a runner sent holds text files only, so its pages are not here.
    if (getSource()?.kind === 'server') throw new Error('Pages open from a folder connected in this browser. This folder was sent by your runner, so only its text files can be read here.');
    const handle = getFolder();
    if (!handle) throw new Error(NO_FOLDER);
    if (!(await hasReadPermission(handle, true))) throw new Error('The browser did not allow reading the folder.');
    await openFromFolder(handle, path);
  }, [getFolder, getSource]);

  return (
    <aside className="page-panel" role="dialog" aria-label={content.view === 'browse' || content.view === 'file' ? 'Files' : 'Page'}>
      {content.view === 'files' ? <FolderPages getFolder={getFolder} />
        : content.view === 'browse' ? <FolderBrowser getSource={getSource} onOpenPage={openPage} />
          : content.view === 'file' ? <FileView key={content.id} path={content.path} getSource={getSource} onOpenPage={openPage} onSave={onSave} />
            : <Page key={content.id} page={content} scheme={scheme} getFolder={getFolder} />}
    </aside>
  );
};

export default PagePanel;
