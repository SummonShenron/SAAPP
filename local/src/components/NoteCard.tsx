import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import { noteHeading, undoLine, type NoteCardData, type UndoStatus } from './noteCardLogic';
import './__styles__/NoteCard.css';

interface NoteCardProps {
  card: NoteCardData;
}

type State = { kind: 'saved' } | { kind: 'sending' } | { kind: 'undone'; status: UndoStatus };

/**
 * What Sonic just saved to the person's notes (its save_note tool, backend/utils/sonic_folder.py): the title, the text, Undo, and the way to their notes. The note is already saved; nothing waits on
 * this card.
 */
export default function NoteCard({ card }: NoteCardProps) {
  const [state, setState] = useState<State>({ kind: 'saved' });
  const [error, setError] = useState('');
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  const undo = async () => {
    if (state.kind !== 'saved') return;
    setError('');
    setState({ kind: 'sending' });
    try {
      const reply = await api.undoSonicNote(card.note_id, card.rev);
      if (!alive.current) return;
      setState({ kind: 'undone', status: reply.status });
    } catch (problem) {
      if (!alive.current) return;
      setError(problem instanceof Error ? problem.message : 'Could not undo that.');
      setState({ kind: 'saved' });
    }
  };

  const taken = state.kind === 'undone' && (state.status === 'removed' || state.status === 'restored');

  return (
    <div className="note-card" role="group" aria-label="A saved note" data-state={taken ? 'undone' : 'saved'}>
      <div className="note-heading">{noteHeading(card.mode)}</div>
      <div className="note-title">{card.title}</div>
      <div className="note-text">{card.text}</div>
      <div className="note-actions">
        {!card.superseded && state.kind !== 'undone' && (
          <button type="button" className="note-btn" disabled={state.kind === 'sending'} onClick={() => { void undo(); }}>
            {state.kind === 'sending' ? 'Undoing…' : 'Undo'}
          </button>
        )}
        <Link className="note-link" to="/memory?topic=notes">Open your notes</Link>
      </div>
      {state.kind === 'undone' && <div className="note-status" role="status">{undoLine(state.status)}</div>}
      {error && <div className="note-status note-error" role="alert">{error}</div>}
    </div>
  );
}
