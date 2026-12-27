import React, { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import type { ConversationSummary } from '../api';
import { BRAND_NAME } from './brand';
import Icon, { type IconName } from './icons';
import LogoMark from './LogoMark';
import UserMenu from './UserMenu';

export interface RailConversations {
  items: ConversationSummary[];
  loading: boolean;
  activeId: string | null;
  onSelect: (sessionId: string) => void;
  onNew: () => void;
  onDelete: (sessionId: string, title: string) => void;
  onRename: (sessionId: string, title: string) => void;
}

interface RailProps {
  theme: string;
  onToggleTheme: () => void;
  /** Icons only (the desktop rail, collapsed). Never true on a phone, where the rail is a drawer. */
  compact: boolean;
  onToggleCompact: () => void;
  isMobile: boolean;
  drawerOpen: boolean;
  onCloseDrawer: () => void;
  isAdmin: boolean;
  /** Whether the person may add documents to a knowledge base: the Self Service page is only shown to them (components/selfServiceAccess.ts). */
  canSelfService: boolean;
  isGuest: boolean;
  userName: string;
  userEmail: string | null;
  onHelp: () => void;
  onLogout: () => void;
  conversations: RailConversations;
}

function relativeTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const minutes = Math.round((Date.now() - date.getTime()) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

/**
 * The app's left rail: the logo and name, the pages, the recent conversations, and the person's own chip with its menu. On a wide screen it can
 * collapse to icons; on a phone it is a drawer that slides in over the page. It replaces the top navigation bar and the hero banner.
 */
// The tip each page button opens in Help Mode (components/helpTips.ts).
const HELP_RAIL: Record<string, string> = {
  '/chat': 'rail.chat', '/self-service': 'rail.selfService', '/tidy': 'rail.tidy', '/memory': 'rail.memory', '/reading': 'rail.reading', '/connections': 'rail.connections',
  '/tasks': 'rail.activities', '/meetings': 'rail.officeHours', '/integrations': 'rail.integrations', '/sonic-health': 'rail.sonicHealth',
};

const Rail: React.FC<RailProps> = (props) => {
  const { theme, onToggleTheme, compact, onToggleCompact, isMobile, drawerOpen, onCloseDrawer, isAdmin, canSelfService, isGuest, userName, userEmail, onHelp, onLogout, conversations } = props;
  const navigate = useNavigate();
  const { pathname } = useLocation();

  const [convoOpen, setConvoOpen] = useState(false);
  const [popupPos, setPopupPos] = useState<{ left: number; top: number } | null>(null);
  const convoBtnRef = useRef<HTMLButtonElement>(null);
  const convoPopupRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!convoOpen) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (convoBtnRef.current?.contains(target) || convoPopupRef.current?.contains(target)) return;
      setConvoOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setConvoOpen(false);
        convoBtnRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [convoOpen]);

  const toggleConvoPopup = () => {
    if (convoOpen) {
      setConvoOpen(false);
      return;
    }
    const rect = convoBtnRef.current?.getBoundingClientRect();
    if (rect) {
      const maxLeft = window.innerWidth - 280 - 8;
      setPopupPos({
        left: Math.max(8, Math.min(rect.right + 8, maxLeft)),
        top: Math.max(8, rect.top),
      });
    }
    setConvoOpen(true);
  };

  const go = (path: string) => {
    navigate(path);
    if (isMobile) onCloseDrawer();
  };

  const pages: { path: string; label: string; icon: IconName; show: boolean }[] = [
    { path: '/chat', label: 'Chat', icon: 'chat', show: true },
    { path: '/self-service', label: 'Self Service', icon: 'folder', show: canSelfService },
    { path: '/tidy', label: 'Tidy up', icon: 'tidy', show: !isGuest },
    { path: '/memory', label: 'Memory', icon: 'memory', show: !isGuest },
    { path: '/reading', label: 'Reading', icon: 'book', show: !isGuest },
    { path: '/connections', label: 'Connections', icon: 'patchyPair', show: !isGuest },
    { path: '/tasks', label: 'Activities', icon: 'tasks', show: !isGuest },
    { path: '/meetings', label: 'Office Hours', icon: 'meeting', show: !isGuest },
    { path: '/integrations', label: 'Integrations', icon: 'link', show: !isGuest },
    { path: '/sonic-health', label: 'Sonic Health', icon: 'activity', show: isAdmin },
  ];

  return (
    <>
      {isMobile && drawerOpen && <div className="rail-backdrop" onClick={onCloseDrawer} aria-hidden="true" />}
      <aside
        className={`app-rail${compact ? ' app-rail-compact' : ''}${isMobile ? ' app-rail-drawer' : ''}${drawerOpen ? ' app-rail-open' : ''}`}
        aria-label="Navigation"
      >
        {!isMobile && !compact && <RailResizer />}
        <div className="rail-head">
          <button type="button" className="rail-brand" onClick={() => go('/chat')} title={BRAND_NAME} aria-label={BRAND_NAME} data-help="rail.brand">
            <LogoMark size={28} />
            {!compact && <span className="rail-wordmark">{BRAND_NAME}</span>}
          </button>
          {!isMobile && !compact && (
            <button type="button" className="rail-icon-btn" onClick={onToggleCompact} aria-label="Collapse sidebar" title="Collapse sidebar" data-help="rail.collapse"><Icon name="panel" size={16} /></button>
          )}
          {isMobile && (
            <button type="button" className="rail-icon-btn" onClick={onCloseDrawer} aria-label="Close menu" data-help="rail.closeMenu"><Icon name="close" size={18} /></button>
          )}
        </div>

        {!isMobile && compact && (
          <button type="button" className="rail-icon-btn rail-expand" onClick={onToggleCompact} aria-label="Expand sidebar" title="Expand sidebar" data-help="rail.collapse"><Icon name="panel" size={16} /></button>
        )}

        <button type="button" className="rail-new" onClick={conversations.onNew} title="Start a new conversation" data-help="rail.new">
          <Icon name="plus" size={16} />
          {!compact && <span className="rail-label">New chat</span>}
        </button>

        <nav className="rail-nav">
          {pages.filter(p => p.show).map(p => (
            <button
              key={p.path}
              type="button"
              ref={p.path === '/chat' ? convoBtnRef : undefined}
              className={`rail-item${pathname.startsWith(p.path) ? ' active' : ''}`}
              onClick={() => { go(p.path); if (compact && p.path === '/chat') toggleConvoPopup(); }}
              aria-haspopup={compact && p.path === '/chat' ? 'menu' : undefined}
              aria-expanded={compact && p.path === '/chat' ? convoOpen : undefined}
              aria-current={pathname.startsWith(p.path) ? 'page' : undefined}
              title={compact ? p.label : undefined}
              data-help={HELP_RAIL[p.path]}
            >
              <Icon name={p.icon} size={18} />
              {!compact && <span className="rail-label">{p.label}</span>}
            </button>
          ))}
        </nav>

        {!compact ? (
          <div className="rail-recent" data-help="rail.recent">
            <div className="rail-section">Recent</div>
            <div className="rail-recent-list">
              {conversations.loading && <div className="rail-empty">Loading…</div>}
              {!conversations.loading && conversations.items.length === 0 && <div className="rail-empty">No conversations yet.</div>}
              {conversations.items.map(c => (
                <div
                  key={c.session_id}
                  className={`rail-convo${c.session_id === conversations.activeId && pathname.startsWith('/chat') ? ' active' : ''}`}
                  title={`${c.title || 'Untitled'} · ${relativeTime(c.updated_at)}`}
                >
                  <button type="button" className="rail-convo-main" data-help="rail.convo" onClick={() => conversations.onSelect(c.session_id)}>
                    {c.title || 'New conversation'}
                  </button>
                  <button
                    type="button"
                    className="rail-convo-rename"
                    data-help="rail.convoRename"
                    aria-label={`Rename ${c.title || 'conversation'}`}
                    title="Rename conversation"
                    onClick={() => conversations.onRename(c.session_id, c.title)}
                  >
                    <Icon name="pencil" size={14} />
                  </button>
                  <button
                    type="button"
                    className="rail-convo-delete"
                    data-help="rail.convoDelete"
                    aria-label={`Delete ${c.title || 'conversation'}`}
                    title="Delete conversation"
                    onClick={() => conversations.onDelete(c.session_id, c.title)}
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <>
            <div className="rail-spacer" />
            {convoOpen && popupPos && (
              <div
                ref={convoPopupRef}
                className="rail-convo-popup"
                role="menu"
                aria-label="Recent conversations"
                style={{ left: popupPos.left, top: popupPos.top }}
              >
                {conversations.loading && <div className="rail-empty">Loading…</div>}
                {!conversations.loading && conversations.items.length === 0 && <div className="rail-empty">No conversations yet.</div>}
                {conversations.items.map(c => (
                  <button
                    key={c.session_id}
                    type="button"
                    role="menuitem"
                    className={`rail-convo-item${c.session_id === conversations.activeId ? ' active' : ''}`}
                    onClick={() => {
                      conversations.onSelect(c.session_id);
                      setConvoOpen(false);
                    }}
                  >
                    {c.title || 'New conversation'}
                  </button>
                ))}
              </div>
            )}
          </>
        )}

        <UserMenu
          name={userName}
          email={userEmail}
          theme={theme}
          compact={compact}
          onToggleTheme={onToggleTheme}
          onAccount={() => go('/account')}
          onHelp={() => { onHelp(); if (isMobile) onCloseDrawer(); }}
          onLogout={onLogout}
        />
      </aside>
    </>
  );
};

/** A grip on the expanded rail's right edge: drag it to widen or narrow the rail. The width is kept in localStorage. */
function RailResizer() {
  const startX = React.useRef(0);
  const startW = React.useRef(252);

  React.useEffect(() => {
    const saved = Number(window.localStorage.getItem('railWidth'));
    if (Number.isFinite(saved) && saved > 0) document.documentElement.style.setProperty('--rail-w', `${Math.max(200, Math.min(400, Math.round(saved)))}px`);
  }, []);

  const onPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const rail = event.currentTarget.parentElement;
    startX.current = event.clientX;
    startW.current = rail ? rail.getBoundingClientRect().width : 252;
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const onPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const width = Math.max(200, Math.min(400, Math.round(startW.current + (event.clientX - startX.current))));
    document.documentElement.style.setProperty('--rail-w', `${width}px`);
  };

  const onPointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    event.currentTarget.releasePointerCapture(event.pointerId);
    const width = parseInt(document.documentElement.style.getPropertyValue('--rail-w'), 10);
    if (Number.isFinite(width)) window.localStorage.setItem('railWidth', String(width));
  };

  return (
    <div
      className="rail-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="Drag to resize the navigation"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
    />
  );
}

export default Rail;
