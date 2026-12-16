import { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { api } from '../api';
import { theyAnswered } from './turnWaiting';
import { NEITHER, SKIP, afterAnswer, answerLine, type AbPickData } from './abPickLogic';
import './__styles__/AbPickCard.css';

type State = { kind: 'open' } | { kind: 'sending' } | { kind: 'answered'; index: number } | { kind: 'expired' };

/**
 * Two replies to the same message, side by side, and a tap to say which reads better (backend/utils/ab_picks.py). Only the one account that collects training pairs ever gets this. Sonic's turn is
 * waiting for the tap, and the reply picked is the one kept in the conversation. "Neither" and "Skip" keep the reply already read and store nothing. It is not saved with the chat.
 */
export default function AbPickCard({ card }: { card: AbPickData }) {
  const [state, setState] = useState<State>({ kind: 'open' });
  const [error, setError] = useState('');
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);
  const open = state.kind === 'open';

  const send = async (index: number) => {
    if (state.kind !== 'open') return;
    setError('');
    setState({ kind: 'sending' });
    try {
      const reply = await api.answerChoice(card.choice_id, { index });
      const next = afterAnswer(reply.status);
      theyAnswered(card.choice_id, next === 'answered' ? 'noted' : null);          // the turn has its answer, or is not there to have it: it waits on this card no longer
      if (!alive.current) return;
      setState(next === 'answered' ? { kind: 'answered', index } : { kind: 'expired' });
    } catch (problem) {
      if (!alive.current) return;
      setError(problem instanceof Error ? problem.message : 'Could not send your pick.');
      setState({ kind: 'open' });
    }
  };

  return (
    <div className="abp-card" role="group" aria-label="Two replies to compare" data-state={state.kind}>
      <div className="abp-question">{card.question}</div>
      <div className="abp-replies">
        {card.replies.map((reply, index) => (
          <div key={index} className="abp-reply" data-chosen={state.kind === 'answered' && state.index === index ? 'true' : undefined}>
            <div className="abp-label">Reply {index === 0 ? 'A' : 'B'}</div>
            <div className="abp-text"><ReactMarkdown remarkPlugins={[remarkGfm]}>{reply}</ReactMarkdown></div>
            <button type="button" className="abp-button" disabled={!open} onClick={() => { void send(index); }}>Keep this one</button>
          </div>
        ))}
      </div>
      {open && (
        <div className="abp-other">
          <button type="button" className="abp-button abp-quiet" onClick={() => { void send(NEITHER); }}>Neither</button>
          <button type="button" className="abp-button abp-quiet" onClick={() => { void send(SKIP); }}>Skip</button>
        </div>
      )}
      {state.kind === 'sending' && <div className="abp-status">Sending…</div>}
      {state.kind === 'answered' && <div className="abp-status abp-answered" role="status">{answerLine(state.index)}</div>}
      {state.kind === 'expired' && <div className="abp-status" role="status">Sonic is no longer waiting for this.</div>}
      {error && <div className="abp-status abp-error" role="alert">{error}</div>}
    </div>
  );
}
