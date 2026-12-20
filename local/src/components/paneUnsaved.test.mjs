// Edits not yet saved in the file reader are never lost silently (components/pagePanelStore.ts), the reader follows its file and keeps its place (components/FileReader.tsx), and the page works out where a
// runner's folder is (hooks/useServerFolder.ts). The browser parts cannot run here; the store can, and the wiring is pinned to the source.
// Run with: node --test src/components/paneUnsaved.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { pagePanel } from './pagePanelStore.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

function asked(answer) {
  const questions = [];
  globalThis.window = { confirm: question => { questions.push(question); return answer; } };
  return questions;
}
function fresh() {
  pagePanel.setAvailable(false);
  pagePanel.setAvailable(true);
  pagePanel.openFile('a.md');
}

test('with nothing unsaved the panel moves on without asking', () => {
  const questions = asked(false);
  fresh();
  pagePanel.openFile('b.md');
  pagePanel.openBrowse();
  pagePanel.close();
  assert.deepEqual(questions, []);
  assert.equal(pagePanel.get().content, null);
});

test('with unsaved edits, every move the person makes asks first, and "no" stays put', () => {
  for (const move of [() => pagePanel.openFile('b.md'), () => pagePanel.openBrowse(), () => pagePanel.openFiles(), () => pagePanel.close(), () => pagePanel.open({ kind: 'html', title: 't', html: '' })]) {
    const questions = asked(false);
    fresh();
    pagePanel.setUnsaved('a.md');
    const content = pagePanel.get().content;
    move();
    assert.equal(questions.length, 1);
    assert.match(questions[0], /Discard your unsaved changes to a\.md\?/);
    assert.equal(pagePanel.get().content, content, 'the file stays open');
    assert.equal(pagePanel.get().unsaved, 'a.md');
  }
});

test('with unsaved edits, "yes" moves on and forgets them', () => {
  asked(true);
  fresh();
  pagePanel.setUnsaved('a.md');
  pagePanel.openFile('b.md');
  assert.equal(pagePanel.get().content.path, 'b.md');
  assert.equal(pagePanel.get().unsaved, null);
});

test('Sonic opening a file never asks and never replaces unsaved edits, and opens normally when there are none', () => {
  const questions = asked(true);
  fresh();
  pagePanel.setUnsaved('a.md');
  pagePanel.openFile('sonic.md', true);
  assert.deepEqual(questions, []);
  assert.equal(pagePanel.get().content.path, 'a.md');
  pagePanel.setUnsaved(null);
  pagePanel.openFile('sonic.md', true);
  assert.equal(pagePanel.get().content.path, 'sonic.md');
});

test('a link inside the reader asks through the same guard, and the panel going away forgets the edit', () => {
  const questions = asked(false);
  fresh();
  assert.equal(pagePanel.confirmLeave(), true);
  pagePanel.setUnsaved('a.md');
  assert.equal(pagePanel.confirmLeave(), false);
  assert.equal(questions.length, 1);
  pagePanel.setAvailable(false);
  assert.equal(pagePanel.get().unsaved, null);
});

test('the chat hands Sonic’s show_file to the panel as not the person’s own doing', () => {
  assert.match(read('../pages/Chat.tsx'), /pagePanel\.openFile\(payload\.path, true\)/);
});

test('the reader follows a file read from disk: a stamp check every two seconds and on focus, a reload that keeps the old text on screen, and a banner instead of a reload when there are unsaved edits', () => {
  const reader = read('./FileReader.tsx');
  assert.match(reader, /const CHECK_EVERY_MS = 2000;/);
  assert.match(reader, /setInterval\(\(\) => void check\(\), CHECK_EVERY_MS\)/);
  assert.match(reader, /window\.addEventListener\('focus', check\)/);
  assert.match(reader, /document\.visibilityState === 'hidden'\) return;/, 'not while the tab is hidden');
  assert.match(reader, /if \(dirtyRef\.current\) setChangedOnDisk\(true\); else setReloads\(count => count \+ 1\);/);
  assert.match(reader, /const loaded: Loaded = result && result\.path === path \? result\.loaded : \{ status: 'loading' \};/, 'a reload of the same file keeps showing it');
  assert.match(reader, /const stamp = source\.stamp \? await source\.stamp\(path\) : undefined;\n\s+const file = await source\.readText\(path\);/, 'stamp first, then text: a change in between is seen next time');
  assert.match(reader, /if \(loadedStamp === undefined\) return undefined;/, 'a runner folder has no stamp, so no checking');
});

test('the folder list is read again when the tab is looked at, but not more often than every five seconds', () => {
  const reader = read('./FileReader.tsx');
  assert.match(reader, /const RELIST_AFTER_MS = 5000;/);
  assert.match(reader, /Date\.now\(\) - listedAt\.current > RELIST_AFTER_MS/);
});

test('leaving a file with edits is guarded in the reader as well as the store, and closing the browser tab warns', () => {
  const reader = read('./FileReader.tsx');
  assert.match(reader, /if \(!pagePanel\.confirmLeave\(\)\) return false;/);
  assert.match(reader, /pagePanel\.setUnsaved\(dirty \? name : null\)/);
  assert.match(reader, /window\.addEventListener\('beforeunload', warn\)/);
  assert.match(reader, /if \(dirty && !window\.confirm\('Discard your unsaved changes\?'\)\) return;/);
});

test('Save goes through onSave only when the text changed, and a refused save leaves the box open with the reason', () => {
  const reader = read('./FileReader.tsx');
  assert.match(reader, /if \(!editing \|\| draft === null \|\| !onSave \|\| saving \|\| !dirty\) return;/);
  assert.match(reader, /const outcome = await onSave\(path, text, draft\);/);
  assert.match(reader, /setEditNote\(saveFailure\(outcome\.errors\)\);/);
  assert.match(reader, /canEdit = editBlock\(path, [^;]*getSource\(\)\?\.kind === 'browser' && !!onSave\)/, 'only a folder read from disk, and only when the page can save');
});

test('the page asks the server who filled the folder, and a runner’s folder wins over one in this browser', () => {
  const hook = read('../hooks/useServerFolder.ts');
  assert.match(hook, /status\.connected \? \(status\.source === 'runner' \? 'runner' : 'browser'\) : null/);
  assert.match(hook, /window\.addEventListener\('focus', ask\)/);
  assert.match(hook, /const wait = 10_000 - \(Date\.now\(\) - last\);/, 'not on every focus');
  assert.match(hook, /if \(later === undefined\) later = setTimeout\(\(\) => \{ later = undefined; ask\(\); \}, wait\);/, 'a focus inside the wait is asked for later, not dropped');
  assert.match(hook, /clearTimeout\(later\)/);
  assert.match(hook, /document\.visibilityState === 'hidden'\) return;/, 'not while hidden');
  const chat = read('../pages/Chat.tsx');
  assert.match(chat, /if \(folderOriginRef\.current === 'runner'\) return runnerFolderSource\(\);/);
  assert.match(chat, /useServerFolder\(!isEmbedded && !isGuestPrincipal\(principal\)/);
});

test('a page from a runner’s folder is never drawn: the reader and the panel both say why', () => {
  assert.match(read('./FileReader.tsx'), /if \(source\.kind === 'server'\) throw new Error\(PAGES_NEED_BROWSER\);/);
  assert.match(read('./PagePanel.tsx'), /if \(getSource\(\)\?\.kind === 'server'\) throw new Error\('Pages open from a folder connected in this browser\./);
});

test('the server reads go to the two read-only routes, the path travelling encoded', () => {
  const api = read('../api.ts');
  assert.match(api, /\/api\/local-workspace\/files`/);
  assert.match(api, /\/api\/local-workspace\/file\?path=\$\{encodeURIComponent\(path\)\}`/);
});

test('a picture whose address was revoked is not drawn from it: the result goes with the address', () => {
  assert.match(read('./MarkdownFile.tsx'), /return \(\) => \{ live = false; if \(made\) \{ URL\.revokeObjectURL\(made\); setResult\(null\); \} \};/);
});
