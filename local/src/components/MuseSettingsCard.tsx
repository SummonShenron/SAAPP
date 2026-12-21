import { useCallback, useEffect, useState } from 'react';
import { BASE_URL, createMuseKey, disconnectMuse, getMuse, stopMuseLookup, type MuseStatus } from '../api';
import { POLL_WAITING_MS, connectLabel, connectionLine, lastLookupLine, lookupOpen, replaceNote, setupMessage, shouldPoll } from '../museLogic';
import './__styles__/MuseSettingsCard.css';

/**
 * Settings, "Connect your Muse" (backend/utils/muse_link.py, docs/connect-your-muse-plan.md). Muse is Meta's assistant. It cannot be called, so a small hook inside it asks Sonic every half minute whether there
 * is anything to look up, and the key made here is what lets it. The key is shown once, here, and goes from this page to Muse's own secure card: the message to copy into Muse carries no key.
 * Shown only where Muse is switched on for the account (pages/Account.tsx).
 */
export default function MuseSettingsCard({ initial }: { initial: MuseStatus }) {
  const [status, setStatus] = useState<MuseStatus>(initial);
  const [key, setKey] = useState('');                    // the new key, kept only on this page and only until Done
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState('');
  const [now, setNow] = useState(() => Date.now());

  const load = useCallback(async () => {
    try {
      setStatus(await getMuse());
      setError('');
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not load where your Muse stands.');
    }
  }, []);

  // While a key waits for Muse's first check-in (or Muse has gone quiet), look again every few seconds so the line changes by itself.
  const polling = shouldPoll(status);
  useEffect(() => {
    if (!polling) return undefined;
    const timer = window.setInterval(() => { setNow(Date.now()); void load(); }, POLL_WAITING_MS);
    return () => window.clearInterval(timer);
  }, [polling, load]);

  // "Checked in 3 minutes ago" stays true as time passes.
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30000);
    return () => window.clearInterval(timer);
  }, []);

  const connect = async () => {
    setBusy(true);
    setError('');
    try {
      const made = await createMuseKey();
      setKey(made.key);
      await load();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not make a key.');
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    setError('');
    try {
      await disconnectMuse();
      setKey('');
      await load();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not disconnect.');
    } finally {
      setBusy(false);
    }
  };

  // A lookup still open blocks the next ask, so the person can stop it here.
  const stopLookup = async () => {
    setBusy(true);
    setError('');
    try {
      await stopMuseLookup();
      await load();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not stop the lookup.');
    } finally {
      setBusy(false);
    }
  };

  const copy = async (what: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
      window.setTimeout(() => setCopied(''), 2000);
    } catch {
      setCopied('');
    }
  };

  const line = connectionLine(status, now);
  const lookup = lastLookupLine(status.last_request, now);
  const message = setupMessage(BASE_URL);

  return (
    <section className="account-card muse-card" aria-labelledby="muse-heading" data-help="muse.card">
      <h3 id="muse-heading">Connect your Muse</h3>
      <p className="account-note muse-intro">
        Optional, and only for accounts it is switched on for. If you use Muse, Meta's assistant, Sonic can ask it to look something up on your Instagram, for example your latest posts, and use what it finds in a reply.
        It is read only: Sonic never asks Muse to post, message, buy or change anything, and Muse does the looking, not Sonic. Muse cannot be called, so a small hook inside it asks Sonic every half minute whether there is
        anything to look up.
      </p>

      <div className="account-hint muse-state" role="status">
        <span className={`muse-dot ${status.connected ? 'muse-dot-on' : ''}`} aria-hidden="true" />
        {line}
      </div>
      {lookup && <div className="account-hint">{lookup}</div>}
      {lookupOpen(status) && <button type="button" className="account-btn" disabled={busy} onClick={() => void stopLookup()}>Stop this lookup</button>}
      {replaceNote(status) && <div className="account-hint">{replaceNote(status)}</div>}

      <div className="muse-actions">
        <button type="button" className="account-btn" data-help="muse.connect" disabled={busy} onClick={() => void connect()}>{connectLabel(status, busy)}</button>
        {status.has_key && <button type="button" className="account-btn" disabled={busy} onClick={() => void disconnect()}>Disconnect</button>}
      </div>
      {status.has_key && <p className="account-hint">Disconnecting stops the key at once and cancels any lookup that is still open.</p>}
      {error && <div className="account-error" role="alert">{error}</div>}

      {key && (
        <div className="muse-key" data-help="muse.key">
          <div className="muse-key-line">
            <span className="account-label">Your key</span>
            <code className="muse-key-code" aria-label="Muse key">{key}</code>
            <button type="button" className="account-btn" onClick={() => void copy('key', key)}>{copied === 'key' ? 'Copied' : 'Copy'}</button>
          </div>
          <div className="account-hint">Shown this once. Paste it only on Muse's secure card when it asks, never into the chat. If you lose it, make a new key.</div>
          <button type="button" className="account-btn muse-done" onClick={() => setKey('')}>Done, I have pasted it</button>
        </div>
      )}

      {(status.has_key || key) && (
        <div className="muse-message">
          <div className="account-label">Paste this into Muse</div>
          <div className="account-hint">It has no key in it. Muse asks you for the key on a secure card.</div>
          <pre className="muse-message-text">{message}</pre>
          <button type="button" className="account-btn" onClick={() => void copy('message', message)}>{copied === 'message' ? 'Copied' : 'Copy the message'}</button>
        </div>
      )}
    </section>
  );
}
