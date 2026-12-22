import React, { useCallback, useEffect, useState } from 'react';
import { listSonnetInbox, sendSonnetNote, stopSonnetThread } from '../api';
import { INBOX_POLL_MS, NOTE_CHARS, canSend, inboxOf, nameOf, previewOf, roundKey, type SonnetThread } from './sonnetInboxLogic.ts';
import './__styles__/SonnetInbox.css';

/**
 * A strip across the top of every page while home Sonnet is waiting for an answer from the person (backend/utils/sonnet_link.py, docs/sonic-sonnet-link-plan.md). It shows nothing when there is nothing.
 * Each thread is one row; "Answer" opens what was said, a box for the reply and Send. "Stop" ends the thread. Home Sonnet's reply to such an answer shows the same way, with "Read" and "Done" and no box.
 * What home Sonnet wrote is shown as plain text, never as markup: it is untrusted.
 * Only admins ask the server (the server checks again). A failed look keeps what was last shown.
 */
const SonnetInbox: React.FC<{ enabled: boolean }> = ({ enabled }) => {
  const [threads, setThreads] = useState<SonnetThread[]>([]);
  const [done, setDone] = useState<string[]>([]);                 // rounds answered or stopped here, so a look that started earlier cannot bring one back
  const [open, setOpen] = useState('');
  const [drafts, setDrafts] = useState<Record<string, string>>({});   // kept apart from the threads, so a look does not wipe what is being typed
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(() => {
    listSonnetInbox().then(response => setThreads(inboxOf(response))).catch(() => { /* keep what it last knew */ });
  }, []);

  useEffect(() => {
    if (!enabled) return undefined;
    const ask = () => { if (!document.hidden) load(); };          // a tab in the background asks nothing, and catches up when it is looked at
    ask();
    const timer = window.setInterval(ask, INBOX_POLL_MS);
    document.addEventListener('visibilitychange', ask);
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', ask); };
  }, [enabled, load]);

  const act = async (thread: SonnetThread, call: () => Promise<unknown>, failed: string) => {
    if (busy) return;
    setBusy(thread.id);
    setError('');
    try {
      await call();
      setDone(current => [...current, roundKey(thread)]);
      setDrafts(current => ({ ...current, [thread.id]: '' }));
      setOpen('');
    } catch (problem) {
      setError(problem instanceof Error && problem.message ? problem.message : failed);
    } finally {
      setBusy('');
      load();
    }
  };

  const shown = threads.filter(thread => !done.includes(roundKey(thread)));
  if (!enabled || shown.length === 0) return null;
  return (
    <div className="sonnet-inbox" role="status">
      {shown.map(thread => {
        const draft = drafts[thread.id] ?? '';
        const expanded = open === thread.id;
        return (
          <div key={thread.id} className="sonnet-thread">
            <div className="sonnet-thread-row">
              <span className="sonnet-thread-dot" aria-hidden="true" />
              <span className="sonnet-thread-title">
                <strong>{thread.replied ? 'Home Sonnet replied' : 'Home Sonnet is waiting for you'}</strong>
                {!expanded && <span className="sonnet-thread-preview">{previewOf(thread)}</span>}
              </span>
              <span className="sonnet-thread-actions">
                <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? '' : thread.id)}>{expanded ? 'Close' : thread.replied ? 'Read' : 'Answer'}</button>
                <button type="button" disabled={busy !== ''} onClick={() => void act(thread, () => stopSonnetThread(thread.id), 'Could not stop that thread.')}>{thread.replied ? 'Done' : 'Stop'}</button>
              </span>
            </div>
            {expanded && (
              <div className="sonnet-thread-body">
                <ol className="sonnet-thread-messages">
                  {thread.messages.map(message => (
                    <li key={message.n} className={`sonnet-from-${message.from}`}>
                      <span className="sonnet-thread-name">{nameOf(message.from)}</span>
                      <span className="sonnet-thread-text">{message.text}</span>
                    </li>
                  ))}
                </ol>
                {!thread.replied && (<>
                <textarea aria-label="Your answer to home Sonnet" rows={3} maxLength={NOTE_CHARS} value={draft}
                  onChange={event => setDrafts(current => ({ ...current, [thread.id]: event.target.value }))} />
                <button type="button" className="sonnet-thread-send" disabled={!canSend(draft, busy !== '')}
                  onClick={() => void act(thread, () => sendSonnetNote(thread.id, draft), 'Could not send that.')}>{busy === thread.id ? 'Sending...' : 'Send'}</button>
                </>)}
              </div>
            )}
          </div>
        );
      })}
      {error && <div className="sonnet-thread-error" role="alert">{error}</div>}
    </div>
  );
};

export default SonnetInbox;
