import React, { useEffect, useState } from "react";
import "./__styles__/ConversationsBlade.css";
import { api } from "../api";
import type { ConversationSearchResponse, ConversationSummary } from "../api";
import { highlightParts, searchable } from "./conversationSearchText";

interface ConversationsBladeProps {
  activeSessionId: string;
  onSelect: (sessionId: string) => void;
  onNew: () => void;
  onClose: () => void;
  refreshKey?: number;
}

function formatRelativeTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const diffMin = Math.round((Date.now() - date.getTime()) / 60000);
  if (diffMin < 1) return "just now";
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.round(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.round(diffHr / 24);
  return `${diffDay}d ago`;
}

const ConversationsBlade: React.FC<ConversationsBladeProps> = ({ activeSessionId, onSelect, onNew, onClose, refreshKey}) => {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchText, setSearchText] = useState("");
  const [found, setFound] = useState<ConversationSearchResponse | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchFailed, setSearchFailed] = useState(false);
  const query = searchable(searchText);

  // Search as they type, after a short pause. An older answer never replaces a newer one (cancelled).
  useEffect(() => {
    if (!query) { setFound(null); setSearching(false); setSearchFailed(false); return; }
    let cancelled = false;
    setSearching(true);
    const timer = window.setTimeout(() => {
      api.searchConversations(query)
        .then((data: ConversationSearchResponse) => { if (!cancelled) { setFound(data); setSearchFailed(false); } })
        .catch(() => { if (!cancelled) { setFound(null); setSearchFailed(true); } })
        .finally(() => { if (!cancelled) setSearching(false); });
    }, 300);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [query]);

  useEffect(() => {
    let cancelled = false;
    api.listConversations()
      .then((data: ConversationSummary[]) => { if (!cancelled) setConversations(data); })
      .catch(() => { if (!cancelled) setConversations([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [refreshKey]);

  const handleRename = async (e: React.MouseEvent, sessionId: string, title: string) => {
    e.stopPropagation();
    const next = window.prompt("Rename conversation", title || "")?.trim().slice(0, 200);
    if (!next || next === title) return;                 // cancelled, left empty or unchanged: nothing to save
    try {
      const saved = await api.renameConversation(sessionId, next);
      setConversations(prev => prev.map(c => c.session_id === sessionId ? { ...c, title: saved?.title || next } : c));
    } catch (err) {
      console.error("Failed to rename conversation:", err);
    }
  };

  const handleDelete = async (e: React.MouseEvent, sessionId: string, title: string) => {
    e.stopPropagation();
    if (!window.confirm(`Delete "${title || 'this conversation'}"? This can't be undone.`)) return;
    try {
      await api.deleteConversation(sessionId);
      setConversations(prev => prev.filter(c => c.session_id !== sessionId));
    } catch (err) {
      console.error("Failed to delete conversation:", err);
    }
  };

  return (
    <div className="conversations-panel">
      <div className="conversations-header">
        <h2 className="conversations-title">Conversations</h2>
        <div className="conversations-actions">
          
          <button type="button" className="conversations-new-btn" onClick={onNew} title="Start a new conversation">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <line x1="12" y1="5" x2="12" y2="19" />
              <line x1="5" y1="12" x2="19" y2="12" />
            </svg>
            New
          </button>
          <button type="button" className="conversations-exit-btn" onClick={onClose} title="Exit conversations panel">
            ×
          </button>
        </div>
      </div>

      <div className="conversations-search">
        <input
          type="search"
          className="conversations-search-input"
          placeholder="Search your conversations"
          aria-label="Search your conversations"
          value={searchText}
          maxLength={80}
          onChange={(e) => setSearchText(e.target.value)}
        />
      </div>

      {query ? (
        <div className="conversations-list" aria-live="polite">
          {searching && !found && <div className="conversations-empty">Searching…</div>}
          {searchFailed && <div className="conversations-empty">Search didn't work just now. Try again in a moment.</div>}
          {!searching && !searchFailed && found && found.results.length === 0 && (
            <div className="conversations-empty">{found.timed_out ? "The search ran out of time. Try a rarer word." : "No conversation has that."}</div>
          )}
          {found && !searchFailed && found.results.map(r => (
            <div
              key={r.session_id}
              className={`conversation-row conversation-search-row ${r.session_id === activeSessionId ? "active" : ""}`}
              onClick={() => onSelect(r.session_id)}
            >
              <div className="conversation-row-main">
                <div className="conversation-row-title">{r.title || "Untitled"}</div>
                <div className="conversation-search-snippet">
                  <span className="conversation-search-who">{r.who === "you" ? "You: " : "Sonic: "}</span>
                  {highlightParts(r.snippet, query).map((part, i) => part.hit ? <mark key={i}>{part.text}</mark> : <span key={i}>{part.text}</span>)}
                </div>
                <div className="conversation-row-time">{r.count > 1 ? `${r.count} messages · ` : ""}{formatRelativeTime(r.updated_at)}</div>
              </div>
            </div>
          ))}
          {found && found.more && <div className="conversations-empty">More conversations match. Add a word to narrow it down.</div>}
          {found && found.timed_out && found.results.length > 0 && <div className="conversations-empty">Some conversations may be missing: the search ran out of time.</div>}
        </div>
      ) : (
      <div className="conversations-list">
        {loading && <div className="conversations-empty">Loading…</div>}
        {!loading && conversations.length === 0 && (
          <div className="conversations-empty">No conversations yet.</div>
        )}
        {!loading && conversations.map(c => (
          <div
            key={c.session_id}
            className={`conversation-row ${c.session_id === activeSessionId ? "active" : ""}`}
            onClick={() => onSelect(c.session_id)}
          >
            <div className="conversation-row-main">
              <div className="conversation-row-title">{c.title}</div>
              <div className="conversation-row-time">{formatRelativeTime(c.updated_at)}</div>
            </div>
            <button
              type="button"
              className="conversation-rename-btn"
              title="Rename conversation"
              aria-label={`Rename ${c.title || 'conversation'}`}
              onClick={(e) => handleRename(e, c.session_id, c.title)}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 20h9" />
                <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4Z" />
              </svg>
            </button>
            <button
              type="button"
              className="conversation-delete-btn"
              title="Delete conversation"
              onClick={(e) => handleDelete(e, c.session_id, c.title)}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="3 6 5 6 21 6" />
                <path d="M19 6l-2 14H7L5 6" />
                <line x1="10" y1="11" x2="10" y2="17" />
                <line x1="14" y1="11" x2="14" y2="17" />
              </svg>
            </button>
          </div>
        ))}
      </div>
      )}
    </div>
  );
};

export default ConversationsBlade;
