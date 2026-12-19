import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { INVESTIGATE_FAILED, NOTICE_POLL_MS, investigationOf, noticesOf, pullNumberOf, reviewRequestOf, visibleNotices, watchesOf, type GithubNotice, type WatchedPr } from './githubNoticesLogic';
import './__styles__/GithubNotices.css';

/**
 * A strip across the top of every page while something in the person's repositories is waiting: a failed check run or a new review (backend/utils/github_watch.py). It shows nothing when there is nothing.
 * "Ask Sonic" only puts a request in the message box; nothing is sent until the person presses send. "Investigate" (only on a notice about a pull request they said yes to watching) is one press that
 * sends the investigation to the chat; the server allows one per notice and a few a day. "Review with Sonic" (on a notice about a pull request, and on each watched one) is one press that sends the request for the file-by-file review (a few cents, on Claude) to the chat. Under the notices, each watched pull request has a Stop. A failed ask keeps what was last shown.
 */
const GithubNotices: React.FC<{ enabled: boolean; onAsk: (text: string) => void; onInvestigate: (text: string) => void }> = ({ enabled, onAsk, onInvestigate }) => {
  const [notices, setNotices] = useState<GithubNotice[]>([]);
  const [watches, setWatches] = useState<WatchedPr[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');

  const load = useCallback(() => {
    api.listGithubNotices().then(response => setNotices(noticesOf(response))).catch(() => { /* keep what it last knew */ });
    api.listGithubWatches().then(response => setWatches(watchesOf(response))).catch(() => { /* keep what it last knew */ });
  }, []);

  useEffect(() => {
    if (!enabled) return undefined;
    const ask = () => { if (!document.hidden) load(); };          // a tab in the background asks nothing, and catches up when it is looked at
    ask();
    const timer = window.setInterval(ask, NOTICE_POLL_MS);
    document.addEventListener('visibilitychange', ask);
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', ask); };
  }, [enabled, load]);

  const dismiss = (id: string) => {
    setNotices(current => current.filter(notice => notice.id !== id));
    api.dismissGithubNotice(id).catch(load);          // it did not go: show it again
  };

  const investigate = (notice: GithubNotice) => {
    if (busy) return;
    setBusy(notice.id);
    setMessage('');
    api.investigateGithubNotice(notice.id)
      .then(response => {
        const outcome = investigationOf(response);
        if ('ask' in outcome) {
          setNotices(current => current.map(n => (n.id === notice.id ? { ...n, can_investigate: false } : n)));
          onInvestigate(outcome.ask);
        } else {
          setMessage(outcome.reason);
          load();
        }
      })
      .catch(() => setMessage(INVESTIGATE_FAILED))
      .finally(() => setBusy(''));
  };

  const stop = (id: string) => {
    setWatches(current => current.filter(w => w.id !== id));
    api.stopGithubWatch(id).catch(load);          // it did not stop: show it again
  };

  if (!enabled || (notices.length === 0 && watches.length === 0)) return null;
  const { rows, more } = visibleNotices(notices, expanded);
  return (
    <div className="github-notices" role="status">
      {rows.map(notice => (
        <div key={notice.id} className={`github-notice github-notice-${notice.kind}`}>
          <span className="github-notice-dot" aria-hidden="true" />
          <span className="github-notice-text">
            <strong>{notice.title}</strong>
            <span className="github-notice-detail">{[notice.repo, notice.detail].filter(Boolean).join(' · ')}</span>
          </span>
          <span className="github-notice-actions">
            {notice.url && <a href={notice.url} target="_blank" rel="noreferrer">View</a>}
            {notice.can_investigate && <button type="button" disabled={busy !== ''} onClick={() => investigate(notice)}>Investigate</button>}
            {reviewRequestOf(notice.repo, pullNumberOf(notice.url)) && <button type="button" onClick={() => onInvestigate(reviewRequestOf(notice.repo, pullNumberOf(notice.url)))}>Review with Sonic</button>}
            <button type="button" onClick={() => onAsk(notice.ask)}>Ask Sonic</button>
            <button type="button" onClick={() => dismiss(notice.id)} aria-label={`Dismiss: ${notice.title}`}>Dismiss</button>
          </span>
        </div>
      ))}
      {more > 0 && <button type="button" className="github-notice-more" onClick={() => setExpanded(true)}>{more} more</button>}
      {message && <div className="github-notice github-notice-message" role="alert">{message}</div>}
      {watches.map(watched => (
        <div key={watched.id} className="github-notice github-notice-watch">
          <span className="github-notice-text">Watching {watched.repo} #{watched.number}. I stop when it is merged or closed.</span>
          <span className="github-notice-actions">
            {reviewRequestOf(watched.repo, watched.number) && <button type="button" onClick={() => onInvestigate(reviewRequestOf(watched.repo, watched.number))}>Review with Sonic</button>}
            <button type="button" onClick={() => stop(watched.id)} aria-label={`Stop watching ${watched.repo} #${watched.number}`}>Stop</button>
          </span>
        </div>
      ))}
    </div>
  );
};

export default GithubNotices;
