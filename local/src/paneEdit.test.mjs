// Saving a file from the file pane (paneEdit.ts): when Edit is offered, the proposal it makes, and what a refused save says. The write itself is Sonic's own apply (localEdits.ts), tested in its own files.
// Run with: node --test src/paneEdit.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { applyReplace, planEdits } from './localEditsCore.ts';
import { boxText, editBlock, paneEditProposal, saveFailure } from './paneEdit.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const file = (text, truncated = false) => ({ text, truncated });

test('Edit is offered for a whole text, markdown or code file in a folder that can be written to, and says why when it is not', () => {
  assert.deepEqual(editBlock('notes/a.md', file('# a'), true), { allowed: true });
  assert.deepEqual(editBlock('src/app.py', file('x = 1'), true), { allowed: true });
  assert.deepEqual(editBlock('notes.txt', file('hi'), true), { allowed: true });
  assert.deepEqual(editBlock('notes/a.md', file('# a'), false), { allowed: false, why: null }, 'a runner folder or no write access: no button, no lecture');
  assert.equal(editBlock('notes/a.md', file('# a', true), true).why, 'This file is too long to edit here: only the start of it is shown.');
  assert.deepEqual(editBlock('notes/empty.md', file(''), true), { allowed: false, why: null });
  assert.deepEqual(editBlock('logo.png', file('x'), true), { allowed: false, why: null });
  assert.deepEqual(editBlock('page.html', file('<p>'), true), { allowed: false, why: null }, 'a page opens in its sandbox, it is not edited here');
});

test('a file Sonic’s own rules never write to is not editable here either', () => {
  for (const path of ['.env', 'config/credentials.json', 'secrets/key.pem', '.git/config', 'node_modules/x/index.js']) {
    const result = editBlock(path, file('x'), true);
    assert.equal(result.allowed, false, path);
  }
});

test('the proposal is one whole-file replacement of what was read by what was typed, named for the file', () => {
  const proposal = paneEditProposal('docs/guide.md', '# Old\n', '# New\n', 'proj', 'pane-1');
  assert.deepEqual(proposal, {
    proposal_id: 'pane-1', summary: 'Edited guide.md in the file pane', folder: 'proj', files: [],
    edits: [{ type: 'replace', path: 'docs/guide.md', old_string: '# Old\n', new_string: '# New\n' }],
  });
  assert.equal(paneEditProposal('top.md', 'a', 'b', 'p', 'x').summary, 'Edited top.md in the file pane');
});

test('applied by the real edit rules, the proposal changes the file, keeps its line endings, and is refused if the file moved on', async () => {
  const before = 'one\r\ntwo\r\nthree\r\n';
  const typed = boxText(before).replace('two', 'TWO');
  const proposal = paneEditProposal('a.txt', before, typed, 'p', 'x');
  const edit = proposal.edits[0];
  const done = applyReplace(before, edit.old_string, edit.new_string);
  assert.deepEqual(done, { ok: true, content: 'one\r\nTWO\r\nthree\r\n' });
  // The file changed on disk after it was opened: the same proposal is refused, nothing is overwritten.
  const moved = applyReplace('one\r\ntwo changed elsewhere\r\nthree\r\n', edit.old_string, edit.new_string);
  assert.equal(moved.ok, false);
  assert.match(saveFailure([moved.error]), /changed on disk after you opened it, so your edit was not saved \(nothing was overwritten\)/);
});

test('through the planner too: a proposal for a file that is not there is an error, not a new file', async () => {
  const proposal = paneEditProposal('gone.md', 'a', 'b', 'p', 'x');
  const plan = await planEdits(proposal.edits, async () => null);
  assert.equal(plan.ok, false);
  const found = await planEdits(proposal.edits, async () => 'a');
  assert.equal(found.ok, true);
  assert.equal(found.changes[0].after, 'b');
});

test('an untouched file typed back is not a change, and a text box’s line endings do not count as one', () => {
  assert.equal(boxText('a\r\nb\r\n'), 'a\nb\n');
  assert.equal(boxText('a\nb\n'), 'a\nb\n');
});

test('a failed save says the plain thing, and keeps any other reason as it was', () => {
  assert.match(saveFailure(['the text to replace is no longer in the file']), /changed on disk/);
  assert.match(saveFailure(['the text to replace now matches more than one place in the file']), /changed on disk/);
  assert.equal(saveFailure(['Permission to write to the folder was not given.']), 'Permission to write to the folder was not given.');
  assert.equal(saveFailure([]), 'The file could not be saved.');
});

test('Chat saves through the same apply Sonic’s edits use, only when the folder can be written and is not a runner’s', () => {
  const chat = read('./pages/Chat.tsx');
  assert.match(chat, /localEditActionsRef\.current\.apply\(paneEditProposal\(path, before, after, workspace\.folderName \?\? '', `pane-\$\{crypto\.randomUUID\(\)\}`\)\)/);
  assert.match(chat, /onSave=\{workspace\.canEdit && folderOrigin !== 'runner' \? savePaneEdit : undefined\}/);
  const edit = read('./paneEdit.ts').replace(/\/\/.*/g, '');
  assert.doesNotMatch(edit, /createWritable|showDirectoryPicker|fetch\(/, 'no second way to write to the disk');
});
