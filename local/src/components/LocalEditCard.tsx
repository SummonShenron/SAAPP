import { useEffect, useRef, useState } from 'react';
import type { ApplyResult, UndoResult } from '../localEdits';
import type { EditProposal } from '../localEditsCore';
import SonnetSecondLook from './SonnetSecondLook';
import './__styles__/LocalEditCard.css';

// What Help Mode says for the buttons: a card for the connected folder, and one for Sonic's memory.md, which writes somewhere else.
const HELP_APPLY = { folder: 'card.apply', memory: 'card.memoryApply' };
const HELP_DECLINE = { folder: 'card.decline', memory: 'card.memoryDecline' };

type Phase = 'pending' | 'applying' | 'applied' | 'undoing' | 'undone' | 'declined';

interface LocalEditCardProps {
  proposal: EditProposal;
  // False when no folder is connected in this browser (e.g. after a reload on another machine).
  canApply: boolean;
  onApply: (proposal: EditProposal) => Promise<ApplyResult>;
  onUndo: (proposalId: string) => Promise<UndoResult>;
  /** Reports Apply (after the files were written) or Decline to the turn that is waiting on this proposal. */
  onDecision?: (proposalId: string, outcome: 'applied' | 'declined' | 'undone', reason: string) => void;
  /** The demo project's card only: what its button does (a guest signs up; a signed-in person connects their own project). */
  onSignUp?: () => void;
  /** The demo project's card only: the button's words where they are not the guest's "Sign up to apply this to your own project", and whether it can be pressed here. */
  demoLabel?: string;
  demoDisabled?: boolean;
  /** A card that is not about the connected folder (Sonic's memory.md): its own words for the button and for what happened. */
  wording?: { apply: string; applied: string; autoApplied: string; undone: string; declined: string };
  /** Offers Decline although no turn is waiting for the answer; pressing it just closes the card. */
  declinable?: boolean;
}

function diffLineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'led-line-meta';
  if (line.startsWith('@@')) return 'led-line-hunk';
  if (line.startsWith('+')) return 'led-line-add';
  if (line.startsWith('-')) return 'led-line-del';
  return '';
}

/**
 * A change Sonic proposes to the user's connected local folder, shown as a diff. Nothing is
 * written until Apply is pressed, and an applied change can be undone in one click.
 */
export default function LocalEditCard({ proposal, canApply, onApply, onUndo, onDecision, onSignUp, demoLabel, demoDisabled, wording, declinable }: LocalEditCardProps) {
  const [phase, setPhase] = useState<Phase>('pending');
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState('');
  const [errors, setErrors] = useState<string[]>([]);
  const [openFiles, setOpenFiles] = useState<Set<string>>(() => new Set(proposal.files.map(f => f.path)));

  const additions = proposal.files.reduce((sum, f) => sum + f.additions, 0);
  const deletions = proposal.files.reduce((sum, f) => sum + f.deletions, 0);

  const apply = async () => {
    setPhase('applying');
    setErrors([]);
    // A throw before anything is written must put the card back, not leave it "applying" with the turn still waiting.
    const result = await onApply(proposal).catch((error: unknown) => ({ ok: false as const, errors: [`Could not apply: ${error instanceof Error ? error.message : String(error)}`] }));
    if (result.ok) {
      setPhase('applied');
      onDecision?.(proposal.proposal_id, 'applied', '');      // always: the server notes the files as work waiting to be committed, whether or not a turn is waiting
    } else {
      setErrors(result.errors);
      setPhase('pending');
    }
  };

  const decline = () => {
    setPhase('declined');
    setDeclining(false);
    onDecision?.(proposal.proposal_id, 'declined', reason.trim());      // always: the server counts a decline whether or not a turn is waiting on it
  };

  // An approval level other than "ask" (src/editApproval.ts) applies this one as soon as the card appears, exactly as if the button had been pressed: the files are written,
  // the waiting turn is told, and Undo stays. Once only, and only when there is a folder to write to.
  const autoStarted = useRef(false);
  useEffect(() => {
    if (proposal.auto && canApply && !autoStarted.current) {
      autoStarted.current = true;
      void apply();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const undo = async () => {
    setPhase('undoing');
    setErrors([]);
    const result = await onUndo(proposal.proposal_id);
    if (result.ok) {
      setPhase('undone');
      onDecision?.(proposal.proposal_id, 'undone', '');      // counted once, by size, as a change that was taken back
    } else {
      setErrors(result.errors);
      setPhase('applied');
    }
  };

  const toggleFile = (path: string) => {
    setOpenFiles(prev => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  return (
    <div className="led-card">
      <div className="led-header">
        <div className="led-title">
          <span>Proposed changes to <strong>{proposal.folder}</strong></span>
          <span className="led-stats">
            {proposal.files.length} file{proposal.files.length === 1 ? '' : 's'}{' '}
            <span className="led-add">+{additions}</span> <span className="led-del">−{deletions}</span>
          </span>
        </div>
        {proposal.summary && <div className="led-summary">{proposal.summary}</div>}
      </div>

      {proposal.files.map(file => (
        <div key={file.path} className="led-file">
          <button type="button" className="led-file-header" data-help="card.diffFile" onClick={() => toggleFile(file.path)}>
            <span>{openFiles.has(file.path) ? '▾' : '▸'} {file.path}</span>
            <span className="led-file-kind">
              {file.format === 'docx_edit'
                ? `+${file.additions} −${file.deletions} · edited copy`
                : file.format === 'docx' ? 'new Word document'
                : file.kind === 'create' ? 'new file'
                : file.kind === 'delete' ? 'delete file'
                : file.kind === 'rename' ? `moved from ${file.source ?? 'its old path'}`
                : `+${file.additions} −${file.deletions}`}
            </span>
          </button>
          {openFiles.has(file.path) && file.format === 'docx_edit' && (
            <div className="led-note led-preview-note">
              A new copy of <strong>{file.source}</strong> with these changes. Your original is never changed, and everything else in the copy is checked to be identical to it.
            </div>
          )}
          {openFiles.has(file.path) && file.format === 'docx' && (
            <div className="led-note led-preview-note">A preview of the text. The Word file itself is made when you press Apply, and your original files are never touched.</div>
          )}
          {openFiles.has(file.path) && (
            <pre className="led-diff">
              {file.diff.split('\n').map((line, index) => (
                <div key={index} className={diffLineClass(line)}>{line || ' '}</div>
              ))}
            </pre>
          )}
        </div>
      ))}

      {proposal.lookId && <SonnetSecondLook threadId={proposal.lookId} />}

      {errors.length > 0 && (
        <div className="led-errors" role="alert">
          {errors.map((error, index) => <div key={index}>{error}</div>)}
        </div>
      )}

      <div className="led-actions">
        {proposal.demo && (
          // The demo project is the server's made-up project: there is nothing to write to, so the choice is to sign up and ask for this on a project of their own.
          <>
            <button type="button" className="led-btn led-btn-primary" data-help="chat.guest_signup" onClick={() => onSignUp?.()} disabled={demoDisabled}>{demoLabel ?? 'Sign up to apply this to your own project'}</button>
            <span className="led-note">This is a demo project, so nothing was changed.</span>
          </>
        )}
        {!proposal.demo && (phase === 'pending' || phase === 'applying') && (
          <>
            <button type="button" className="led-btn led-btn-primary" data-help={wording ? HELP_APPLY.memory : HELP_APPLY.folder} onClick={apply} disabled={phase === 'applying' || !canApply}>
              {phase === 'applying' ? 'Applying…' : wording?.apply ?? 'Apply changes'}
            </button>
            {(proposal.awaiting || declinable) && phase === 'pending' && !declining && (
              // With no turn waiting there is nobody to tell why, so it declines at once.
              <button type="button" className="led-btn" data-help={declinable ? HELP_DECLINE.memory : HELP_DECLINE.folder} onClick={declinable && !proposal.awaiting ? decline : () => setDeclining(true)}>Decline</button>
            )}
            {!canApply && <span className="led-note">Connect your local folder (… menu) to apply these.</span>}
            {proposal.autoSkipReason && <span className="led-note">Asking because {proposal.autoSkipReason}.</span>}
          </>
        )}
        {!proposal.demo && phase === 'pending' && declining && (
          <>
            <input className="led-reason" type="text" maxLength={300} autoFocus value={reason} aria-label="Why decline? (optional)"
              placeholder="Why? (optional) Sonic will adjust" onChange={e => setReason(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') decline(); }} />
            <button type="button" className="led-btn" data-help="card.decline" onClick={decline}>Decline</button>
            <button type="button" className="led-btn" onClick={() => setDeclining(false)}>Back</button>
          </>
        )}
        {phase === 'declined' && <span className="led-note">{wording?.declined ?? `Declined. Nothing was changed${proposal.awaiting ? '; Sonic will carry on from that.' : '.'}`}</span>}
        {(phase === 'applied' || phase === 'undoing') && (
          <>
            <span className="led-note led-ok">{proposal.auto ? wording?.autoApplied ?? 'Applied to your folder automatically (your edit-approval setting).' : wording?.applied ?? 'Applied to your folder.'}</span>
            <button type="button" className="led-btn" data-help="card.undo" onClick={undo} disabled={phase === 'undoing'}>
              {phase === 'undoing' ? 'Undoing…' : 'Undo'}
            </button>
          </>
        )}
        {phase === 'undone' && <span className="led-note">{wording?.undone ?? 'Undone — your files are back as they were.'}</span>}
      </div>
    </div>
  );
}
