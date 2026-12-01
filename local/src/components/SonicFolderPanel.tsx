import { useState } from 'react';
import { api, type SonicFolderItem } from '../api';

interface SonicFolderPanelProps {
  kind: 'notes' | 'scratch';
  items: SonicFolderItem[];
  /** How many days a scratch file is kept after its last change. */
  scratchDays: number;
  onChanged: (item: SonicFolderItem) => void;
  onDeleted: (id: string) => void;
}

const HELP_FOLDER = { notes: 'memory.notes', scratch: 'memory.scratch' };

function day(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

/**
 * Sonic's own folder on the Memory page (backend/utils/sonic_folder.py): the person's notes, which they can read, change and delete, or the throwaway files of their conversations, which they can read
 * and delete.
 */
export default function SonicFolderPanel({ kind, items, scratchDays, onChanged, onDeleted }: SonicFolderPanelProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState('');
  const notes = kind === 'notes';

  const startEditing = (item: SonicFolderItem) => {
    setEditingId(item.id);
    setTitle(item.title);
    setText(item.text);
    setError('');
  };

  const save = async (item: SonicFolderItem) => {
    if (!title.trim() || !text.trim()) { setError('A note needs a title and some text.'); return; }
    setBusyId(item.id);
    setError('');
    try {
      onChanged(await api.editSonicNote(item.id, title, text));
      setEditingId(null);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Failed to save that note.');
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (item: SonicFolderItem) => {
    if (!window.confirm(`Delete "${item.title}"? This cannot be undone.`)) return;
    setBusyId(item.id);
    try {
      await api.deleteSonicItem(item.id);
      onDeleted(item.id);
    } catch (problem) {
      alert(problem instanceof Error ? problem.message : 'Failed to delete that. Please try again.');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section className="service-card memory-card" data-help={HELP_FOLDER[kind]}>
      <div className="card-badge">{items.length} {notes ? 'SAVED' : 'FILES'}</div>
      <h2>{notes ? 'Notes' : 'Scratch files'}</h2>
      <p className="card-description">
        {notes
          ? 'What you asked Sonic to note down. They are yours to read, change or delete. Sonic looks at them when you ask about them.'
          : `Throwaway files Sonic wrote while working on code. Nothing here is in your project. Each is removed with its conversation, or ${scratchDays} days after its last change.`}
      </p>
      <div className="memory-list">
        {items.map(item => {
          const busy = busyId === item.id;
          const editing = editingId === item.id;
          return (
            <div key={item.id} className="memory-row">
              <div className="memory-row-main">
                <div className="memory-row-badges">
                  <span className="memory-badge memory-source-badge">{day(item.updated_at)}</span>
                </div>
                {editing ? (
                  <div className="memory-edit">
                    <input className="memory-edit-text sonic-note-title-input" value={title} maxLength={80} aria-label="Note title" onChange={e => setTitle(e.target.value)} />
                    <textarea className="memory-edit-text" value={text} rows={8} maxLength={20000} autoFocus aria-label="Note text" onChange={e => setText(e.target.value)} />
                    <div className="memory-edit-row">
                      <span className="memory-edit-count" />
                      <button type="button" className="memory-edit-cancel" disabled={busy} onClick={() => { setEditingId(null); setError(''); }}>Cancel</button>
                      <button type="button" className="memory-edit-save" disabled={busy} onClick={() => { void save(item); }}>{busy ? 'Saving...' : 'Save'}</button>
                    </div>
                    {error && <div className="memory-edit-error" role="alert">{error}</div>}
                  </div>
                ) : (
                  <>
                    <div className="memory-row-text sonic-item-title">{item.title}</div>
                    <div className={notes ? 'sonic-item-body' : 'sonic-item-body sonic-item-code'}>{item.text}</div>
                  </>
                )}
              </div>
              <div className="memory-row-actions">
                {notes && <button type="button" className="memory-event-action" disabled={busy || editing} onClick={() => startEditing(item)}>Edit</button>}
                <button type="button" className="memory-event-action" disabled={busy || editing} onClick={() => { void remove(item); }}>Delete</button>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
