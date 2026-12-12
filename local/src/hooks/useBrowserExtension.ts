import { useCallback, useEffect, useRef, useState } from 'react';
import { dismissSharedPage, getExtension, type ExtensionState, type SharedPage } from '../api';
import { askExtension, watchedTab, type WatchedTab } from '../components/extensionLink';

/** While a browser is connected and the chat is on screen, how often to look for a shared page. Coming back to the tab looks at once. */
export const SHARED_PAGE_POLL_MS = 15_000;

const NOTHING: ExtensionState = { available: false, browsers: [], page: null };

/** Whether this account may use the browser extension, which browsers are connected, the page waiting to be used (backend/utils/browser_extension.py), and the tab Sonic may look at. */
export function useBrowserExtension(enabled: boolean) {
  const [state, setState] = useState<ExtensionState>(NOTHING);
  const [tab, setTab] = useState<WatchedTab | null>(null);
  // Pages already sent with a message: a look that was in flight must not offer them again.
  const used = useRef(new Set<string>());

  const refresh = useCallback(async () => {
    if (!enabled) return;
    try {
      const now = await getExtension();
      setState(now);
      // The tab is known only to the extension in THIS browser, so it is asked, not the server.
      setTab(now.browsers.length ? watchedTab(await askExtension({ type: 'status' }), now.browsers) : null);
    } catch { /* the next look tries again */ }
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const onShow = () => { if (document.visibilityState === 'visible') void refresh(); };
    window.addEventListener('focus', onShow);
    document.addEventListener('visibilitychange', onShow);
    return () => { window.removeEventListener('focus', onShow); document.removeEventListener('visibilitychange', onShow); };
  }, [enabled, refresh]);

  const connected = state.browsers.length > 0;
  useEffect(() => {
    if (!enabled || !connected) return;
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') void refresh(); }, SHARED_PAGE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [enabled, connected, refresh]);

  const forget = useCallback((id: string) => { used.current.add(id); setState((now) => ({ ...now })); }, []);
  const restore = useCallback((id: string) => { used.current.delete(id); setState((now) => ({ ...now })); }, []);
  const dismiss = useCallback(async (page: SharedPage) => {
    forget(page.id);
    try { await dismissSharedPage(); } catch { /* it expires on its own */ }
  }, [forget]);

  const stopLooking = useCallback(async () => {
    setTab(null);
    await askExtension({ type: 'stop' });
  }, []);

  const shown = enabled ? state : NOTHING;
  const page: SharedPage | null = shown.page && !used.current.has(shown.page.id) ? shown.page : null;
  return { available: shown.available, browsers: shown.browsers, page, tab: enabled ? tab : null, refresh, forget, restore, dismiss, stopLooking };
}
