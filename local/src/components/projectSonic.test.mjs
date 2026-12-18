// Run with: node --test src/components/projectSonic.test.mjs   (from local/)
// The `.sonic/` folder of the connected project in the folder drawer (2026-12-18): Sonic wrote .sonic/review-checklist.md through an edit card and the drawer, which only read SAAPP's own copy,
// never showed it. The fake folder below follows what the File System Access API does: a missing entry throws a DOMException-like NotFoundError, entries are kind 'file' or 'directory'.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { MAX_DEPTH, MAX_FILES, MAX_TEXT_BYTES, PROJECT_FILES_CHANGED_EVENT, listProjectSonic, projectDownloadName, readProjectSonicFile, safeParts } from './projectSonic.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const notFound = () => Object.assign(new Error('not found'), { name: 'NotFoundError' });
const isSecret = lower => lower === '.env' || lower.endsWith('.pem');

/** A folder from a plain object: a string is a file's text, an object is a folder. */
function dir(name, tree) {
  return {
    kind: 'directory', name,
    async *values() { for (const [key, value] of Object.entries(tree)) yield typeof value === 'object' ? dir(key, value) : file(key, value); },
    async getDirectoryHandle(child) { if (typeof tree[child] !== 'object') throw notFound(); return dir(child, tree[child]); },
    async getFileHandle(child) { if (typeof tree[child] !== 'string') throw notFound(); return file(child, tree[child]); },
  };
}
function file(name, text) {
  return { kind: 'file', name, async getFile() { return { size: text.length, lastModified: 1000, text: async () => text }; } };
}

test('every file Sonic put in .sonic/ is listed, folders included, sorted, and a secret-looking file is left out', async () => {
  const root = dir('project', { '.sonic': { 'review-checklist.md': '# Review\n', 'AGENTS.md': 'rules', skills: { 'b.md': 'b', 'a.md': 'a' }, '.env': 'KEY=1', 'ca.pem': 'x' }, 'src': {} });
  const listing = await listProjectSonic(root, isSecret);
  assert.equal(listing.status, 'ok');
  assert.deepEqual(listing.files.map(f => f.path), ['AGENTS.md', 'review-checklist.md', 'skills/a.md', 'skills/b.md']);
  assert.equal(listing.truncated, false);
  assert.equal(listing.files[1].size, '# Review\n'.length);
});

test('a project with no .sonic folder, or one that is a file, lists nothing and does not fail', async () => {
  assert.deepEqual(await listProjectSonic(dir('p', { src: {} }), isSecret), { status: 'none' });
  assert.deepEqual(await listProjectSonic(dir('p', { '.sonic': 'a file' }), isSecret), { status: 'none' });
});

test('an error that is not "missing" is not hidden', async () => {
  const root = dir('p', {});
  root.getDirectoryHandle = async () => { throw Object.assign(new Error('denied'), { name: 'NotAllowedError' }); };
  await assert.rejects(() => listProjectSonic(root, isSecret), /denied/);
});

test('the list is capped, folders are not entered past the depth limit or in node_modules, and the cap is reported', async () => {
  const many = Object.fromEntries(Array.from({ length: MAX_FILES + 5 }, (_, i) => [`f${String(i).padStart(3, '0')}.md`, 'x']));
  const capped = await listProjectSonic(dir('p', { '.sonic': many }), isSecret);
  assert.equal(capped.files.length, MAX_FILES);
  assert.equal(capped.truncated, true);

  let deep = { 'bottom.md': 'x' };
  for (let i = 0; i < MAX_DEPTH; i += 1) deep = { [`d${i}`]: deep };
  const nested = await listProjectSonic(dir('p', { '.sonic': { 'top.md': 'x', ...deep, node_modules: { 'lib.md': 'x' } } }), isSecret);
  assert.deepEqual(nested.files.map(f => f.path), ['top.md']);
  assert.equal(nested.truncated, true);
});

test('a file is read by its path, and a path that could leave .sonic/ is refused before anything is read', async () => {
  const root = dir('p', { '.sonic': { 'a.md': 'hello', skills: { 'x.md': 'inner' } }, 'secret.txt': 'top secret' });
  assert.deepEqual(await readProjectSonicFile(root, 'a.md', isSecret), { ok: true, text: 'hello' });
  assert.deepEqual(await readProjectSonicFile(root, 'skills/x.md', isSecret), { ok: true, text: 'inner' });
  for (const bad of ['../secret.txt', 'skills/../../secret.txt', '/a.md', 'a.md/', 'skills//x.md', './a.md', 'skills\\x.md', '']) {
    const result = await readProjectSonicFile(root, bad, isSecret);
    assert.equal(result.ok, false, bad);
    assert.equal(safeParts(bad), null, bad);
  }
});

test('a file that is gone, too big, not text or secret-looking says so instead of failing', async () => {
  const root = dir('p', { '.sonic': { 'big.md': 'x'.repeat(MAX_TEXT_BYTES + 1), 'bin.dat': 'a\u0000b', '.env': 'KEY=1', 'ok.md': 'fine' } });
  assert.match((await readProjectSonicFile(root, 'gone.md', isSecret)).reason, /no longer/);
  assert.match((await readProjectSonicFile(root, 'big.md', isSecret)).reason, /too big/);
  assert.match((await readProjectSonicFile(root, 'bin.dat', isSecret)).reason, /not text/);
  assert.match((await readProjectSonicFile(root, '.env', isSecret)).reason, /secret/);
  assert.equal((await readProjectSonicFile(root, 'ok.md', isSecret)).ok, true);
  assert.equal((await readProjectSonicFile(dir('p', {}), 'a.md', isSecret)).ok, false);          // no .sonic folder at all
});

test('a download is named after the file and cannot carry a folder or odd characters', () => {
  assert.equal(projectDownloadName('review-checklist.md'), 'review-checklist.md');
  assert.equal(projectDownloadName('skills/my notes.md'), 'my_notes.md');
  assert.equal(projectDownloadName(''), 'file.txt');
});

test('applying or undoing an edit card tells the drawer, and the drawer listens and shows the project group read only', () => {
  const hook = read('../hooks/useLocalWorkspace.ts');
  const apply = hook.slice(hook.indexOf('const applyEdits'), hook.indexOf('const undoEdits'));
  const undo = hook.slice(hook.indexOf('const undoEdits'), hook.indexOf('const ensureSynced'));
  assert.ok(apply.includes('PROJECT_FILES_CHANGED_EVENT'), 'apply must dispatch');
  assert.ok(undo.includes('PROJECT_FILES_CHANGED_EVENT'), 'undo must dispatch');
  assert.ok(apply.indexOf('await applyProposal') < apply.indexOf('PROJECT_FILES_CHANGED_EVENT'), 'after the files are written, not before');
  assert.equal(PROJECT_FILES_CHANGED_EVENT, 'sonic-project-files-changed');

  const drawer = read('./SonicFolderDrawer.tsx');
  assert.ok(drawer.includes('addEventListener(PROJECT_FILES_CHANGED_EVENT'));
  assert.ok(drawer.includes('removeEventListener(PROJECT_FILES_CHANGED_EVENT'));
  assert.ok(drawer.includes("hasReadPermission(handle, ask)"), 'permission is only asked for from a click');
  assert.ok(drawer.includes('loadProject(true)') && drawer.includes('onClick={() => { void loadProject(true); }}'));
  assert.ok(!drawer.includes('createWritable') && !/\bremoveEntry\b/.test(drawer), 'nothing in the drawer writes to the project');
});
