import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { LETTER_OUTCOMES, answeredLine, canAnswerLetter, type LetterInfo, type LetterOutcome } from './letterReplyLogic';

/** Under an opener that delivered a letter to later: Held up / Didn't / Not sure for a guess, answered once (backend/utils/letters.py). Looks the letter up so a reloaded page shows the answer, not the buttons. */
export const LetterReply: React.FC<{ letterId: string }> = ({ letterId }) => {
  const [letter, setLetter] = useState<LetterInfo | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.getLetter(letterId).then(found => { if (!cancelled) setLetter(found); }).catch(() => { /* no buttons is the safe outcome */ });
    return () => { cancelled = true; };
  }, [letterId]);

  const answer = async (outcome: LetterOutcome) => {
    setBusy(true);
    try {
      await api.setLetterOutcome(letterId, outcome);
      setLetter(prev => (prev ? { ...prev, outcome } : prev));
    } catch (err) {
      console.error('Failed to save the answer:', err);
    } finally {
      setBusy(false);
    }
  };

  if (!letter) return null;
  if (letter.outcome) return <div className="letter-reply letter-reply-done">{answeredLine(letter.outcome)}</div>;
  if (!canAnswerLetter(letter)) return null;
  return (
    <div className="letter-reply" role="group" aria-label="Did it hold up?">
      {LETTER_OUTCOMES.map(item => (
        <button key={item.outcome} type="button" className="letter-reply-button" disabled={busy} onClick={() => void answer(item.outcome)}>{item.label}</button>
      ))}
    </div>
  );
};
