// What the Changes panel makes of git's output (components/ChangesBlade.tsx). The lines that produce it are written on the server (backend/utils/branch_changes.py), so the two must agree: new files, then
// "@@changed" and one "added<TAB>removed<TAB>path" line per changed file, then "@@branch" and the branch. Only the END of a long output is kept, and git's warnings arrive mixed in.

export interface ChangedFile {
  path: string;
  /** Lines added and removed; null for a binary file and for a new file, which git does not count. */
  added: number | null;
  removed: number | null;
  kind: 'changed' | 'binary' | 'new';
}

export interface Summary {
  branch: string;
  files: ChangedFile[];
  /** The list was too long and its start was lost. */
  cut: boolean;
}

export type SummaryResult = { ok: true; summary: Summary } | { ok: false; problem: 'not_git' | 'no_base' | 'failed'; text: string };

export interface DiffLine { kind: 'add' | 'del' | 'ctx' | 'hunk'; text: string; }
export interface FileDiff { lines: DiffLine[]; binary: boolean; cut: boolean; }

const COUNTS = /^(\d+|-)\t(\d+|-)\t(.+)$/;
const NOTE = /^(warning|error|fatal|hint): /;

/** git writes a name with unusual characters in double quotes with C escapes ("caf\303\251.md"); this gives the real name back. */
export function unquotePath(raw: string): string {
  if (raw.length < 2 || !raw.startsWith('"') || !raw.endsWith('"')) return raw;
  const inner = raw.slice(1, -1);
  const bytes: number[] = [];
  const encoder = new TextEncoder();
  const plain: Record<string, number> = { n: 10, t: 9, r: 13, '\\': 92, '"': 34, a: 7, b: 8, f: 12, v: 11 };
  for (let i = 0; i < inner.length; i += 1) {
    if (inner[i] !== '\\') {
      const char = String.fromCodePoint(inner.codePointAt(i)!);
      bytes.push(...encoder.encode(char));
      i += char.length - 1;
      continue;
    }
    const octal = /^[0-7]{3}/.exec(inner.slice(i + 1, i + 4));
    if (octal) { bytes.push(parseInt(octal[0], 8)); i += 3; continue; }
    bytes.push(plain[inner[i + 1]] ?? inner.charCodeAt(i + 1));
    i += 1;
  }
  return new TextDecoder().decode(new Uint8Array(bytes));
}

export function parseSummary(output: string, truncated: boolean): SummaryResult {
  const lines = output.split('\n');
  if (truncated) lines.shift();                                   // the first line is only the end of one
  if (lines.some(line => line.startsWith('fatal: not a git repository'))) return { ok: false, problem: 'not_git', text: 'This folder is not a git repository.' };
  const missing = lines.find(line => /^fatal: ambiguous argument '(main|master)'/.test(line));
  if (missing) return { ok: false, problem: 'no_base', text: 'This repository has no main or master branch to compare with.' };
  const fatal = lines.find(line => line.startsWith('fatal: '));
  if (fatal) return { ok: false, problem: 'failed', text: fatal };

  const changedAt = lines.indexOf('@@changed');
  const branchAt = lines.indexOf('@@branch');
  if (branchAt < 0) return { ok: false, problem: 'failed', text: 'The list of changes did not come back whole. Try again.' };
  const files: ChangedFile[] = [];
  for (const line of lines.slice(changedAt + 1, branchAt)) {
    const match = COUNTS.exec(line);
    if (!match) continue;
    const binary = match[1] === '-';
    files.push({ path: unquotePath(match[3]), added: binary ? null : Number(match[1]), removed: binary ? null : Number(match[2]), kind: binary ? 'binary' : 'changed' });
  }
  // Without the marker the start was cut away, and what is left above the counts cannot be told apart from the end of a lost line.
  for (const line of changedAt < 0 ? [] : lines.slice(0, changedAt)) {
    if (line && !NOTE.test(line)) files.push({ path: unquotePath(line), added: null, removed: null, kind: 'new' });
  }
  files.sort((a, b) => a.path.localeCompare(b.path));
  return { ok: true, summary: { branch: (lines[branchAt + 1] ?? '').trim(), files, cut: truncated } };
}

/** The changed lines of one tracked file, from `git diff` for that file. */
export function parseFileDiff(output: string, truncated: boolean): FileDiff {
  const lines = output.split('\n');
  if (truncated) lines.shift();
  const found: DiffLine[] = [];
  // git's header lines come before the first "@@" and end with "--- a/..." and "+++ b/...". A cut answer has usually lost them, and then every line is part of the change; one cut only just
  // still has the end of them, and they are not changes.
  const first = lines.findIndex(line => line.startsWith('@@'));
  const headed = first >= 2 && first <= 6 && lines[first - 1].startsWith('+++ ') && lines[first - 2].startsWith('--- ');
  let inside = truncated && !headed;
  let binary = false;
  for (const line of lines) {
    if (line.startsWith('@@')) { inside = true; found.push({ kind: 'hunk', text: line }); continue; }
    if (!inside) { if (line.startsWith('Binary files ')) binary = true; continue; }
    if (line.startsWith('+')) found.push({ kind: 'add', text: line.slice(1) });
    else if (line.startsWith('-')) found.push({ kind: 'del', text: line.slice(1) });
    else if (line.startsWith(' ')) found.push({ kind: 'ctx', text: line.slice(1) });
  }
  return { lines: found, binary, cut: truncated };
}

/** A file git does not track yet, printed whole: every line is new. */
export function parseNewFile(output: string, truncated: boolean): FileDiff {
  const lines = output.split('\n');
  if (truncated) lines.shift();
  if (lines[lines.length - 1] === '') lines.pop();
  return { lines: lines.map(text => ({ kind: 'add' as const, text })), binary: false, cut: truncated };
}

/** "3 files, +120 −30", for the panel and the session column. */
export function summaryText(files: ReadonlyArray<ChangedFile>): string {
  if (files.length === 0) return 'No changes';
  const added = files.reduce((sum, file) => sum + (file.added ?? 0), 0);
  const removed = files.reduce((sum, file) => sum + (file.removed ?? 0), 0);
  const fresh = files.filter(file => file.kind === 'new').length;
  return [`${files.length} ${files.length === 1 ? 'file' : 'files'}`, `+${added} −${removed}`, ...(fresh ? [`${fresh} new`] : [])].join(', ');
}

/**
 * The list of changed files, compared with main, or with master when there is no main. The Changes panel and the session column's totals both read the list through this one function, so the
 * "+12 −3" in the column can never disagree with the panel it opens. `read` starts one read of the list against the named branch and waits for it (runRead).
 */
export async function readChangeList(read: (base: 'main' | 'master') => Promise<ReadJob>, stopped?: () => boolean): Promise<{ compare: 'main' | 'master'; result: SummaryResult }> {
  let compare: 'main' | 'master' = 'main';
  let job = await read(compare);
  let result = parseSummary(job.output_tail ?? '', !!job.truncated);
  if (!result.ok && result.problem === 'no_base') {
    if (stopped?.()) throw new Error(STOPPED);             // nobody wants this answer any more: the second read is not started
    compare = 'master';
    job = await read(compare);
    result = parseSummary(job.output_tail ?? '', !!job.truncated);
  }
  return { compare, result };
}

/** A totals line cut into pieces, so that "+4" can be drawn green and "−2" red. */
export function totalParts(text: string): Array<{ text: string; tone: 'add' | 'del' | null }> {
  return text.split(/([+−]\d+)/).filter(Boolean).map(part => ({ text: part, tone: /^\+\d+$/.test(part) ? 'add' : /^−\d+$/.test(part) ? 'del' : null }));
}

export interface ReadJob { id: string; status: string; output_tail?: string; truncated?: boolean; exit_code?: number | null; error?: string; }

export interface ReadDeps {
  start: () => Promise<ReadJob>;
  get: (id: string) => Promise<ReadJob>;
  cancel: (id: string) => Promise<unknown>;
  sleep: (ms: number) => Promise<void>;
  /** True once nobody wants the answer (the panel opened, the project changed, a newer read began): the job is cancelled at the next look instead of being polled to the end. */
  stopped?: () => boolean;
}

export const STOPPED = 'The read was stopped.';

export const POLL_MS = 700;
export const MAX_POLLS = 40;           // about half a minute

/** Starts one read and waits for the runner to finish it. A read that never finishes is cancelled, so it cannot sit waiting on the runner. */
export async function runRead(deps: ReadDeps): Promise<ReadJob> {
  let job = await deps.start();
  for (let poll = 0; poll < MAX_POLLS; poll += 1) {
    if (job.status === 'done') return job;
    if (job.status === 'failed' || job.status === 'cancelled' || job.status === 'expired') throw new Error(job.error || 'The runner could not read the changes.');
    if (deps.stopped?.()) {
      await deps.cancel(job.id).catch(() => undefined);
      throw new Error(STOPPED);
    }
    await deps.sleep(POLL_MS);
    try { job = await deps.get(job.id); } catch { /* one lost request: ask again */ }
  }
  await deps.cancel(job.id).catch(() => undefined);
  throw new Error('Your runner did not answer in time. It may be busy with something else.');
}
