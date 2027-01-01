import React, { useEffect, useState } from 'react';
import { api, type WriteUp, type WriteUpsResponse } from '../api';
import { lastLookLine, quoteLabel, skippedLine, writeUpMarkdown } from './writeUpText';

const day = (iso: string): string => new Date(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });

function download(doc: WriteUp): void {
  const url = URL.createObjectURL(new Blob([writeUpMarkdown(doc)], { type: 'text/markdown;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${doc.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'write-up'}.md`;
  link.click();
  URL.revokeObjectURL(url);
}

/** What Sonic looked into on its own. Nothing is shown until it has looked at least once. */
export const WriteUps: React.FC = () => {
  const [data, setData] = useState<WriteUpsResponse | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    api.listWriteUps()
      .then(next => { if (!cancelled) setData(next); })
      .catch(() => { /* the tasks below still work without it */ });
    return () => { cancelled = true; };
  }, []);

  if (!data || (data.write_ups.length === 0 && !data.last_look && !data.skipped)) return null;

  const markOpened = async (doc: WriteUp) => {
    if (doc.opened_at) return;
    try {
      await api.markWriteUpOpened(doc.id);
      setData(prev => prev && { ...prev, write_ups: prev.write_ups.map(one => one.id === doc.id ? { ...one, opened_at: new Date().toISOString() } : one) });
    } catch { /* it stays marked new, and is marked the next time */ }
  };

  const toggle = async (doc: WriteUp) => {
    setOpenId(openId === doc.id ? null : doc.id);
    if (openId !== doc.id) await markOpened(doc);
  };

  // Taking a copy away is reading it too: two never opened would rest the write-ups for a week.
  const save = async (doc: WriteUp) => {
    download(doc);
    await markOpened(doc);
  };

  const remove = async (doc: WriteUp) => {
    if (!window.confirm(`Delete "${doc.title}"? This cannot be undone.`)) return;
    try {
      await api.deleteWriteUp(doc.id);
      setData(prev => prev && { ...prev, write_ups: prev.write_ups.filter(one => one.id !== doc.id) });
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Failed to delete that write-up.');
    }
  };

  return (
    <section className="service-card memory-card" data-help="tasks.writeups">
      <div className="card-badge">{data.write_ups.length}</div>
      <h2>Sonic Looked Into</h2>
      <p className="card-description">
        Things Sonic picked up from what you said and read about on its own. Check the sources before relying on a point. {lastLookLine(data.last_look, day)} {skippedLine(data.skipped, day)}
      </p>
      {error && <div className="memory-edit-error" role="alert">{error}</div>}
      <div className="memory-list tasks-list">
        {data.write_ups.map(doc => (
          <div key={doc.id} className="memory-item task-item">
            <div className="memory-row task-row">
              <div>
                <div className="task-title">{doc.title} {!doc.opened_at && <span className="memory-badge task-new-badge">new</span>}</div>
                <div className="task-meta">{day(doc.created_at)} &middot; {quoteLabel(doc)}: &ldquo;{doc.quote}&rdquo;</div>
              </div>
              <div className="task-actions">
                <button type="button" className="memory-edit-cancel" aria-expanded={openId === doc.id} onClick={() => void toggle(doc)}>{openId === doc.id ? 'Close' : 'Read'}</button>
                <button type="button" className="memory-edit-cancel" onClick={() => void save(doc)}>Download</button>
                <button type="button" className="memory-edit-cancel" onClick={() => void remove(doc)}>Delete</button>
              </div>
            </div>
            {openId === doc.id && (
              <div className="write-up-body">
                <ul>
                  {doc.points.map((point, i) => (
                    <li key={i}>
                      {point.text}{' '}
                      {point.sources.map(source => (
                        <a key={source.url} href={source.url} target="_blank" rel="noreferrer noopener" title={source.title} className="write-up-source">{source.domain}</a>
                      ))}
                    </li>
                  ))}
                </ul>
                {doc.next_step && <p className="task-meta">Next step, if you want one: {doc.next_step}</p>}
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
};
