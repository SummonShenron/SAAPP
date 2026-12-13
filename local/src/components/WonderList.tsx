import React, { useEffect, useState } from 'react';
import { api, type WonderList as Wonders } from '../api';

const day = (iso: string) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '');

/**
 * What Sonic is wondering about the person (backend/utils/wonder_list.py): open questions, each of which they can strike ("Don't ask me this"), and the last few crossed off.
 * Shows nothing for a guest or where the feature is off.
 */
const WonderList: React.FC = () => {
  const [list, setList] = useState<Wonders | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    api.getWonderList()
      .then(data => { if (!cancelled) setList(data); })
      .catch(err => { console.error('Failed to load the wonder list:', err); });
    return () => { cancelled = true; };
  }, []);

  const strike = async (id: string) => {
    setBusy(id);
    setError('');
    try {
      await api.dropWonder(id);
      setList(prev => (prev ? { ...prev, open: prev.open.filter(w => w.id !== id) } : prev));
    } catch (err) {
      console.error('Failed to strike a question:', err);
      setError('Could not remove that question. Please try again.');
    } finally {
      setBusy(null);
    }
  };

  if (!list?.on) return null;
  return (
    <section className="wonder-list" aria-label="What Sonic is wondering about you">
      <h3>What Sonic is wondering about you</h3>
      {!list.asking && <p className="card-description">Your "Questions about you" setting is on Less, so Sonic isn't adding to this or bringing these up.</p>}
      {error && <p className="memory-edit-error" role="alert">{error}</p>}
      {list.open.length === 0 ? (
        list.asking && <p className="card-description">Nothing yet. Sonic adds to this about once a week, from what you've told it.</p>
      ) : (
        <ul>
          {list.open.map(item => (
            <li key={item.id}>
              <span className="wonder-text">{item.text}</span>
              <button type="button" className="memory-event-action" data-help="memory.dropWonder" disabled={busy !== null} onClick={() => void strike(item.id)}>
                Don't ask me this
              </button>
            </li>
          ))}
        </ul>
      )}
      {list.done.length > 0 && (
        <details>
          <summary data-help="memory.wonderDone">Crossed off ({list.done.length})</summary>
          <ul>
            {list.done.map(item => (
              <li key={item.id}>
                <s className="wonder-text">{item.text}</s>
                <span className="wonder-when">{day(item.done_at)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
};

export default WonderList;
