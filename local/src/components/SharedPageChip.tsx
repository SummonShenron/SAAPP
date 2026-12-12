import React from 'react';
import type { SharedPage } from '../api';
import { pageLabel, type WatchedTab } from './extensionLink';
import './__styles__/BrowserExtension.css';

interface Props {
  page: SharedPage;
  onUse: (page: SharedPage) => void;
  onDismiss: (page: SharedPage) => void;
}

/** A page shared from their own browser, waiting above the message box. Nothing reaches Sonic until they press "Use it" and send. */
export const SharedPageChip: React.FC<Props> = ({ page, onUse, onDismiss }) => (
  <div className="shared-page" role="status" data-help="chat.sharedPage">
    <span className="shared-page-text" title={page.url}>Shared from your browser: <strong>{pageLabel(page)}</strong></span>
    <button type="button" className="shared-page-use" onClick={() => onUse(page)}>Use it</button>
    <button type="button" className="shared-page-drop" aria-label="Throw this page away" title="Throw this page away" onClick={() => onDismiss(page)}>✕</button>
  </div>
);

/** Shown the whole time Sonic may look at a tab of theirs, so it is never something they forgot about. */
export const WatchedTabChip: React.FC<{ tab: WatchedTab; onStop: () => void }> = ({ tab, onStop }) => (
  <div className="shared-page watched-tab" role="status" data-help="chat.watchedTab">
    <span className="shared-page-text" title={tab.url}>Sonic can look at: <strong>{pageLabel(tab)}</strong></span>
    <button type="button" className="watched-tab-stop" onClick={onStop}>Stop</button>
  </div>
);

export default SharedPageChip;
