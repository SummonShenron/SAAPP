import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { caveats, copyText, dismissBody, heading, postMessage, severityLabel, showing, summaryText, type PrReviewCardData, type ReviewFinding } from './prReviewCardLogic';
import './__styles__/PrReviewCard.css';

interface PrReviewCardProps {
  card: PrReviewCardData;
  /** Sends a message as the person (the chat page decides when it can go): Fix this hands the finding to the usual edit flow this way. */
  onSendMessage?: (text: string) => void;
}

/**
 * The card for a finished pull request review (Sonic's review_pull_request tool, backend/services/pr_review_service.py): the findings, worst first, each with the file and line, the claim and the code it
 * quotes. Fix this sends the finding as an ordinary edit request, so it ends in the usual diff card with Apply. Dismiss is remembered for this person and repository (a later review does not raise it
 * again) and can be undone. Copy puts the finding on the clipboard. The card also says which model ran, what it cost, and what was not read.
 */
export default function PrReviewCard({ card, onSendMessage }: PrReviewCardProps) {
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(new Set());
  const [sent, setSent] = useState<ReadonlySet<string>>(new Set());
  const [copied, setCopied] = useState('');
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);

  const open = showing(card, dismissed);

  const fix = (finding: ReviewFinding) => {
    if (!onSendMessage || sent.has(finding.id)) return;
    onSendMessage(finding.fix);
    setSent(previous => new Set(previous).add(finding.id));
  };

  const copy = async (finding: ReviewFinding) => {
    try {
      await navigator.clipboard.writeText(copyText(card, finding));
      if (!alive.current) return;
      setCopied(finding.id);
      window.setTimeout(() => { if (alive.current) setCopied(''); }, 1800);
    } catch {
      if (alive.current) setError('Could not copy that. Select the text and copy it instead.');
    }
  };

  const decide = async (finding: ReviewFinding, undo: boolean) => {
    if (busy) return;
    setError('');
    setBusy(finding.id);
    try {
      await api.dismissPrReviewFinding(dismissBody(card, finding, undo));
      if (!alive.current) return;
      setDismissed(previous => {
        const next = new Set(previous);
        if (undo) next.delete(finding.id); else next.add(finding.id);
        return next;
      });
    } catch (problem) {
      if (alive.current) setError(problem instanceof Error ? problem.message : 'Could not save that.');
    } finally {
      if (alive.current) setBusy('');
    }
  };

  const lines = caveats(card);
  const posting = postMessage(card, dismissed);
  return (
    <div className="prr-card" role="group" aria-label={card.kind === 'working' ? 'Review of your working changes' : `Review of pull request ${card.number}`}>
      <div className="prr-head">
        <div className="prr-title">{heading(card)}</div>
        <div className="prr-summary">{summaryText(card, open.length)}</div>
      </div>
      {lines.map(line => <div key={line} className="prr-caveat">{line}</div>)}
      {card.findings.length === 0 && <div className="prr-none">No finding passed the checks. That is not a clean bill of health: the review only reads what its summary says it read.</div>}
      <ul className="prr-list">
        {card.findings.map(finding => {
          const gone = dismissed.has(finding.id);
          return (
            <li key={finding.id} className="prr-finding" data-severity={finding.severity} data-dismissed={gone ? 'true' : undefined}>
              <div className="prr-where">
                <span className="prr-badge" data-severity={finding.severity}>{severityLabel(finding.severity)}</span>
                <code className="prr-file">{finding.file}:{finding.line}</code>
              </div>
              {gone ? (
                <div className="prr-dismissed">
                  Dismissed. Sonic will not raise this again in {card.repo}.
                  <button type="button" className="prr-link" disabled={busy === finding.id} onClick={() => { void decide(finding, true); }}>Undo</button>
                </div>
              ) : (
                <>
                  <div className="prr-claim">{finding.claim}</div>
                  {(finding.quote || finding.why) && (
                    <details className="prr-more">
                      <summary>Show the code</summary>
                      {finding.quote && <pre className="prr-quote">{finding.quote}</pre>}
                      {finding.why && <div className="prr-why">How it fails: {finding.why}</div>}
                      {finding.also.length > 0 && <div className="prr-why">Also reported at {finding.also.join(', ')}</div>}
                    </details>
                  )}
                  <div className="prr-actions">
                    <button type="button" className="prr-button prr-primary" disabled={!onSendMessage || sent.has(finding.id)} onClick={() => fix(finding)}>
                      {sent.has(finding.id) ? 'Sent to Sonic' : 'Fix this'}
                    </button>
                    <button type="button" className="prr-button" onClick={() => { void copy(finding); }}>{copied === finding.id ? 'Copied' : 'Copy'}</button>
                    <button type="button" className="prr-button" disabled={busy === finding.id} onClick={() => { void decide(finding, false); }}>Dismiss</button>
                  </div>
                </>
              )}
            </li>
          );
        })}
      </ul>
      {card.notes.length > 0 && (
        <details className="prr-more prr-notes">
          <summary>What the reviewer says it did not check</summary>
          {card.notes.map(note => <div key={note} className="prr-why">{note}</div>)}
        </details>
      )}
      {posting && onSendMessage && (
        <div className="prr-actions prr-post">
          <button type="button" className="prr-button" disabled={asked} onClick={() => { setAsked(true); onSendMessage(posting); }}>{asked ? 'Asked Sonic to post it' : 'Post to GitHub'}</button>
          <span className="prr-why">Sonic shows you every comment first, and nothing is posted until you press Post it.</span>
        </div>
      )}
      {error && <div className="prr-error" role="alert">{error}</div>}
    </div>
  );
}
