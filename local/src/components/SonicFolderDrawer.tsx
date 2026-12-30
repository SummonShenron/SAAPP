import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type SonicFolder, type SonicFolderItem } from '../api';
import { MEMORY_SAVED_EVENT, afterReload, editorState, tabDownloadName } from './sonicFolderCore';
import CuriosityFile from './CuriosityFile';
import type { CuriosityPage } from './curiosityCore';
import { PROJECT_FILES_CHANGED_EVENT, listProjectSonic, projectDownloadName, readProjectSonicFile, type ProjectSonicFile } from './projectSonic';
import { hasReadPermission, isSecretName, loadFolderHandle, type FsDirectoryHandle } from '../localWorkspace';
import './__styles__/SonicFolderDrawer.css';

const MEMORY = 'memory.md';
const CURIOSITY = 'curiosity.md';

interface SonicFolderDrawerProps {
  onClose: () => void;
}

/**
 * Sonic's own .sonic folder (backend/utils/sonic_folder.py), opened from the folder icon in the top bar: memory.md, which the person reads and edits, the notes files in notes/ (longer topics memory.md
 * points to; edited like memory.md, each over its own revision), the practice tabs Sonic saved in tabs/ (they read,
 * copy, download and delete them), and the throwaway scratch files of their conversations, which they read and delete. None of that is in their project.
 * Below them, read only, the `.sonic/` folder of their CONNECTED project (components/projectSonic.ts): the files Sonic writes there through an edit card, read live from the folder the browser holds.
 */
const PROJECT_PREFIX = 'project:';

/** A notes file's text as it is being edited, and the revision it started from. */
interface NoteDraft { draft: string; saved: string; rev: number; changedUnderneath: boolean }

type ProjectState =
  | { status: 'checking' }
  | { status: 'none' }                                   // no folder connected, or it has no .sonic folder
  | { status: 'needs-permission' }
  | { status: 'ok'; files: ProjectSonicFile[]; truncated: boolean }
  | { status: 'error' };

/** A folder header in the drawer that expands or collapses its files. */
function GroupHeader({ label, id, expanded, onToggle }: { label: string; id: string; expanded: boolean; onToggle: (id: string) => void }) {
  return (
    <button type="button" className="sonic-folder-group sonic-folder-group-toggle" aria-expanded={expanded} onClick={() => onToggle(id)}>
      <span className="sonic-folder-caret" aria-hidden="true">{expanded ? '▾' : '▸'}</span>{label}
    </button>
  );
}

export default function SonicFolderDrawer({ onClose }: SonicFolderDrawerProps) {
  const [folder, setFolder] = useState<SonicFolder | null>(null);
  const [curiosity, setCuriosity] = useState<CuriosityPage | null>(null);
  const [open, setOpen] = useState<string>(MEMORY);          // memory.md, or a scratch file's or tab's id
  const [editor, setEditor] = useState({ draft: '', saved: '', rev: 0 });
  const [changedUnderneath, setChangedUnderneath] = useState(false);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [project, setProject] = useState<ProjectState>({ status: 'checking' });
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());          // group keys whose files are hidden; empty means all expanded
  const toggleGroup = (key: string) => setCollapsed(prev => {
    const next = new Set(prev);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const [projectFile, setProjectFile] = useState<{ path: string; text: string; problem: string } | null>(null);
  const [noteDrafts, setNoteDrafts] = useState<Record<string, NoteDraft>>({});          // by file id; made when a file is first typed in, so an untouched one always shows the newest text
  const noteDraftsRef = useRef(noteDrafts);
  const editorRef = useRef(editor);
  const handleRef = useRef<FsDirectoryHandle | null>(null);
  useEffect(() => { editorRef.current = editor; }, [editor]);
  useEffect(() => { noteDraftsRef.current = noteDrafts; }, [noteDrafts]);

  /** Reads the connected project's .sonic/ folder. `ask` is true only from a click: the browser shows its permission prompt only then. */
  const loadProject = useCallback(async (ask = false) => {
    try {
      const handle = handleRef.current ?? (await loadFolderHandle());
      handleRef.current = handle;
      if (!handle) { setProject({ status: 'none' }); return; }
      if (!(await hasReadPermission(handle, ask))) { setProject({ status: 'needs-permission' }); return; }
      const listing = await listProjectSonic(handle, isSecretName);
      setProject(listing.status === 'ok' && listing.files.length > 0 ? listing : { status: 'none' });
    } catch {
      setProject({ status: 'error' });
    }
  }, []);

  const openProjectFile = useCallback(async (path: string) => {
    setOpen(PROJECT_PREFIX + path);
    setStatus('');
    setError('');
    setProjectFile({ path, text: '', problem: '' });
    const handle = handleRef.current;
    if (!handle) return;
    try {
      const result = await readProjectSonicFile(handle, path, isSecretName);
      setProjectFile({ path, text: result.ok ? result.text : '', problem: result.ok ? '' : result.reason });
    } catch {
      setProjectFile({ path, text: '', problem: 'Could not read this file.' });
    }
  }, []);

  const load = useCallback(async (discard = false) => {
    try {
      const data = await api.getSonicFolder();
      const next = { text: data.memory.text, rev: data.memory.rev };
      const merged = afterReload(discard ? { draft: '', saved: '', rev: 0 } : editorRef.current, next);
      setFolder(data);
      setNoteDrafts(prev => {
        const kept: Record<string, NoteDraft> = {};
        for (const item of data.notes ?? []) {
          const old = prev[item.id];
          if (old && !discard) kept[item.id] = afterReload(old, { text: item.text, rev: item.rev });          // text they have not saved is never replaced
        }
        return kept;
      });
      setEditor({ draft: merged.draft, saved: merged.saved, rev: merged.rev });
      setChangedUnderneath(merged.changedUnderneath);
      setError('');
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not open the folder.');
    }
  }, []);

  // beside the folder, not part of it: when it cannot be had (not an admin, or the request fails), the rest of the folder still opens
  useEffect(() => { api.getCuriosity().then(setCuriosity).catch(() => setCuriosity(null)); }, []);

  useEffect(() => {
    void load();
    void loadProject();
    const reload = () => { void load(); };
    const reloadProject = () => { void loadProject(); };
    window.addEventListener(MEMORY_SAVED_EVENT, reload);
    window.addEventListener(PROJECT_FILES_CHANGED_EVENT, reloadProject);
    return () => {
      window.removeEventListener(MEMORY_SAVED_EVENT, reload);
      window.removeEventListener(PROJECT_FILES_CHANGED_EVENT, reloadProject);
    };
  }, [load, loadProject]);

  const limit = folder?.limits.max_memory ?? 0;
  const state = editorState(editor.draft, editor.saved, limit, saving);

  const close = useCallback(() => {
    const now = editorRef.current;
    const memoryUnsaved = now.draft !== now.saved;
    const noteUnsaved = Object.values(noteDraftsRef.current).some(d => d.draft !== d.saved);
    if (memoryUnsaved && !window.confirm('Close without saving your changes to memory.md?')) return;
    if (noteUnsaved && !window.confirm('Close without saving your changes to a notes file?')) return;
    onClose();
  }, [onClose]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [close]);

  const save = async () => {
    if (!state.canSave) return;
    setSaving(true);
    setError('');
    setStatus('');
    const draft = editor.draft;
    try {
      const result = await api.saveSonicMemory(draft, editor.rev, 'editor');
      setEditor(now => ({ draft: now.draft === draft ? result.text : now.draft, saved: result.text, rev: result.rev }));
      setChangedUnderneath(false);
      setStatus('Saved.');
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not save memory.md.');
      void load();          // when it was refused as out of date, this is what shows the "load the newest" choice
    } finally {
      setSaving(false);
    }
  };

  const loadNewest = () => {
    if (!window.confirm('Replace your unsaved text with the newest version of memory.md?')) return;
    void load(true);
  };

  const draftOf = (item: SonicFolderItem, from: Record<string, NoteDraft> = noteDrafts): NoteDraft =>
    from[item.id] ?? { draft: item.text, saved: item.text, rev: item.rev, changedUnderneath: false };

  const typeInNote = (item: SonicFolderItem, text: string) => {
    setNoteDrafts(now => ({ ...now, [item.id]: { ...draftOf(item, now), draft: text } }));
    setStatus('');
  };

  const saveNote = async (item: SonicFolderItem) => {
    const d = draftOf(item, noteDraftsRef.current);
    if (!editorState(d.draft, d.saved, folder?.limits.max_topic_chars ?? 0, saving).canSave) return;
    if (!d.draft.trim() && !window.confirm(`Saving an empty file deletes notes/${item.title}. Delete it?`)) return;
    setSaving(true);
    setError('');
    setStatus('');
    try {
      const result = await api.saveSonicMemory(d.draft, d.rev, 'editor', item.title);
      if (result.rev === 0) {          // an empty file is removed
        setFolder(now => (now ? { ...now, notes: now.notes.filter(n => n.id !== item.id) } : now));
        setNoteDrafts(now => Object.fromEntries(Object.entries(now).filter(([id]) => id !== item.id)));
        setOpen(MEMORY);
      } else {
        setFolder(now => (now ? { ...now, notes: now.notes.map(n => (n.id === item.id ? { ...n, text: result.text, rev: result.rev } : n)) } : now));
        setNoteDrafts(now => {
          const typed = draftOf(item, now).draft;
          return { ...now, [item.id]: { draft: typed === d.draft ? result.text : typed, saved: result.text, rev: result.rev, changedUnderneath: false } };
        });
        setStatus('Saved.');
      }
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not save that file.');
      void load();          // when it was refused as out of date, this shows the "load the newest" choice
    } finally {
      setSaving(false);
    }
  };

  const loadNewestNote = (item: SonicFolderItem) => {
    if (!window.confirm(`Replace your unsaved text with the newest version of notes/${item.title}?`)) return;
    setNoteDrafts(now => Object.fromEntries(Object.entries(now).filter(([id]) => id !== item.id)));
    void load();
  };

  const removeItem = async (id: string, title: string) => {
    if (!window.confirm(`Delete "${title}"? This cannot be undone.`)) return;
    try {
      await api.deleteSonicItem(id);
      setFolder(now => (now ? { ...now, scratch: now.scratch.filter(f => f.id !== id), tabs: now.tabs.filter(f => f.id !== id), notes: (now.notes ?? []).filter(f => f.id !== id) } : now));
      setNoteDrafts(now => Object.fromEntries(Object.entries(now).filter(([key]) => key !== id)));
      setOpen(MEMORY);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not delete that.');
    }
  };

  const copyTab = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setStatus('Copied.');
      setError('');
    } catch {
      setError('Could not copy. Select the text and copy it by hand.');
    }
  };

  const downloadTab = (title: string, text: string, fileName = tabDownloadName(title)) => {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const scratch = folder?.scratch ?? [];
  const tabs = folder?.tabs ?? [];
  const notes = folder?.notes ?? [];
  const topic = notes.find(f => f.id === open);
  const file = scratch.find(f => f.id === open) ?? tabs.find(f => f.id === open);
  const projectFiles = project.status === 'ok' ? project.files : [];
  const projectMemoryFiles = projectFiles.filter(f => f.path.startsWith('memory/'));
  const projectOtherFiles = projectFiles.filter(f => !f.path.startsWith('memory/'));
  const viewingProject = open.startsWith(PROJECT_PREFIX) && projectFile !== null && open === PROJECT_PREFIX + projectFile.path;

  return (
    <div className="sonic-folder-backdrop" onClick={close}>
      <div className="sonic-folder" role="dialog" aria-modal="true" aria-labelledby="sonic-folder-title" data-help="folder.drawer" onClick={event => event.stopPropagation()}>
        <div className="sonic-folder-head">
          <h2 id="sonic-folder-title">.sonic</h2>
          <span className="sonic-folder-sub">Sonic's own folder, kept in SAAPP, and below it the .sonic folder of your connected project (read only).</span>
          <button type="button" className="sonic-folder-close" onClick={close} aria-label="Close">×</button>
        </div>

        {!folder && !error && <div className="sonic-folder-empty">Opening...</div>}
        {!folder && error && <div className="sonic-folder-error" role="alert">{error}</div>}

        {folder && (
          <div className="sonic-folder-body">
            <nav className="sonic-folder-files" aria-label="Files" data-help="folder.files">
              <button type="button" className="sonic-folder-file" aria-pressed={open === MEMORY} onClick={() => setOpen(MEMORY)}>{MEMORY}</button>
              {curiosity?.available && <button type="button" className="sonic-folder-file" aria-pressed={open === CURIOSITY} onClick={() => setOpen(CURIOSITY)}>{CURIOSITY}</button>}
              {notes.length > 0 && <GroupHeader label="notes/" id="notes" expanded={!collapsed.has('notes')} onToggle={toggleGroup} />}
              {!collapsed.has('notes') && notes.map(f => (
                <button type="button" key={f.id} className="sonic-folder-file sonic-folder-nested" aria-pressed={open === f.id} onClick={() => { setOpen(f.id); setStatus(''); setError(''); }}>
                  {f.title}{draftOf(f).draft !== draftOf(f).saved ? ' •' : ''}
                </button>
              ))}
              {tabs.length > 0 && <GroupHeader label="tabs/" id="tabs" expanded={!collapsed.has('tabs')} onToggle={toggleGroup} />}
              {!collapsed.has('tabs') && tabs.map(f => (
                <button type="button" key={f.id} className="sonic-folder-file sonic-folder-nested" aria-pressed={open === f.id} onClick={() => { setOpen(f.id); setStatus(''); setError(''); }}>{f.title}</button>
              ))}
              {scratch.length > 0 && <GroupHeader label="scratch/" id="scratch" expanded={!collapsed.has('scratch')} onToggle={toggleGroup} />}
              {!collapsed.has('scratch') && scratch.map(f => (
                <button type="button" key={f.id} className="sonic-folder-file sonic-folder-nested" aria-pressed={open === f.id} onClick={() => setOpen(f.id)}>{f.title}</button>
              ))}
              {project.status === 'needs-permission' && (
                <>
                  <div className="sonic-folder-group">your project's .sonic/</div>
                  <p className="sonic-folder-note">The browser needs your OK to read your connected folder.</p>
                  <button type="button" className="sonic-folder-btn" onClick={() => { void loadProject(true); }}>Allow reading</button>
                </>
              )}
              {project.status === 'error' && (
                <>
                  <div className="sonic-folder-group">your project's .sonic/</div>
                  <p className="sonic-folder-note">Could not read your connected folder.</p>
                  <button type="button" className="sonic-folder-btn" onClick={() => { void loadProject(); }}>Try again</button>
                </>
              )}
              {projectFiles.length > 0 && <GroupHeader label="your project's .sonic/" id="project" expanded={!collapsed.has('project')} onToggle={toggleGroup} />}
              {!collapsed.has('project') && projectOtherFiles.map(f => (
                <button type="button" key={f.path} className="sonic-folder-file sonic-folder-nested" aria-pressed={open === PROJECT_PREFIX + f.path} onClick={() => { void openProjectFile(f.path); }}>{f.path}</button>
              ))}
              {projectMemoryFiles.length > 0 && !collapsed.has('project') && <GroupHeader label="memory/" id="project-memory" expanded={!collapsed.has('project-memory')} onToggle={toggleGroup} />}
              {!collapsed.has('project') && !collapsed.has('project-memory') && projectMemoryFiles.map(f => (
                <button type="button" key={f.path} className="sonic-folder-file sonic-folder-nested" aria-pressed={open === PROJECT_PREFIX + f.path} onClick={() => { void openProjectFile(f.path); }}>{f.path}</button>
              ))}
              {project.status === 'ok' && project.truncated && <p className="sonic-folder-note">Only the first {projectFiles.length} files are listed.</p>}
            </nav>

            {open === CURIOSITY && curiosity ? (
              <CuriosityFile page={curiosity} onChange={setCuriosity} />
            ) : viewingProject && projectFile ? (
              <div className="sonic-folder-view">
                <p className="sonic-folder-note">A file in your project's .sonic folder (<code>.sonic/{projectFile.path}</code>). Read only here: Sonic changes it through an edit card, and you can change it in your editor.</p>
                {projectFile.problem
                  ? <div className="sonic-folder-error" role="alert">{projectFile.problem}</div>
                  : <pre className="sonic-folder-code">{projectFile.text}</pre>}
                <div className="sonic-folder-actions">
                  {status && <span className="sonic-folder-status" role="status">{status}</span>}
                  <button type="button" className="sonic-folder-btn" disabled={!!projectFile.problem} onClick={() => { void copyTab(projectFile.text); }}>Copy</button>
                  <button type="button" className="sonic-folder-btn" disabled={!!projectFile.problem} onClick={() => downloadTab(projectFile.path, projectFile.text, projectDownloadName(projectFile.path))}>Download</button>
                </div>
                {error && <div className="sonic-folder-error" role="alert">{error}</div>}
              </div>
            ) : topic ? (() => {
              const d = draftOf(topic);
              const limitHere = folder.limits.max_topic_chars;
              const st = editorState(d.draft, d.saved, limitHere, saving);
              return (
                <div className="sonic-folder-view">
                  <p className="sonic-folder-note">
                    A notes file Sonic keeps for you in SAAPP: the detail <code>memory.md</code> points to. Yours to edit. Sonic reads it when a message bears on it. Saving it empty deletes it.
                  </p>
                  <textarea
                    className="sonic-folder-editor" value={d.draft} aria-label={`notes/${topic.title}`} spellCheck data-help="folder.memory"
                    onChange={e => typeInNote(topic, e.target.value)}
                  />
                  {d.changedUnderneath && (
                    <div className="sonic-folder-error" role="alert">
                      This file changed while you were editing, so your text has not been saved over it. Copy what you want to keep, then
                      <button type="button" className="sonic-folder-link" onClick={() => loadNewestNote(topic)}>load the newest version</button>.
                    </div>
                  )}
                  <div className="sonic-folder-actions">
                    <span className={`sonic-folder-count${st.tooLong ? ' too-long' : ''}`}>{d.draft.length.toLocaleString()} / {limitHere.toLocaleString()}</span>
                    {status && !st.dirty && <span className="sonic-folder-status" role="status">{status}</span>}
                    <button type="button" className="sonic-folder-btn" disabled={!st.dirty || saving} onClick={() => { setNoteDrafts(now => ({ ...now, [topic.id]: { ...d, draft: d.saved } })); setError(''); }}>Revert</button>
                    <button type="button" className="sonic-folder-btn" onClick={() => { void removeItem(topic.id, topic.title); }}>Delete</button>
                    <button type="button" className="sonic-folder-btn sonic-folder-primary" disabled={!st.canSave} onClick={() => { void saveNote(topic); }}>{saving ? 'Saving...' : 'Save'}</button>
                  </div>
                  {error && <div className="sonic-folder-error" role="alert">{error}</div>}
                </div>
              );
            })() : file ? (
              <div className="sonic-folder-view">
                {file.kind === 'tab' ? (
                  <p className="sonic-folder-note">A practice tab Sonic saved for you. It stays here until you delete it. Copy it, or download it as a text file.</p>
                ) : (
                  <p className="sonic-folder-note">A throwaway file from one conversation. It is removed with that conversation, or {folder.limits.scratch_days} days after its last change.</p>
                )}
                <pre className="sonic-folder-code">{file.text}</pre>
                <div className="sonic-folder-actions">
                  {file.kind === 'tab' && status && <span className="sonic-folder-status" role="status">{status}</span>}
                  {file.kind === 'tab' && <button type="button" className="sonic-folder-btn" onClick={() => { void copyTab(file.text); }}>Copy</button>}
                  {file.kind === 'tab' && <button type="button" className="sonic-folder-btn" onClick={() => downloadTab(file.title, file.text)}>Download</button>}
                  <button type="button" className="sonic-folder-btn" onClick={() => { void removeItem(file.id, file.title); }}>Delete</button>
                </div>
                {error && <div className="sonic-folder-error" role="alert">{error}</div>}
              </div>
            ) : (
              <div className="sonic-folder-view">
                <p className="sonic-folder-note">
                  Yours to edit. Sonic sees the first {folder.limits.top_chars.toLocaleString()} characters with your messages, so put what matters most at the top, and reads the rest when it needs to.
                  Longer detail can live in a notes file (notes/) with a line here that points to it.
                </p>
                <textarea
                  className="sonic-folder-editor" value={editor.draft} aria-label="memory.md" spellCheck data-help="folder.memory"
                  placeholder={'# Memory\n\nWhat you want Sonic to keep. You can also ask it to add a note.'}
                  onChange={e => { setEditor(now => ({ ...now, draft: e.target.value })); setStatus(''); }}
                />
                {changedUnderneath && (
                  <div className="sonic-folder-error" role="alert">
                    memory.md changed while you were editing, so your text has not been saved over it. Copy what you want to keep, then
                    <button type="button" className="sonic-folder-link" onClick={loadNewest}>load the newest version</button>.
                  </div>
                )}
                <div className="sonic-folder-actions">
                  <span className={`sonic-folder-count${state.tooLong ? ' too-long' : ''}`}>{editor.draft.length.toLocaleString()} / {limit.toLocaleString()}</span>
                  {status && !state.dirty && <span className="sonic-folder-status" role="status">{status}</span>}
                  <button type="button" className="sonic-folder-btn" disabled={!state.dirty || saving} onClick={() => { setEditor(now => ({ ...now, draft: now.saved })); setError(''); }}>Revert</button>
                  <button type="button" className="sonic-folder-btn sonic-folder-primary" disabled={!state.canSave} onClick={() => { void save(); }}>{saving ? 'Saving...' : 'Save'}</button>
                </div>
                {error && <div className="sonic-folder-error" role="alert">{error}</div>}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
