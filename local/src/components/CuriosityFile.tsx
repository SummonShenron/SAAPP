import React, { useState } from 'react';
import { changeCuriosityLine, deleteCuriosityLine, shareCuriosityChats } from '../api';
import { answerWords, canReword, settingNote, stateWords, toMarkdown, whereWords, type CuriosityLine, type CuriosityPage } from './curiosityCore';

interface CuriosityFileProps {
  page: CuriosityPage;
  onChange: (page: CuriosityPage) => void;
}

/** curiosity.md in the .sonic folder: the questions Sonic noted to come back to. They edit and delete lines, and say which may be raised with Muse and home Sonnet. */
const CuriosityFile: React.FC<CuriosityFileProps> = ({ page, onChange }) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState<{ number: number; text: string } | null>(null);

  const run = async (work: () => Promise<CuriosityPage>, done?: () => void) => {
    setBusy(true);
    setError('');
    try {
      onChange({ ...(await work()), available: true });
      done?.();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'That did not work.');
    } finally {
      setBusy(false);
    }
  };

  const remove = (line: CuriosityLine) => {
    if (!window.confirm(`Delete question ${line.number}? This cannot be undone.`)) return;
    void run(() => deleteCuriosityLine(line.number));
  };

  const download = () => {
    const url = URL.createObjectURL(new Blob([toMarkdown(page)], { type: 'text/markdown;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'curiosity.md';
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="sonic-folder-view" data-help="folder.curiosity">
      <p className="sonic-folder-note">
        What Sonic has noted to come back to. It adds these during check-ins and the shared channel, and closes one when it learns the answer. Where a line came from is recorded for it. An answer is someone&apos;s claim, not a checked fact.
      </p>
      <label className="sonic-curiosity-setting">
        <input type="checkbox" checked={page.share_chat} disabled={busy} onChange={e => { const on = e.target.checked; void run(() => shareCuriosityChats(on)); }} />
        Questions from my chats may be asked of Muse and Home Sonnet
      </label>
      <p className="sonic-folder-note">{settingNote(page)}</p>
      <div className="sonic-curiosity-lines">
        {page.lines.length === 0 && <p className="sonic-folder-note">Nothing yet.</p>}
        {page.lines.map(line => (
          <article key={line.number} className="sonic-curiosity-line">
            {editing?.number === line.number ? (
              <textarea className="sonic-curiosity-edit" value={editing.text} aria-label={`Question ${line.number}`} maxLength={300} onChange={e => setEditing({ number: line.number, text: e.target.value })} />
            ) : (
              <p className="sonic-curiosity-text"><strong>{line.number}.</strong> {line.text}</p>
            )}
            {answerWords(line) && <p className="sonic-curiosity-answer">{answerWords(line)}</p>}
            <p className="sonic-folder-note">Noted {line.at.slice(0, 10)} in {whereWords(line.origin)}. {stateWords(line)}.</p>
            <div className="sonic-folder-actions">
              <label className="sonic-curiosity-share">
                <input type="checkbox" checked={line.shared} disabled={busy} onChange={e => { const share = e.target.checked; void run(() => changeCuriosityLine(line.number, { share })); }} />
                May ask Muse and Home Sonnet
              </label>
              {editing?.number === line.number ? (
                <>
                  <button type="button" className="sonic-folder-btn" disabled={busy} onClick={() => setEditing(null)}>Cancel</button>
                  <button type="button" className="sonic-folder-btn sonic-folder-primary" disabled={busy || !editing.text.trim()} onClick={() => { void run(() => changeCuriosityLine(line.number, { text: editing.text }), () => setEditing(null)); }}>Save</button>
                </>
              ) : canReword(line) && (
                <button type="button" className="sonic-folder-btn" disabled={busy} onClick={() => setEditing({ number: line.number, text: line.text })}>Edit</button>
              )}
              <button type="button" className="sonic-folder-btn" disabled={busy} onClick={() => remove(line)}>Delete</button>
            </div>
          </article>
        ))}
      </div>
      <div className="sonic-folder-actions">
        {page.lines.length > 0 && <button type="button" className="sonic-folder-btn" onClick={download}>Download</button>}
      </div>
      {error && <div className="sonic-folder-error" role="alert">{error}</div>}
    </div>
  );
};

export default CuriosityFile;
