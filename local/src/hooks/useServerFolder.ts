import { useEffect, useState } from 'react';
import { getLocalWorkspaceStatus } from '../api';

/** Who filled the server's copy of the person's folder: 'browser' (their open folder), 'runner' (their runner sent it) or null (none, or not asked yet). The file pane reads a runner's folder back from the server,
 *  so the page needs to know. Asked when the page opens, when `refreshKey` changes and when the tab is looked at again (a runner can send files while the page is open). */
export function useServerFolder(enabled: boolean, refreshKey: string): 'browser' | 'runner' | null {
  const [source, setSource] = useState<'browser' | 'runner' | null>(null);
  useEffect(() => {
    if (!enabled) return undefined;
    let live = true;
    let last = 0;
    const ask = () => {
      if (document.visibilityState === 'hidden' || Date.now() - last < 10_000) return;
      last = Date.now();
      getLocalWorkspaceStatus().then(
        status => { if (live) setSource(status.connected ? (status.source === 'runner' ? 'runner' : 'browser') : null); },
        () => undefined,      // unreachable: what was known stays
      );
    };
    last = 0;
    ask();
    window.addEventListener('focus', ask);
    document.addEventListener('visibilitychange', ask);
    return () => { live = false; window.removeEventListener('focus', ask); document.removeEventListener('visibilitychange', ask); };
  }, [enabled, refreshKey]);
  return enabled ? source : null;
}
