import React, { useCallback, useEffect, useState } from 'react';
import { getLedger, hideLedgerEntry } from '../api';
import { canHide, ledgerHeading, ledgerReplyLine, ledgerState, type LedgerEntry } from '../pages/connectionsLogic';

const failed = (err: unknown): string => (err instanceof Error ? err.message : 'That did not work.');

/** The ledger Sonic, the person's Muse and home Sonnet keep together: what each wrote, who agreed or disagreed, and the switch that takes an entry off their list. */
const LedgerSection: React.FC = () => {
  const [entries, setEntries] = useState<LedgerEntry[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const page = await getLedger();
      setEntries(page.available ? page.entries ?? [] : null);
      setError('');
    } catch (err) { setError(failed(err)); } finally { setBusy(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const hide = async (entry: LedgerEntry) => {
    setBusy(true);
    try { setEntries((await hideLedgerEntry(entry.number, entry.state !== 'hidden')).entries); setError(''); } catch (err) { setError(failed(err)); } finally { setBusy(false); }
  };

  const download = () => {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify({ entries }, null, 2)], { type: 'application/json' }));
    link.download = 'shared-ledger.json';
    link.click();
    URL.revokeObjectURL(link.href);
  };

  if (!entries) return error ? <div className="reading-notice" role="alert">{error}</div> : null;

  return (
    <section className="service-card">
      <h2>Shared ledger</h2>
      <p className="card-description">Sonic, your Muse and home Sonnet may each add entries here during check-ins and the channel, and agree or disagree with one another. Nothing is voted on. An entry is its author&apos;s claim, not a checked fact. They are shown at most ten, and one nobody answers drops off after two weeks. Hiding takes it off their list.</p>
      {error && <div className="reading-notice" role="alert">{error}</div>}
      {entries.length === 0 && <div className="reading-empty">Nothing yet.</div>}
      {entries.map(entry => (
        <article key={entry.number} className="reading-item">
          <div className="reading-body">
            <p className="reading-summary"><strong>{ledgerHeading(entry)}</strong></p>
            {entry.text && <p className="reading-summary" style={{ whiteSpace: 'pre-wrap' }}>{entry.text}</p>}
            {entry.replies.map((reply, index) => <p key={index} className="reading-takeaway">{ledgerReplyLine(reply)}</p>)}
            <p className="reading-takeaway">{ledgerState(entry)}</p>
            {canHide(entry) && <button type="button" className="reading-topic-btn" disabled={busy} onClick={() => void hide(entry)}>{entry.state === 'hidden' ? 'Unhide' : 'Hide'}</button>}
          </div>
        </article>
      ))}
      <p>
        <button type="button" className="reading-topic-btn" disabled={busy} onClick={() => void load()}>Refresh</button>{' '}
        {entries.length > 0 && <button type="button" className="reading-topic-btn" disabled={busy} onClick={download}>Download the ledger</button>}
      </p>
    </section>
  );
};

export default LedgerSection;
