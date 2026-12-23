import { useCallback, useEffect, useState } from 'react';
import { BASE_URL, createSonnetKey, disconnectSonnet, getSonnetLink, stopSonnetThreads, type SonnetStatus } from '../api';
import { REPLACE_NOTE, connectionLine, keyLabel, pollInterval, setupCommands, threadsLine } from '../sonnetLinkLogic';
import './__styles__/SonnetSettingsCard.css';

/**
 * Settings, "Home Sonnet" (backend/utils/sonnet_link.py, docs/sonic-sonnet-link-plan.md): the key the computer at home uses to reach Sonic, shown once, and the lines that set a terminal up with it.
 * Shown only where the server says the link is on for the account (pages/Account.tsx): an admin.
 */
export default function SonnetSettingsCard({ initial }: { initial: SonnetStatus }) {
  const [status, setStatus] = useState<SonnetStatus>(initial);
  const [key, setKey] = useState('');                    // the new key, kept only on this page and only until Done
  const [busy, setBusy] = useState(false);
  const [making, setMaking] = useState(false);          // only while the key is being made: the button's label must not change for Disconnect or Stop
  const [error, setError] = useState('');
  const [copied, setCopied] = useState('');
  const [now, setNow] = useState(() => Date.now());

  const load = useCallback(async () => {
    try {
      setStatus(await getSonnetLink());
      setError('');
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not load where home Sonnet stands.');
    }
  }, []);

  // The status handed down may be older than the page: look once when the card opens.
  useEffect(() => { void load(); }, [load]);

  const every = pollInterval(status);
  useEffect(() => {
    if (every === null) return undefined;
    const timer = window.setInterval(() => { setNow(Date.now()); void load(); }, every);
    return () => window.clearInterval(timer);
  }, [every, load]);

  const run = async (call: () => Promise<unknown>, failed: string) => {
    setBusy(true);
    setError('');
    try {
      await call();
      await load();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : failed);
    } finally {
      setBusy(false);
      setMaking(false);
    }
  };

  const connect = () => {
    setMaking(true);
    void run(async () => { setKey((await createSonnetKey()).key); }, 'Could not make a key.');
  };
  const disconnect = () => void run(async () => { await disconnectSonnet(); setKey(''); }, 'Could not disconnect.');
  const stopThreads = () => void run(stopSonnetThreads, 'Could not stop the threads.');

  const copy = async (what: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
      window.setTimeout(() => setCopied(''), 2000);
    } catch {
      setCopied('');
      setError('Could not copy that automatically. Select it and copy it by hand.');
    }
  };

  const threads = threadsLine(status);

  return (
    <section className="account-card sonnet-card" aria-labelledby="sonnet-heading" data-help="sonnet.card">
      <h3 id="sonnet-heading">Home Sonnet</h3>
      <p className="account-note sonnet-intro">
        A link between Sonic and Claude on your own computer at home. Home cannot be called, so it calls Sonic, with the key made here. While the worker runs there, Sonic can talk with it, and it takes a second look at each change before you press Apply.
        It reads a copy of your project (never .env or key files) and answers in words only. What Sonic sends it, diffs included, goes to Anthropic under your own Claude plan. A question it asks you waits in a strip at the top of the page.
      </p>

      <div className="account-hint sonnet-state" role="status">
        <span className={`sonnet-dot ${status.connected ? 'sonnet-dot-on' : ''}`} aria-hidden="true" />
        {connectionLine(status, now)}
      </div>
      {threads && <div className="account-hint">{threads}</div>}
      {threads && <button type="button" className="account-btn" disabled={busy} onClick={stopThreads}>Stop open threads</button>}
      {status.has_key && <div className="account-hint">{REPLACE_NOTE}</div>}

      <div className="sonnet-actions">
        <button type="button" className="account-btn" data-help="sonnet.key" disabled={busy} onClick={connect}>{keyLabel(status, making)}</button>
        {status.has_key && <button type="button" className="account-btn" disabled={busy} onClick={disconnect}>Disconnect</button>}
      </div>
      {status.has_key && <p className="account-hint">Disconnecting stops the key at once and every thread that is still open.</p>}
      {error && <div className="account-error" role="alert">{error}</div>}

      {key && (
        <div className="sonnet-box">
          <div className="sonnet-line">
            <span className="account-label">Your key</span>
            <code className="sonnet-code" aria-label="Home Sonnet key">{key}</code>
            <button type="button" className="account-btn" onClick={() => void copy('key', key)}>{copied === 'key' ? 'Copied' : 'Copy'}</button>
          </div>
          <div className="account-hint">Shown this once. It goes into the hidden prompt below and nowhere else: not into a chat, not into a file in your project. If you lose it, make a new key.</div>
          <button type="button" className="account-btn sonnet-done" onClick={() => setKey('')}>Done, I have used it</button>
        </div>
      )}

      {status.has_key && (
        <div className="sonnet-box">
          <div className="account-label">Set up a PowerShell window at home, from the project folder</div>
          <div className="account-hint">These settings last until that window closes.</div>
          {setupCommands(BASE_URL).map(step => (
            <div key={step.label} className="sonnet-step">
              <div className="account-hint">{step.label}</div>
              <div className="sonnet-line">
                <code className="sonnet-code">{step.command}</code>
                <button type="button" className="account-btn" onClick={() => void copy(step.label, step.command)}>{copied === step.label ? 'Copied' : 'Copy'}</button>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
