import React, { useState } from "react";
import "./__styles__/EditableMessage.css";
import { canSaveEdit } from "./editMessageLogic";

interface EditableMessageProps {
  text: string;
  /** Sends the edit. Resolves to an error message to show, or null when it went through (the message is then replaced by the page). */
  onSave: (newText: string) => Promise<string | null>;
  children: React.ReactNode;
}

/** A sent message with an Edit button: the words turn into a box with Send / Cancel. Saving cuts the conversation back to this message and sends the new words as a normal message (Chat.tsx). */
const EditableMessage: React.FC<EditableMessageProps> = ({ text, onSave, children }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(text);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = () => { setDraft(text); setError(null); setEditing(true); };
  const cancel = () => { if (!saving) { setEditing(false); setError(null); } };
  const save = async () => {
    if (saving || !canSaveEdit(text, draft)) return;
    setSaving(true);
    setError(null);
    const problem = await onSave(draft.trim());
    setSaving(false);
    if (problem) setError(problem);
    else setEditing(false);
  };

  if (!editing) {
    return (
      <>
        {children}
        <button type="button" className="message-edit-btn" onClick={start} title="Edit this message" aria-label="Edit this message">Edit</button>
      </>
    );
  }
  return (
    <div className="message-edit-box">
      <textarea
        className="message-edit-input"
        value={draft}
        autoFocus
        rows={Math.min(Math.max(draft.split("\n").length, 2), 8)}
        aria-label="Edit your message"
        disabled={saving}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") { e.preventDefault(); cancel(); }
          else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void save(); }
        }}
      />
      <div className="message-edit-note">Sending this removes the replies that came after it.</div>
      {error && <div className="message-edit-error" role="alert">{error}</div>}
      <div className="message-edit-actions">
        <button type="button" className="message-edit-cancel" onClick={cancel} disabled={saving}>Cancel</button>
        <button type="button" className="message-edit-send" onClick={() => void save()} disabled={saving || !canSaveEdit(text, draft)}>{saving ? "Sending…" : "Send"}</button>
      </div>
    </div>
  );
};

export default EditableMessage;
