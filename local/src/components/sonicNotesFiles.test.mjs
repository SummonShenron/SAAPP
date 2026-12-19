// Run with: node --test src/components/sonicNotesFiles.test.mjs   (from local/)
// Notes files in Sonic's own folder (2026-12-18): `.sonic/notes/<name>.md`, the detail memory.md points to. The card names its file, Apply and Undo save to that file, and the drawer lists and edits them.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { MEMORY_PATH, NOTES_PATH, memoryCardActions, memoryCardWording, parseMemoryProposal } from './sonicFolderCore.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

// The shape backend/services/sonic_folder_tools.py propose() makes for a notes file (a new one: revision 0, nothing before it).
const notesEvent = {
  event: 'memory_proposal', proposal_id: 'n1', summary: 'A new file, notes/guitar.md', folder: "Sonic's .sonic folder", file: 'guitar.md',
  files: [{ path: '.sonic/notes/guitar.md', kind: 'create', format: 'text', diff: '--- /dev/null\n+++ b\n+# Guitar', additions: 1, deletions: 0 }],
  base_rev: 0, before: '', after: '# Guitar\n\nUse 10s.\n', must_ask: '',
};
const memoryEvent = { ...notesEvent, proposal_id: 'm1', summary: 'A change to memory.md', file: '', files: [{ ...notesEvent.files[0], path: '.sonic/memory.md' }], base_rev: 3, before: '# Memory\n', after: '# Memory\n\nx\n' };

test('a card for a notes file is read with its file name, and memory.md cards (also from an older server with no file field) have none', () => {
  const card = parseMemoryProposal(notesEvent);
  assert.equal(card.file, 'guitar.md');
  assert.equal(card.base_rev, 0);
  assert.equal(card.files[0].path, '.sonic/notes/guitar.md');
  assert.equal(parseMemoryProposal(memoryEvent).file, '');
  const { file, ...older } = memoryEvent;
  assert.equal(parseMemoryProposal(older).file, '');
  assert.equal(NOTES_PATH, '.sonic/notes/');
  assert.equal(MEMORY_PATH, '.sonic/memory.md');
});

test('a card whose diff is of a different file than the save would go to is refused', () => {
  for (const bad of [
    { file: '' },                                                  // a notes diff that would be saved over memory.md
    { file: 'other.md' },                                          // a diff of guitar.md saved into other.md
    { files: [{ ...notesEvent.files[0], path: '.sonic/memory.md' }] },          // a memory diff that would be saved into guitar.md
    { file: 'a/b.md', files: [{ ...notesEvent.files[0], path: '.sonic/notes/a/b.md' }] },
    { file: 'a\\b.md', files: [{ ...notesEvent.files[0], path: '.sonic/notes/a\\b.md' }] },
    { file: '../memory.md', files: [{ ...notesEvent.files[0], path: '.sonic/notes/../memory.md' }] },
    { file: 7 },
  ]) {
    assert.equal(parseMemoryProposal({ ...notesEvent, ...bad }), null, JSON.stringify(bad));
  }
});

test('Apply saves the file the card is about and Undo puts back what was there in that same file, over the revision Apply made', async () => {
  const calls = [];
  const actions = memoryCardActions(async (text, baseRev, source, file) => { calls.push([text, baseRev, source, file]); return { text, rev: baseRev + 1 }; });
  assert.deepEqual(await actions.apply(parseMemoryProposal(notesEvent)), { ok: true, filesChanged: 1 });
  assert.deepEqual(await actions.undo('n1'), { ok: true, filesRestored: 1 });
  assert.deepEqual(calls, [['# Guitar\n\nUse 10s.\n', 0, 'card', 'guitar.md'], ['', 1, 'undo', 'guitar.md']]);          // Undo of a new file sends nothing: the server removes it
  assert.deepEqual(await actions.apply(parseMemoryProposal(memoryEvent)), { ok: true, filesChanged: 1 });
  assert.deepEqual(calls[2], ['# Memory\n\nx\n', 3, 'card', '']);          // memory.md still goes to memory.md
  assert.deepEqual(await actions.undo('m1'), { ok: true, filesRestored: 1 });
  assert.deepEqual(calls[3], ['# Memory\n', 4, 'undo', '']);
});

test('the card says which file it is about', () => {
  assert.deepEqual(memoryCardWording(''), {
    applied: 'Saved to memory.md.', autoApplied: 'Saved to memory.md automatically (your edit-approval setting).', undone: 'Undone. memory.md is as it was before.',
    declined: 'Declined. memory.md was not changed.', apply: 'Save to memory.md',
  });
  const notes = memoryCardWording('guitar.md');
  assert.equal(notes.apply, 'Save to notes/guitar.md');
  assert.equal(notes.applied, 'Saved to notes/guitar.md.');
  assert.equal(notes.undone, 'Undone. notes/guitar.md is as it was before.');
  assert.equal(notes.declined, 'Declined. notes/guitar.md was not changed.');
  assert.match(notes.autoApplied, /^Saved to notes\/guitar\.md automatically/);
});

test('the chat page sends the file to the save and draws each card in its file\'s words', () => {
  const chat = read('../pages/Chat.tsx');
  assert.match(chat, /\(text, baseRev, source, file\) => api\.saveSonicMemory\(text, baseRev, source, file\)/);
  assert.match(chat, /wording=\{memoryCardWording\(proposal\.file\)\}/);
  const api = read('../api.ts');
  assert.match(api, /saveSonicMemory\(text: string, baseRev: number, source: 'card' \| 'undo' \| 'editor', file = ''\)/);
});

test('the drawer lists the notes files, edits one over its own revision, and a save of nothing is confirmed because it deletes the file', () => {
  const drawer = read('./SonicFolderDrawer.tsx');
  assert.match(drawer, /notes\.length > 0 && <GroupHeader label="notes\/" id="notes"/);          // the header is a toggle button now, not a plain div
  assert.match(drawer, /api\.saveSonicMemory\(d\.draft, d\.rev, 'editor', item\.title\)/);
  assert.match(drawer, /if \(!d\.draft\.trim\(\) && !window\.confirm\(`Saving an empty file deletes notes\/\$\{item\.title\}\. Delete it\?`\)\) return;/);
  assert.match(drawer, /if \(result\.rev === 0\) \{/);          // the server's answer to a removal
  assert.match(drawer, /notes: \(now\.notes \?\? \[\]\)\.filter\(f => f\.id !== id\)/);          // Delete takes it out of the list
  assert.match(drawer, /afterReload\(old, \{ text: item\.text, rev: item\.rev \}\)/);          // unsaved text is never replaced by a reload
  assert.match(drawer, /const noteUnsaved = Object\.values\(noteDraftsRef\.current\)\.some\(d => d\.draft !== d\.saved\);/);
  assert.match(drawer, /if \(noteUnsaved && !window\.confirm\('Close without saving your changes to a notes file\?'\)\) return;/);
  assert.match(drawer, /const limitHere = folder\.limits\.max_topic_chars;\s+const st = editorState\(d\.draft, d\.saved, limitHere, saving\);/);          // a notes file's own limit, not memory.md's
  assert.match(drawer, /editorState\(d\.draft, d\.saved, folder\?\.limits\.max_topic_chars \?\? 0, saving\)\.canSave/);          // and the save checks it again
});
