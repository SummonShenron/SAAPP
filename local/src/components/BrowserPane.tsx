import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { closeBrowserPane, getBrowserPane, goBrowserPane, openBrowserPane, pingBrowserPane, type BrowserPaneState } from '../api';
import Icon from './icons';
import ExtensionConnect from './ExtensionConnect';
import { PING_MS, closedReasonText, idleText, isActive, shownAddress } from './browserPaneLogic';
import './__styles__/BrowserPane.css';

interface Props {
  onClose: () => void;
  /** Whether this account has the cloud browser. False: the panel only offers the extension. */
  cloud?: boolean;
  /** The browser extension, when this account may use it (extension/). */
  extension?: { browsers: string[]; refresh: () => void | Promise<void> } | null;
}

/**
 * The Browser pane: a real browser beside the conversation (backend/services/browser_pane.py). It runs in the cloud; the person drives it through its live view, framed here, and types addresses
 * into the bar at the top. Sonic reads the same page when a message asks about it, and never clicks or types in it. Closing the pane ends its browser, sign-ins and all. While it is on screen it
 * tells the server every minute whether the person did anything lately; with nothing done for 10 minutes the server closes it.
 */
export const BrowserPane: React.FC<Props> = ({ onClose, cloud = true, extension = null }) => {
  const [state, setState] = useState<BrowserPaneState | null>(null);
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const lastInteraction = useRef(Date.now());
  const frameRef = useRef<HTMLIFrameElement>(null);
  const editing = useRef(false);

  const take = useCallback((next: BrowserPaneState) => {
    setState(next);
    if (!editing.current) setTyped(shownAddress(next.address));
  }, []);

  useEffect(() => {
    if (!cloud) return;
    getBrowserPane().then(take).catch((e: Error) => setError(e.message));
  }, [cloud, take]);

  // Activity: a click or key anywhere on the page, or focus inside the live view (the page cannot see clicks there, but it sees the focus move into the frame).
  useEffect(() => {
    const touch = () => { lastInteraction.current = Date.now(); };
    window.addEventListener('pointerdown', touch);
    window.addEventListener('keydown', touch);
    window.addEventListener('blur', touch);
    return () => { window.removeEventListener('pointerdown', touch); window.removeEventListener('keydown', touch); window.removeEventListener('blur', touch); };
  }, []);

  const open = state?.open === true;
  useEffect(() => {
    if (!open) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return;       // a hidden tab does not keep it open
      const focusInPane = document.activeElement === frameRef.current;
      pingBrowserPane(isActive(lastInteraction.current, Date.now(), focusInPane)).then(take).catch(() => { /* the next ping tries again */ });
    }, PING_MS);
    return () => window.clearInterval(timer);
  }, [open, take]);

  // No Escape to close, unlike the terminal: closing ends their sign-in, so it takes the close button.

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    editing.current = false;
    try {
      take(open ? await goBrowserPane(typed.trim()) : await openBrowserPane(typed.trim() || undefined));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const close = async () => {
    if (!cloud) { onClose(); return; }
    try { await closeBrowserPane(); } catch { /* it closes itself when idle anyway */ }
    onClose();
  };

  const reason = state && !state.open ? closedReasonText(state.closed_reason) : '';
  return (
    <aside className="browser-pane" role="dialog" aria-label="Browser" data-help="chat.browserPane">
      <header className="bp-head">
        <span className="bp-title"><Icon name="globe" size={15} /> Browser</span>
        <form className="bp-bar" onSubmit={submit} hidden={!cloud}>
          <input
            value={typed}
            onChange={(e) => { editing.current = true; setTyped(e.target.value); }}
            onBlur={() => { editing.current = false; }}
            placeholder={open ? 'Type an address' : 'Address to open, such as reddit.com'}
            aria-label="Address"
            spellCheck={false}
            autoCapitalize="off"
            autoCorrect="off"
            disabled={busy}
          />
          <button type="submit" disabled={busy}>{busy ? (open ? 'Loading...' : 'Opening...') : open ? 'Go' : 'Open'}</button>
        </form>
        <button type="button" className="bp-close" onClick={() => void close()} aria-label="Close the browser" title="Close the browser (ends any sign-in)"><Icon name="close" size={16} /></button>
      </header>
      {error && <p className="bp-error" role="alert">{error}</p>}
      {open && state?.live_url ? (
        <>
          <iframe ref={frameRef} className="bp-frame" src={state.live_url} title="Browser" allow="clipboard-read; clipboard-write" referrerPolicy="no-referrer" />
          <p className="bp-foot">{idleText(state.seconds_left, state.ends_by)}. Sonic reads this page only when you ask about it, and never clicks or types here.</p>
        </>
      ) : (
        <div className="bp-start">
          {reason && <p className="bp-reason">{reason}</p>}
          {cloud && <>
          <p>A real browser that runs in the cloud. You click, type and sign in yourself; Sonic can read the page you are on when you ask, such as "what does this thread say".</p>
          <ul>
            <li>A sign-in lasts only while the browser is open: closing it ends it, and nothing is kept.</li>
            <li>It closes itself after 10 minutes with nothing done in it, and sooner at the longest session the browser service allows, which can be as short as 2 minutes.</li>
            <li>Some sites ask for a code or refuse a sign-in from a new device, which this is to them.</li>
            <li>Only one browser can be open in the app at a time.</li>
          </ul>
          </>}
          {extension && <ExtensionConnect browsers={extension.browsers} onChanged={extension.refresh} />}
        </div>
      )}
    </aside>
  );
};

export default BrowserPane;
