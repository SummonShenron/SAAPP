import React, { useCallback, useEffect, useState } from 'react';
import { BASE_URL, createExtensionCode, disconnectExtension } from '../api';
import { askExtension, canAddExtension, disconnectLabel, hereState, type ExtensionReply } from './extensionLink';
import './__styles__/BrowserExtension.css';

interface Props {
  /** The browsers the server says are connected to this account. */
  browsers: string[];
  onChanged: () => void | Promise<void>;
}

/** "Use your own browser", on the Browser panel's opening screen: one button connects the extension, with nothing to copy and no trip to Settings (extension/). */
export const ExtensionConnect: React.FC<Props> = ({ browsers, onChanged }) => {
  const [reply, setReply] = useState<ExtensionReply | null>(null);
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const look = useCallback(async () => {
    setReply(await askExtension({ type: 'status' }));
    setAsked(true);
  }, []);

  useEffect(() => {
    void look();
    window.addEventListener('focus', look);          // back from installing it
    return () => window.removeEventListener('focus', look);
  }, [look]);

  const here = hereState(reply, browsers);
  if (!asked || (here === 'missing' && !canAddExtension(navigator.userAgent) && browsers.length === 0)) return null;

  const connect = async () => {
    setBusy(true);
    setError('');
    try {
      const { code } = await createExtensionCode();
      const answer = await askExtension({ type: 'connect', code, api: BASE_URL });
      if (!answer?.ok) setError(answer?.error || 'The extension did not answer. Refresh this page and try again.');
      await onChanged();
      await look();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    setError('');
    try {
      await disconnectExtension();
      await askExtension({ type: 'disconnect' });
      await onChanged();
      await look();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="bp-ext" data-help="chat.browserExtension">
      <h3>Already signed in there? Use your own browser</h3>
      {here === 'connected' && <p>This browser is connected. On any page, press the Patchy button in the toolbar: send the page here, or let Sonic look at that tab while you talk about it.</p>}
      {here === 'installed' && <p>The Sonic extension is here. Connect it and you can hand Sonic the page you are on.</p>}
      {here === 'missing' && (canAddExtension(navigator.userAgent)
        ? <p>Add the Sonic extension to Edge or Chrome, then refresh this page. It is not in a store yet: load the project's <code>extension</code> folder from the browser's extensions page, in developer mode.</p>
        : <p>A browser is connected on your computer. Pages you share from it show up here.</p>)}
      {here === 'installed' && <button type="button" className="bp-ext-btn" disabled={busy} onClick={() => void connect()}>{busy ? 'Connecting...' : 'Connect'}</button>}
      {browsers.length > 0 && <button type="button" className="bp-ext-off" disabled={busy} onClick={() => void disconnect()}>{disconnectLabel(here, browsers.length)}</button>}
      {error && <p className="bp-error" role="alert">{error}</p>}
    </section>
  );
};

export default ExtensionConnect;
