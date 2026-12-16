import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type SonicFolder } from '../api';
import { MEMORY_SAVED_EVENT, afterReload, editorState, tabDownloadName } from './sonicFolderCore';
import './__styles__/SonicFolderDrawer.css';

const MEMORY = 'memory.md';

interface SonicFolderDrawerProps {
  onClose: () => void;
}

/**
 * Sonic's own .sonic folder (backend/utils/sonic_folder.py), opened from the folder icon in the top bar: memory.md, which the person reads and edits, the practice tabs Sonic saved in tabs/ (they read,
 * copy, download and delete them), and the throwaway scratch files of their conversations, which they read and delete. None of it is in their project.
 */
export default function SonicFolderDrawer({ onClose }: SonicFolderDrawerProps) {
  const [folder, setFolder] = useState<SonicFolder | null>(null);
  const [open, setOpen] = useState<string>(MEMORY);          // memory.md, or a scratch file's or tab's id
  const [editor, setEditor] = useState({ draft: '', saved: '', rev: 0 });
  const [changedUnderneath, setChangedUnderneath] = useState(false);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const editorRef = useRef(editor);
  useEffect(() => { editorRef.current = editor; }, [editor]);

  const load = useCallback(async (discard = false) => {
    try {
      const data = await api.getSonicFolder();
      const next = { text: data.memory.text, rev: data.memory.rev };
      const merged = afterReload(discard ? { draft: '', saved: '', rev: 0 } : editorRef.current, next);
      setFolder(data);
      setEditor({ draft: merged.draft, saved: merged.saved, rev: merged.rev });
      setChangedUnderneath(merged.changedUnderneath);
      setError('');
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not open the folder.');
    }
  }, []);

  useEffect(() => {
    void load();
    const reload = () => { void load(); };
    window.addEventListener(MEMORY_SAVED_EVENT, reload);
    return () => window.removeEventListener(MEMORY_SAVED_EVENT, reload);
  }, [load]);

  const limit = folder?.limits.max_memory ?? 0;
  const state = editorState(editor.draft, editor.saved, limit, saving);

  const close = useCallback(() => {
    const now = editorRef.current;
    if (now.draft !== now.saved && !window.confirm('Close without saving your changes to memory.md?')) return;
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

  const removeItem = async (id: string, title: string) => {
    if (!window.confirm(`Delete "${title}"? This cannot be undone.`)) return;
    try {
      await api.deleteSonicItem(id);
      setFolder(now => (now ? { ...now, scratch: now.scratch.filter(f => f.id !== id), tabs: now.tabs.filter(f => f.id !== id) } : now));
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

  const downloadTab = (title: string, text: string) => {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = tabDownloadName(title);
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const scratch = folder?.scratch ?? [];
  const tabs = folder?.tabs ?? [];
  const file = scratch.find(f => f.id === open) ?? tabs.find(f => f.id === open);

  return (
    <div className="sonic-folder-backdrop" onClick={close}>
      <div className="sonic-folder" role="dialog" aria-modal="true" aria-labelledby="sonic-folder-title" data-help="folder.drawer" onClick={event => event.stopPropagation()}>
        <div className="sonic-folder-head">
          <h2 id="sonic-folder-title">.sonic</h2>
          <span className="sonic-folder-sub">Sonic's own folder, kept in SAAPP. Nothing here is in your project.</span>
          <button type="button" className="sonic-folder-close" onClick={close} aria-label="Close">×</button>
        </div>

        {!folder && !error && <div className="sonic-folder-empty">Opening...</div>}
        {!folder && error && <div className="sonic-folder-error" role="alert">{error}</div>}

        {folder && (
          <div className="sonic-folder-body">
            <nav className="sonic-folder-files" aria-label="Files" data-help="folder.files">
              <button type="button" className="sonic-folder-file" aria-pressed={!file} onClick={() => setOpen(MEMORY)}>{MEMORY}</button>
              {tabs.length > 0 && <div className="sonic-folder-group">tabs/</div>}
              {tabs.map(f => (
                <button type="button" key={f.id} className="sonic-folder-file sonic-folder-nested" aria-pressed={open === f.id} onClick={() => { setOpen(f.id); setStatus(''); setError(''); }}>{f.title}</button>
              ))}
              {scratch.length > 0 && <div className="sonic-folder-group">scratch/</div>}
              {scratch.map(f => (
                <button type="button" key={f.id} className="sonic-folder-file sonic-folder-nested" aria-pressed={open === f.id} onClick={() => setOpen(f.id)}>{f.title}</button>
              ))}
            </nav>

            {file ? (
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
