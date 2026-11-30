import { useState } from 'react';
import type { RunnerPairing, RunnerScript } from '../api';
import { OS_LABEL, detectOs, minutesLeft, runHint, type OsKind } from '../runnerLogic';
import './__styles__/RunnerSettingsCard.css';

function download(script: RunnerScript): void {
  const url = URL.createObjectURL(new Blob([script.text], { type: 'text/plain' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = script.filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

interface Props {
  pairing: RunnerPairing;
  /** The caller's clock, so the minutes left keep moving. */
  now: number;
  onDone: () => void;
  /** Said once the code has expired, and beside Done: both depend on where this is shown. */
  expiredText: string;
  doneHint: string;
  /** Extra class for a narrower place (the Connection panel). */
  className?: string;
}

/**
 * What to do with a one-time pairing code: the code with Copy and the minutes left, the setup file for each system, the same setup as commands, and what to type for a runner already installed.
 * Settings (components/RunnerSettingsCard.tsx) and the Connection panel (components/SessionColumn.tsx) both show this one.
 */
export default function RunnerPairingSetup({ pairing, now, onDone, expiredText, doneHint, className }: Props) {
  const [os, setOs] = useState<OsKind>(() => detectOs(typeof navigator === 'undefined' ? '' : navigator.platform || '', typeof navigator === 'undefined' ? '' : navigator.userAgent));
  const [copied, setCopied] = useState('');
  const scripts = pairing.scripts ?? null;
  const left = minutesLeft(pairing.expires_at, now);

  const copy = async (what: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
      window.setTimeout(() => setCopied(''), 2000);
    } catch {
      setCopied('');
    }
  };

  return (
    <div className={`runner-pairing${className ? ` ${className}` : ''}`}>
      <div className="runner-code-line">
        <span className="account-label">Your one-time code</span>
        <code className="runner-code" aria-label="Pairing code" data-help="runner.code">{pairing.code}</code>
        <button type="button" className="account-btn" onClick={() => void copy('code', pairing.code)}>{copied === 'code' ? 'Copied' : 'Copy'}</button>
      </div>
      <div className="account-hint">{left > 0 ? `It works once, for about ${left} more minute${left === 1 ? '' : 's'}.` : expiredText}</div>

      {scripts ? (
        <>
          <div className="runner-os">
            <button type="button" className="account-btn runner-primary" data-help="runner.download" onClick={() => download(scripts[os])}>Download setup for {OS_LABEL[os]}</button>
            <span className="account-hint">Other systems:</span>
            {(Object.keys(OS_LABEL) as OsKind[]).filter(kind => kind !== os).map(kind => (
              <button key={kind} type="button" className="runner-link" onClick={() => setOs(kind)}>{OS_LABEL[kind]}</button>
            ))}
          </div>
          <p className="account-note">{runHint(os, scripts[os].filename)}</p>
          <details className="runner-details">
            <summary>View the script before you run it</summary>
            <pre>{scripts[os].text}</pre>
          </details>
          <p className="account-note">The script carries only this one-time code, never a key. It asks before it does anything, installs nothing system-wide, and makes a private environment in your home folder.</p>
        </>
      ) : (
        <p className="account-note">
          {pairing.install_problem || 'The install address could not be built, so there is no starter script to download.'}{' '}
          If you installed the runner yourself, pair this computer with this code: <code>saapp-runner pair --server {window.location.origin} {pairing.code}</code>
        </p>
      )}

      {pairing.commands && (
        <details className="runner-details">
          <summary>Prefer to type it? The same setup as commands</summary>
          <pre>{pairing.commands.join('\n')}</pre>
          <button type="button" className="account-btn" onClick={() => void copy('commands', (pairing.commands ?? []).join('\n'))}>{copied === 'commands' ? 'Copied' : 'Copy the commands'}</button>
        </details>
      )}

      <div className="runner-done">
        <button type="button" className="account-btn" onClick={onDone}>Done</button>
        <span className="account-hint">{doneHint}</span>
      </div>
    </div>
  );
}
