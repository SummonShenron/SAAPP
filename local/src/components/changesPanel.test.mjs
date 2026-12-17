// The Changes panel. The outputs below were captured by running the server's own lines (backend/utils/branch_changes.py) through the runner's code on a real repository, on Windows.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { MAX_POLLS, parseFileDiff, parseNewFile, parseSummary, readChangeList, runRead, summaryText, totalParts, unquotePath } from './changesLogic.ts';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');

const SUMMARY = '"caf\\303\\251.md"\nnew dir/fresh file.ts\n@@changed\n0\t1\tgone.txt\n1\t0\told name.txt\n-\t-\tpic.bin\n4\t1\tsrc/app.py\nwarning: in the working copy of \'old name.txt\', LF will be replaced by CRLF the next time Git touches it\n@@branch\nfeature/panel\n';
const NO_MASTER = '"caf\\303\\251.md"\nnew dir/fresh file.ts\n@@changed\nfatal: ambiguous argument \'master\': unknown revision or path not in the working tree.\nUse \'--\' to separate paths from revisions, like this:\n\'git <command> [<revision>...] -- [<file>...]\'\n@@branch\nfeature/panel\n';
const NOT_GIT = ' given width\n    --stat-name-width <width>\n    --output <file>       output to a specific file\n\n@@branch\nfatal: not a git repository (or any of the parent directories): .git\n';
const FILE = 'diff --git a/src/app.py b/src/app.py\nindex b1bfde2..0e20b2b 100644\n--- a/src/app.py\n+++ b/src/app.py\n@@ -1,2 +1,5 @@\n def a():\n-    return 1\n+    return 2\n+\n+def b():\n+    return 3\n';
const DELETED = 'diff --git a/gone.txt b/gone.txt\ndeleted file mode 100644\nindex b023018..0000000\n--- a/gone.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-bye\n';
const BINARY = 'diff --git a/pic.bin b/pic.bin\nindex 8352675..75218e8 100644\nBinary files a/pic.bin and b/pic.bin differ\n';
const WARNED = 'diff --git a/old name.txt b/old name.txt\nindex bd4269f..9d674b2 100644\n--- a/old name.txt\t\n+++ b/old name.txt\t\n@@ -1 +1,2 @@\n spaced\n+and changed\nwarning: in the working copy of \'old name.txt\', LF will be replaced by CRLF the next time Git touches it\n';

test('the list: new, changed and binary files with their real names, warnings left out, and the branch', () => {
  const result = parseSummary(SUMMARY, false);
  assert.equal(result.ok, true);
  assert.equal(result.summary.branch, 'feature/panel');
  assert.equal(result.summary.cut, false);
  assert.deepEqual(result.summary.files.map(f => [f.path, f.kind, f.added, f.removed]), [
    ['café.md', 'new', null, null],
    ['gone.txt', 'changed', 0, 1],
    ['new dir/fresh file.ts', 'new', null, null],
    ['old name.txt', 'changed', 1, 0],
    ['pic.bin', 'binary', null, null],
    ['src/app.py', 'changed', 4, 1],
  ]);
  assert.equal(summaryText(result.summary.files), '6 files, +5 −2, 2 new');
});

test('no such base and not a repository are each said plainly, never shown as an empty list', () => {
  assert.equal(parseSummary(NO_MASTER, false).problem, 'no_base');
  assert.equal(parseSummary(NOT_GIT, true).problem, 'not_git');
  assert.equal(parseSummary('', false).problem, 'failed');
  assert.equal(parseSummary('fatal: bad object HEAD\n@@branch\nmain\n', false).text, 'fatal: bad object HEAD');
});

test('nothing changed is a real answer', () => {
  const result = parseSummary('@@changed\n@@branch\nmain\n', false);
  assert.equal(result.ok, true);
  assert.deepEqual(result.summary.files, []);
  assert.equal(summaryText(result.summary.files), 'No changes');
  assert.equal(summaryText([{ path: 'a', added: 1, removed: 0, kind: 'changed' }]), '1 file, +1 −0');
});

test('a list cut at the start keeps the changed files and guesses no new ones from what is left', () => {
  const cut = parseSummary('st.ts\nanother/new.ts\n@@changed\n4\t1\tsrc/app.py\n@@branch\nmain\n', true);
  assert.equal(cut.summary.cut, true);
  assert.deepEqual(cut.summary.files.map(f => f.path), ['another/new.ts', 'src/app.py']);
  const worse = parseSummary('\t1\tgone.txt\n1\t0\ta.txt\n4\t1\tsrc/app.py\n@@branch\nmain\n', true);
  assert.deepEqual(worse.summary.files.map(f => f.path), ['a.txt', 'src/app.py']);
});

test('a quoted name among the changed files is read back, and a warning among the new ones is not a file', () => {
  const result = parseSummary('warning: could not open directory \'locked/\': Permission denied\n@@changed\n1\t1\t"caf\\303\\251.md"\n@@branch\nmain\n', false);
  assert.deepEqual(result.summary.files.map(f => f.path), ['café.md']);
});

test('a diff cut just inside the header shows none of it as changes', () => {
  const diff = parseFileDiff(FILE.slice(5), true);
  assert.deepEqual(diff.lines, parseFileDiff(FILE, false).lines);
});

test('quoted names are read back', () => {
  assert.equal(unquotePath('"caf\\303\\251.md"'), 'café.md');
  assert.equal(unquotePath('"say \\"hi\\"\\\\now\\t.txt"'), 'say "hi"\\now\t.txt');
  assert.equal(unquotePath('plain name.txt'), 'plain name.txt');
});

test("a file's changed lines: git's header is left out, and each line says what happened to it", () => {
  const diff = parseFileDiff(FILE, false);
  assert.deepEqual(diff.lines.map(l => [l.kind, l.text]), [
    ['hunk', '@@ -1,2 +1,5 @@'], ['ctx', 'def a():'], ['del', '    return 1'], ['add', '    return 2'], ['add', ''], ['add', 'def b():'], ['add', '    return 3'],
  ]);
  assert.equal(diff.binary, false);
  assert.deepEqual(parseFileDiff(DELETED, false).lines.map(l => l.kind), ['hunk', 'del']);
  assert.deepEqual(parseFileDiff(WARNED, false).lines.map(l => l.text), ['@@ -1 +1,2 @@', 'spaced', 'and changed']);
});

test('a binary file has no lines and says so', () => {
  assert.deepEqual(parseFileDiff(BINARY, false), { lines: [], binary: true, cut: false });
});

test('a cut diff drops its half line and still colours what is left, including lines that start like a header', () => {
  const diff = parseFileDiff('urn 1\n+    return 2\n--- not a header\n-gone\n', true);
  assert.equal(diff.cut, true);
  assert.deepEqual(diff.lines.map(l => [l.kind, l.text]), [['add', '    return 2'], ['del', '-- not a header'], ['del', 'gone']]);
});

test('a new file is all added lines', () => {
  assert.deepEqual(parseNewFile('export const x = 1;\n', false).lines, [{ kind: 'add', text: 'export const x = 1;' }]);
  assert.deepEqual(parseNewFile('', false).lines, []);
  assert.deepEqual(parseNewFile('half\nwhole\n', true).lines.map(l => l.text), ['whole']);
});

const reads = (...answers) => {
  const seen = { gets: 0, cancelled: [] };
  return {
    seen,
    deps: {
      start: async () => ({ id: 'j1', status: 'approved' }),
      get: async () => { const next = answers[Math.min(seen.gets, answers.length - 1)]; seen.gets += 1; if (next instanceof Error) throw next; return next; },
      cancel: async id => { seen.cancelled.push(id); },
      sleep: async () => {},
    },
  };
};

test('a read waits for the runner, survives a lost request, and hands back the finished job', async () => {
  const { deps, seen } = reads({ id: 'j1', status: 'running' }, new Error('offline'), { id: 'j1', status: 'done', output_tail: 'x', exit_code: 0 });
  assert.equal((await runRead(deps)).output_tail, 'x');
  assert.equal(seen.gets, 3);
  assert.deepEqual(seen.cancelled, []);
});

test('a read that fails says why, and one that never answers is cancelled', async () => {
  await assert.rejects(runRead(reads({ id: 'j1', status: 'failed', error: 'The runner stopped responding while it was running.' }).deps), /stopped responding/);
  await assert.rejects(runRead(reads({ id: 'j1', status: 'expired' }).deps), /could not read/);
  const stuck = reads({ id: 'j1', status: 'approved' });
  await assert.rejects(runRead(stuck.deps), /did not answer in time/);
  assert.equal(stuck.seen.gets, MAX_POLLS);
  assert.deepEqual(stuck.seen.cancelled, ['j1']);
});

test('the panel opens from the session column and the phone strip, one blade at a time, and reads again after a reply', () => {
  const chat = read('../pages/Chat.tsx');
  assert.equal(chat.split('changes={changesEntry}').length - 1, 2);
  assert.match(chat, /showChanges && terminal && createPortal\(\s*<ChangesBlade /);
  assert.match(chat, /if \(showTerminal\) \{[^}]*setShowChanges\(false\)/);
  assert.match(chat, /if \(showBrowser\) \{[^}]*setShowChanges\(false\)/);
  assert.match(chat, /pagePanel\.get\(\)\.content\) \{[^}]*setShowChanges\(false\)/);
  assert.match(chat, /if \(showChanges\) \{[^}]*setShowTerminal\(false\)[^}]*\}/);
  assert.match(chat, /wasLoading\.current && !loading\) setChangesStamp/);
  assert.match(read('./SessionRail.tsx'), /changes\.onToggle\(\)/);
  assert.match(read('./SessionColumn.tsx'), /onClick=\{changes\.onToggle\}/);
});

test('additions are green and removals red, in the totals and in the lines, in the Tokens card colours', () => {
  assert.deepEqual(totalParts('6 files, +15 −2, 2 new'), [
    { text: '6 files, ', tone: null }, { text: '+15', tone: 'add' }, { text: ' ', tone: null }, { text: '−2', tone: 'del' }, { text: ', 2 new', tone: null },
  ]);
  assert.deepEqual(totalParts('No changes'), [{ text: 'No changes', tone: null }]);
  assert.match(read('./ChangeTotals.tsx'), /part\.tone === 'add' \? 'cb-plus' : 'cb-minus'/);
  assert.match(read('./ChangesBlade.tsx'), /<ChangeTotals text=\{summaryText\(summary\.files\)\} \/>/);
  assert.equal(read('./SessionColumn.tsx').split('<ChangeTotals text={changes.summary} />').length - 1, 2);
  const css = read('./__styles__/ChangesBlade.css');
  assert.match(css, /\.cb-plus \{ color: var\(--accent-success\); \}/);
  assert.match(css, /\.cb-minus \{ color: var\(--accent-danger\); \}/);
  assert.match(css, /\.cb-add \{ color: var\(--accent-success\);/);
  assert.match(css, /\.cb-del \{ color: var\(--accent-danger\);/);
});

test('it looks and sits like the terminal, with its own help', () => {
  assert.match(read('./ChangesBlade.tsx'), /className="terminal-blade changes-blade"/);
  const tips = read('./helpTips.ts');
  assert.ok(tips.includes("'chat.changesPanel'") && tips.includes("'session.changes'"));
});

// ---- the totals in the session column without opening the panel (2026-12-17) ----

test('the list is read against main, then against master when there is no main, and the answer says which', async () => {
  const asked = [];
  const reads = { main: { id: '1', status: 'done', output_tail: SUMMARY }, master: { id: '2', status: 'done', output_tail: SUMMARY } };
  const first = await readChangeList(async base => { asked.push(base); return reads[base]; });
  assert.deepEqual(asked, ['main']);
  assert.equal(first.compare, 'main');
  assert.equal(summaryText(first.result.summary.files), '6 files, +5 −2, 2 new');

  asked.length = 0;
  const fallback = await readChangeList(async base => { asked.push(base); return base === 'main' ? { id: '1', status: 'done', output_tail: NO_MASTER.replace('master', 'main') } : reads.master; });
  assert.deepEqual(asked, ['main', 'master']);
  assert.equal(fallback.compare, 'master');
  assert.equal(fallback.result.ok, true);

  asked.length = 0;
  const neither = await readChangeList(async base => { asked.push(base); return { id: '3', status: 'done', output_tail: NO_MASTER.replace('master', base) }; });
  assert.deepEqual(asked, ['main', 'master']);
  assert.equal(neither.result.ok, false);
  assert.equal(neither.result.problem, 'no_base');

  asked.length = 0;
  const notGit = await readChangeList(async base => { asked.push(base); return { id: '4', status: 'done', output_tail: NOT_GIT, truncated: true }; });
  assert.deepEqual(asked, ['main'], 'a folder that is not a repository is not asked about again');
  assert.equal(notGit.result.problem, 'not_git');
});

test('a failed read is thrown to the caller, which keeps the totals it had', async () => {
  await assert.rejects(readChangeList(async () => { throw new Error('runner away'); }), /runner away/);
});

test('the column reads the totals itself, only while the panel is shut, and the panel reads the list through the same function', () => {
  const hook = read('../hooks/useChangeTotals.ts');
  assert.match(hook, /if \(!runnerId \|\| !projectId \|\| paused\) return undefined;/);
  assert.match(hook, /\[runnerId, projectId, stamp, paused, onText\]/);
  assert.match(hook, /if \(live && result\.ok\) onText\(summaryText\(result\.summary\.files\)\)/);
  assert.match(hook, /readChangeList\(base => runRead\(\{/);
  assert.doesNotMatch(hook, /path:/, 'only the list is read, never a file\'s lines');
  assert.match(read('./ChangesBlade.tsx'), /await readChangeList\(base => read\(base\)\)/);
  assert.doesNotMatch(read('./ChangesBlade.tsx'), /parseSummary\(job/);
  const chat = read('../pages/Chat.tsx');
  assert.match(chat, /useChangeTotals\(terminal \? \{ runnerId: terminal\.runnerId, projectId: terminal\.projectId \} : null, changesStamp, showChanges, noteChanges\)/);
});

test('a read nobody wants any more cancels its job on the runner at the next look instead of polling to the end', async () => {
  const cancelled = [];
  let wanted = true;
  const job = { id: 'j1', status: 'running' };
  const deps = { start: async () => job, get: async () => job, cancel: async id => { cancelled.push(id); }, sleep: async () => { wanted = false; }, stopped: () => !wanted };
  await assert.rejects(runRead(deps), /stopped/);
  assert.deepEqual(cancelled, ['j1']);

  cancelled.length = 0;
  const polls = [];
  await assert.rejects(runRead({ ...deps, stopped: () => true, get: async id => { polls.push(id); return job; } }), /stopped/);
  assert.deepEqual(cancelled, ['j1']);
  assert.deepEqual(polls, [], 'a read already unwanted when it starts is cancelled without one poll');

  const finished = { id: 'j2', status: 'done', output_tail: 'x' };
  assert.equal((await runRead({ ...deps, start: async () => finished, stopped: () => true })).id, 'j2', 'a read that is already done is returned, not thrown away');
});

test('the second read of the master fallback is not started when nobody wants the answer', async () => {
  const asked = [];
  let wanted = true;
  await assert.rejects(readChangeList(async base => { asked.push(base); wanted = false; return { id: '1', status: 'done', output_tail: NO_MASTER.replace('master', 'main') }; }, () => !wanted), /stopped/);
  assert.deepEqual(asked, ['main']);
});

test('the column\'s read tells runRead when it is no longer wanted, so cleanup cancels the job', () => {
  const hook = read('../hooks/useChangeTotals.ts');
  assert.match(hook, /const stopped = \(\) => !live;/);
  assert.match(hook, /sleep,\s+stopped,\s+\}\), stopped\);/);
  assert.match(hook, /return \(\) => \{ live = false; \};/);
});
