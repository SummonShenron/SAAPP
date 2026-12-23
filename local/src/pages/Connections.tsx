import React, { useCallback, useEffect, useRef, useState } from 'react';
import { deleteCheckins, exportCheckins, getCheckins, runCheckin, setCheckins } from '../api';
import { canRunNow, latestOnly, outcomeLine, reasonLine, speaker, stillMoving, type CheckinPage } from './connectionsLogic';
import './__styles__/SelfService.css';
import './__styles__/Reading.css';

const REFRESH_MS = 5000;
const failed = (err: unknown): string => (err instanceof Error ? err.message : 'That did not work.');

/**
 * Sonic's check-ins with home Sonnet (docs/check-ins-study.md): the switch, Run now, and every chance with what was said. Read-only apart from those and
 * Delete. It does not show which study condition a day was in: the person codes these by hand, and knowing would colour it.
 */
export const ConnectionsPage: React.FC = () => {
  const [page, setPage] = useState<CheckinPage | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const latest = useRef(latestOnly());
  const load = useCallback(() => latest.current(getCheckins, value => { setPage(value); setError(''); }, err => setError(failed(err))), []);

  useEffect(() => { void load(); }, [load]);

  const moving = stillMoving(page);
  useEffect(() => {
    if (!moving) return undefined;
    const timer = window.setInterval(() => { void load(); }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [moving, load]);

  const act = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try { await work(); await load(); } catch (err) { setError(failed(err)); } finally { setBusy(false); }
  };

  const download = () => act(async () => {
    const data = await exportCheckins();
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    link.download = 'check-ins.json';
    link.click();
    URL.revokeObjectURL(link.href);
  });

  if (!page) return error ? <div className="self-service-container"><div className="reading-notice" role="alert">{error}</div></div> : <div className="self-service-loading">Loading check-ins...</div>;
  if (!page.available) return <div className="self-service-container"><div className="reading-notice">Check-ins are not available on this account.</div></div>;
  const items = page.items ?? [];

  return (
    <div className="self-service-container">
      <header className="self-service-header">
        <h1>Connections</h1>
        <p>About once a day, at a moment picked by chance, Sonic may talk with your home Sonnet about anything it likes, or decide not to. At most three messages each.</p>
      </header>

      <div className="vertical-card-stack">
        {error && <div className="reading-notice" role="alert">{error}</div>}
        <section className="service-card">
          <h2>Check-ins</h2>
          <label className="card-description">
            <input type="checkbox" checked={!!page.on} disabled={busy} onChange={event => void act(() => setCheckins(event.target.checked, Intl.DateTimeFormat().resolvedOptions().timeZone))} />
            {' '}Let Sonic check in with home Sonnet
          </label>
          <p className="card-description">
            {page.peer_ready ? 'Home Sonnet is there now.' : 'Home Sonnet is not there now: start the home worker on your computer. A day it is never there is recorded as missed.'}
          </p>
          <p>
            <button type="button" className="reading-topic-btn" disabled={busy || !canRunNow(page)} onClick={() => void act(runCheckin)}>Run now</button>
            {page.run_asked && ' Starting one...'}
          </p>
          <p className="card-description">Run now gives Sonic one extra chance, recorded as started by you. The daily one still comes.</p>
          <p className="card-description">Nothing about you is put into these conversations, and neither side has any tools. Sonic does not read them back in your chats. Sonic&apos;s side is written by Google&apos;s Gemini or Anthropic&apos;s Claude, chosen by chance for each exchange,
            whatever your model settings are.</p>
        </section>

        <section className="service-card">
          <h2>Every chance so far</h2>
          {items.length === 0 && <div className="reading-empty">Nothing yet.</div>}
          {items.map(item => {
            const isOpen = !!expanded[item.id];
            return (
              <article key={item.id} className="reading-item">
                <button type="button" className="reading-row" aria-expanded={isOpen} onClick={() => setExpanded(prev => ({ ...prev, [item.id]: !prev[item.id] }))}>
                  <span className="reading-title">{outcomeLine(item)}{item.manual && ' (started by you)'}</span>
                  <span className="reading-date">{item.day}</span>
                </button>
                {isOpen && (
                  <div className="reading-body">
                    {item.messages.map(message => (
                      <p key={message.n} className="reading-summary" style={{ whiteSpace: 'pre-wrap' }}><strong>{speaker(message.from)}:</strong> {message.text}</p>
                    ))}
                    {reasonLine(item) && <p className="reading-takeaway">{reasonLine(item)}</p>}
                    <button type="button" className="reading-topic-btn" disabled={busy}
                      onClick={() => { if (window.confirm(`Delete what was said on ${item.day}? This cannot be undone.`)) void act(() => deleteCheckins(item.key)); }}>Delete</button>
                  </div>
                )}
              </article>
            );
          })}
          {items.length > 0 && (
            <p>
              <button type="button" className="reading-topic-btn" disabled={busy} onClick={() => void download()}>Download the study data</button>{' '}
              <button type="button" className="reading-topic-btn" disabled={busy}
                onClick={() => { if (window.confirm('Delete every check-in? This cannot be undone.')) void act(() => deleteCheckins()); }}>Delete all</button>
            </p>
          )}
        </section>
      </div>
    </div>
  );
};
