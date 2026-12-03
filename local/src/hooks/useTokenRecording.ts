import { useState } from 'react';
import { pressRecord, readRecordings, withRecording, type TokenRecording, type TokenUsage } from '../components/sessionColumnLogic';

const KEY = 'tokenRecordings';

function stored(): Record<string, TokenRecording> {
  try { return readRecordings(localStorage.getItem(KEY)); } catch { return {}; }
}

/**
 * The Tokens card's Record / Stop for the conversation on screen, kept in this browser so a refresh or a switch away does not lose it. `readNow` asks the server for the totals at the
 * moment of the press, so a reply the page never heard about (one that was stopped, or ended at a card) is still on the right side of the mark.
 */
export function useTokenRecording(sessionId: string, readNow: (sessionId: string) => Promise<TokenUsage | null>) {
  const [all, setAll] = useState(stored);
  const [busy, setBusy] = useState(false);
  const press = async () => {
    const sid = sessionId;
    setBusy(true);
    try {
      const usage = await readNow(sid);
      setAll(current => {
        const next = withRecording(current, sid, pressRecord(current[sid] ?? null, usage));
        try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* private window: kept until the page closes */ }
        return next;
      });
    } finally {
      setBusy(false);
    }
  };
  return { recording: all[sessionId] ?? null, busy, press };
}
