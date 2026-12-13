import React, { useEffect, useRef, useState } from 'react';
import { api, type MemoryNote } from '../api';

const day = (iso: string) => (iso ? new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '');

/**
 * The notes from past conversations, shown only when asked for (there can be thousands): searchable, newest first, a page at a time, each with its own permanent
 * delete (backend/utils/memory_notes.py).
 */
const MemoryNotes: React.FC<{ onDeleted: () => void }> = ({ onDeleted }) => {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [notes, setNotes] = useState<MemoryNote[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState('');
  const latest = useRef(0);          // only the newest request's answer is shown

  const load = async (words: string, offset: number) => {
    const mine = ++latest.current;
    setLoading(true);
    setError('');
    try {
      const page = await api.listMemoryNotes(words, offset);
      if (mine !== latest.current) return;
      setNotes(prev => (offset ? [...prev, ...page.notes] : page.notes));
      setTotal(page.total);
    } catch (err) {
      console.error('Failed to load notes:', err);
      if (mine === latest.current) setError('Could not load your notes. Please try again.');
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    const wait = window.setTimeout(() => { void load(search, 0); }, search ? 300 : 0);
    return () => window.clearTimeout(wait);
  }, [open, search]);

  const remove = async (note: MemoryNote) => {
    if (!window.confirm(`Delete this note? "${note.text}" This can't be undone.`)) return;
    setDeletingId(note.id);
    setError('');
    try {
      await api.deleteMemoryNote(note.id);
      setNotes(prev => prev.filter(n => n.id !== note.id));
      setTotal(prev => Math.max(0, prev - 1));
      onDeleted();
    } catch (err) {
      console.error('Failed to delete note:', err);
      setError('Could not delete that note. Please try again.');
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="memory-notes">
      <button type="button" className="memory-event-action" data-help="memory.notes" aria-expanded={open} onClick={() => setOpen(value => !value)}>
        {open ? 'Hide conversation notes' : 'Show conversation notes'}
      </button>
      {open && (
        <>
          <div className="memory-controls-row">
            <input type="text" className="manifest-search-input" placeholder="Search the notes..." aria-label="Search the notes" data-help="memory.notes"
              value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          {error && <p className="memory-edit-error" role="alert">{error}</p>}
          {notes.length === 0 ? (
            <div className="empty-manifest-notice">{loading ? 'Loading...' : search ? 'No notes match your search.' : 'No notes yet.'}</div>
          ) : (
            <div className="memory-list">
              {notes.map(note => (
                <div key={note.id} className={`memory-row${note.set_aside ? ' memory-row-past' : ''}`}>
                  <div className="memory-row-main">
                    <div className="memory-row-text">{note.text}</div>
                    <div className="memory-row-meta">
                      <span>{note.latest_at ? `${day(note.created_at)} to ${day(note.latest_at)}` : day(note.created_at)}</span>
                      {note.merged && <span>combines several notes</span>}
                      {note.set_aside && <span>set aside as out of date</span>}
                    </div>
                  </div>
                  <button type="button" className="memory-delete-btn" title="Delete this note" aria-label="Delete this note" data-help="memory.forgetNote"
                    onClick={() => void remove(note)} disabled={deletingId !== null}>
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <polyline points="3 6 5 6 21 6" />
                      <path d="M19 6l-2 14H7L5 6" />
                      <line x1="10" y1="11" x2="10" y2="17" />
                      <line x1="14" y1="11" x2="14" y2="17" />
                    </svg>
                  </button>
                </div>
              ))}
            </div>
          )}
          {notes.length > 0 && notes.length < total && (
            <button type="button" className="memory-event-action" data-help="memory.notes" onClick={() => void load(search, notes.length)} disabled={loading}>
              {loading ? 'Loading...' : `Show more (${notes.length} of ${total})`}
            </button>
          )}
        </>
      )}
    </div>
  );
};

export default MemoryNotes;
