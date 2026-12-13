import { useState } from 'react';
import { api } from '../api';
import { sourceLabel, type NoteFixItem } from './noteFixLogic';
import './__styles__/NoteFixCard.css';

/**
 * Under a reply to "that's wrong": the saved items that may be where the mistake came from (backend/utils/note_fix.py), each with its own permanent delete through the same
 * endpoints as the Memory page. It is not saved with the chat, so it is gone after a reload.
 */
export default function NoteFixCard({ items }: { items: NoteFixItem[] }) {
  const [deleted, setDeleted] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState(false);

  const remove = async (item: NoteFixItem) => {
    if (!window.confirm(`Delete this? "${item.text}" This can't be undone.`)) return;
    setBusy(item.id);
    setFailed(null);
    try {
      if (item.kind === 'fact') await api.deleteMemoryFact(item.id);
      else await api.deleteMemoryNote(item.id);
      setDeleted(prev => [...prev, item.id]);
    } catch (err) {
      console.error('Failed to delete from the card:', err);
      setFailed(item.id);
    } finally {
      setBusy(null);
    }
  };

  if (dismissed) return null;
  return (
    <div className="nfx-card" role="group" aria-label="Saved items this may have come from">
      <div className="nfx-title">Did it come from one of these?</div>
      {items.map(item => (
        <div key={item.id} className="nfx-item">
          <div className="nfx-main">
            <div className="nfx-text">{item.text}</div>
            <div className="nfx-meta">{sourceLabel(item)}</div>
            {failed === item.id && <div className="nfx-error" role="alert">Could not delete it. It may already be gone; check the Memory page.</div>}
          </div>
          {deleted.includes(item.id) ? (
            <span className="nfx-done" role="status">Deleted</span>
          ) : (
            <button type="button" className="nfx-button" data-help="msg.noteFix" disabled={busy !== null} onClick={() => void remove(item)}>
              Delete
            </button>
          )}
        </div>
      ))}
      <button type="button" className="nfx-dismiss" data-help="msg.noteFixDismiss" onClick={() => setDismissed(true)}>
        {deleted.length ? 'Done' : 'None of these'}
      </button>
    </div>
  );
}
