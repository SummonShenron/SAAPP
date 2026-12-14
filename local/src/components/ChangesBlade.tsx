import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import Icon from './icons';
import ChangeTotals from './ChangeTotals';
import { parseFileDiff, parseNewFile, parseSummary, runRead, summaryText, type ChangedFile, type FileDiff, type ReadJob, type Summary } from './changesLogic';
import { readStoredPick, writeStoredPick, type TerminalChoice } from './terminalLogic';
import './__styles__/TerminalBlade.css';
import './__styles__/ChangesBlade.css';

interface Props {
  runnerId: string;
  projectId: string;
  projectName: string;
  onClose: () => void;
  /** Projects to pick from, as the Terminal offers them, when the open folder matched none. */
  choices?: TerminalChoice[];
  onPick?: (choice: TerminalChoice) => void;
  /** Goes up each time Sonic finishes a reply, which may have changed files: the list is read again. */
  stamp: number;
  /** "3 files, +120 −30", for the session column. */
  onSummary?: (text: string) => void;
}

interface OpenFile { loading: boolean; diff: FileDiff | null; error: string | null; }

const sleep = (ms: number) => new Promise<void>(resolve => window.setTimeout(resolve, ms));

/**
 * The Changes panel: what the project's branch has changed compared with main, committed or not, read from the person's own computer through their runner (backend/utils/branch_changes.py). It sits
 * where the Terminal does and looks like it. The list is read when it opens, on Refresh, and when Sonic finishes a reply; a file's lines are read when the person opens it.
 */
export const ChangesBlade: React.FC<Props> = ({ runnerId, projectId, projectName, onClose, choices, onPick, stamp, onSummary }) => {
  const [base, setBase] = useState<'main' | 'master'>('main');
  const [summary, setSummary] = useState<Summary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, OpenFile>>({});
  // Only the newest read of the list may write: an older one that finishes late, or one for another project, is dropped.
  const round = useRef(0);
  const openRef = useRef(open);
  openRef.current = open;

  const read = useCallback((compare: 'main' | 'master', path?: string, isNew?: boolean): Promise<ReadJob> => runRead({
    start: () => api.readBranchChanges(runnerId, projectId, { base: compare, path, isNew }),
    get: api.getRunnerJob,
    cancel: api.cancelRunnerJob,
    sleep,
  }), [runnerId, projectId]);

  const readFile = useCallback(async (file: ChangedFile, compare: 'main' | 'master', mine: number) => {
    setOpen(prev => ({ ...prev, [file.path]: { loading: true, diff: prev[file.path]?.diff ?? null, error: null } }));
    let next: OpenFile;
    try {
      const job = await read(compare, file.path, file.kind === 'new');
      if (job.exit_code !== 0) next = { loading: false, diff: null, error: (job.output_tail ?? '').trim().split('\n').pop() || 'That file could not be read.' };
      else next = { loading: false, diff: (file.kind === 'new' ? parseNewFile : parseFileDiff)(job.output_tail ?? '', !!job.truncated), error: null };
    } catch (err) {
      next = { loading: false, diff: null, error: err instanceof Error ? err.message : 'That file could not be read.' };
    }
    if (mine === round.current) setOpen(prev => (prev[file.path] ? { ...prev, [file.path]: next } : prev));   // closed meanwhile: stays closed
  }, [read]);

  const load = useCallback(async () => {
    const mine = ++round.current;
    setLoading(true);
    setError(null);
    try {
      let compare: 'main' | 'master' = 'main';
      let job = await read(compare);
      let result = parseSummary(job.output_tail ?? '', !!job.truncated);
      if (!result.ok && result.problem === 'no_base') {
        compare = 'master';
        job = await read(compare);
        result = parseSummary(job.output_tail ?? '', !!job.truncated);
      }
      if (mine !== round.current) return;
      if (!result.ok) { setSummary(null); setError(result.text); setOpen({}); return; }
      setBase(compare);
      setSummary(result.summary);
      onSummary?.(summaryText(result.summary.files));
      // The files that were open stay open, read again; one that no longer differs closes.
      const still = result.summary.files.filter(file => openRef.current[file.path]);
      setOpen(prev => Object.fromEntries(still.filter(file => prev[file.path]).map(file => [file.path, prev[file.path]])));
      for (const file of still) await readFile(file, compare, mine);
    } catch (err) {
      if (mine === round.current) setError(err instanceof Error ? err.message : 'The changes could not be read.');
    } finally {
      if (mine === round.current) setLoading(false);
    }
  }, [read, readFile, onSummary]);

  // Another project: nothing of the last one is shown while the new one is read.
  useEffect(() => { setSummary(null); setOpen({}); openRef.current = {}; }, [runnerId, projectId]);
  useEffect(() => { void load(); }, [load, stamp]);
  useEffect(() => () => { round.current += 1; }, []);

  const toggle = (file: ChangedFile) => {
    if (open[file.path]) {
      setOpen(prev => { const next = { ...prev }; delete next[file.path]; return next; });
      return;
    }
    if (file.kind === 'binary') { setOpen(prev => ({ ...prev, [file.path]: { loading: false, diff: { lines: [], binary: true, cut: false }, error: null } })); return; }
    void readFile(file, base, round.current);
  };

  // Project picker, sharing the Terminal's remembered choice.
  const storage = (() => { try { return window.localStorage; } catch { return null; } })();
  const pickKey = (choice: TerminalChoice) => `${choice.runnerId}|${choice.projectId}`;
  useEffect(() => {
    if (!choices || !onPick) return;
    const remembered = choices.find(choice => pickKey(choice) === readStoredPick(storage));
    if (remembered && pickKey(remembered) !== `${runnerId}|${projectId}`) onPick(remembered);
    // Only on open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const onPickChange = (value: string) => {
    const choice = choices?.find(c => pickKey(c) === value);
    if (!choice || !onPick) return;
    writeStoredPick(storage, value);
    onPick(choice);
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <aside className="terminal-blade changes-blade" role="dialog" aria-label="Changes" data-help="chat.changesPanel">
      <header className="tb-head">
        <span className="tb-title"><Icon name="diff" size={15} /> Changes</span>
        {choices && choices.length > 0 && onPick ? (
          <select className="tb-where tb-pick" value={`${runnerId}|${projectId}`} onChange={e => onPickChange(e.target.value)} aria-label="Project to show changes for">
            {choices.map(choice => <option key={pickKey(choice)} value={pickKey(choice)}>{choice.label}</option>)}
          </select>
        ) : (
          <span className="tb-where">{projectName}</span>
        )}
        <button type="button" className="cb-refresh" onClick={() => void load()} disabled={loading}>{loading ? 'Reading...' : 'Refresh'}</button>
        <button type="button" className="tb-close" onClick={onClose} aria-label="Close the changes" title="Close (Esc)"><Icon name="close" size={16} /></button>
      </header>

      {summary && (
        <div className="cb-about">
          <span className="cb-branch">{summary.branch || 'No branch checked out'}</span>
          <span>compared with {base}</span>
          <span className="cb-total"><ChangeTotals text={summaryText(summary.files)} /></span>
        </div>
      )}
      {error && <p className="tb-error" role="alert">{error}</p>}

      <div className="tb-scroll cb-scroll">
        {!summary && loading && <p className="tb-note">Asking your computer...</p>}
        {summary && summary.files.length === 0 && <p className="tb-note">Nothing differs from {base}.</p>}
        {summary?.cut && <p className="tb-note">There are too many changes to list them all.</p>}
        {summary?.files.map(file => {
          const state = open[file.path];
          return (
            <section key={file.path} className="cb-file">
              <button type="button" className="cb-name" aria-expanded={!!state} onClick={() => toggle(file)}>
                <span className="cb-chevron" aria-hidden="true">{state ? '▾' : '▸'}</span>
                <span className="cb-path">{file.path}</span>
                {file.kind === 'changed' && <span className="cb-counts"><span className="cb-plus">+{file.added}</span> <span className="cb-minus">−{file.removed}</span></span>}
                {file.kind !== 'changed' && <span className="cb-counts">{file.kind}</span>}
              </button>
              {state?.loading && !state.diff && <p className="tb-quiet">Reading...</p>}
              {state?.error && <p className="tb-quiet" role="alert">{state.error}</p>}
              {state?.diff && (
                <>
                  {state.diff.cut && <p className="tb-quiet">Too long to show whole: this is the end of it.</p>}
                  {state.diff.binary && <p className="tb-quiet">A binary file: there are no lines to show.</p>}
                  {!state.diff.binary && state.diff.lines.length === 0 && <p className="tb-quiet">No changed lines (an empty file, or only its permissions changed).</p>}
                  {state.diff.lines.length > 0 && (
                    <div className="cb-lines">
                      {state.diff.lines.map((line, index) => (
                        <div key={index} className={`cb-line cb-${line.kind}`}>
                          <span className="cb-mark" aria-hidden="true">{line.kind === 'add' ? '+' : line.kind === 'del' ? '−' : ''}</span>
                          <span>{line.text || ' '}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </section>
          );
        })}
      </div>
    </aside>
  );
};

export default ChangesBlade;
