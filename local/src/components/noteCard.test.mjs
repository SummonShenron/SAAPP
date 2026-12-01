// Run with: node --test src/components/noteCard.test.mjs   (from local/)
// What Sonic saved to the person's notes, shown under its reply with Undo (components/noteCardLogic.ts and NoteCard.tsx), and the Notes and Scratch topics on the Memory page. The server's side is
// backend/tests/test_sonic_folder*.py; the event's shape is backend/services/sonic_folder_tools.py note_card.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { noteHeading, parseNoteCard, undoLine, withNoteCard } from './noteCardLogic.ts';
import { ALL_TOPIC, NOTES, SCRATCH, activeTopicOf, isFolderTopic, topicFromQuery, topicList } from '../pages/memoryTopics.ts';
import { toolStepLabel } from './traceFacts.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const EVENT = { event: 'note_card', note_id: 'n1', rev: 2, title: 'Guitar plan', text: 'Buy a tuner.', mode: 'added' };

test('a card is drawn only from a whole event', () => {
  assert.deepEqual(parseNoteCard(EVENT), { note_id: 'n1', rev: 2, title: 'Guitar plan', text: 'Buy a tuner.', mode: 'added' });
  for (const broken of [null, 'x', {}, { ...EVENT, note_id: '' }, { ...EVENT, title: '  ' }, { ...EVENT, text: '  ' }, { ...EVENT, rev: 0 }, { ...EVENT, rev: 1.5 }, { ...EVENT, rev: '2' }, { ...EVENT, mode: 'deleted' }]) {
    assert.equal(parseNoteCard(broken), null, JSON.stringify(broken));
  }
});

test('a second save to the same note in one reply takes Undo off the first card, and not off another note\'s', () => {
  const first = parseNoteCard({ ...EVENT, rev: 1, mode: 'created' });
  const other = parseNoteCard({ ...EVENT, note_id: 'n2' });
  const again = parseNoteCard(EVENT);
  const cards = withNoteCard(withNoteCard(withNoteCard(undefined, first), other), again);
  assert.deepEqual(cards.map(c => [c.note_id, c.rev, !!c.superseded]), [['n1', 1, true], ['n2', 2, false], ['n1', 2, false]]);
  assert.equal(first.superseded, undefined, 'the card passed in is not changed');
});

test('the words on the card say what happened', () => {
  assert.equal(noteHeading('created'), 'Saved to your notes');
  assert.equal(noteHeading('added'), 'Added to your note');
  assert.equal(noteHeading('replaced'), 'Rewrote your note');
  assert.match(undoLine('removed'), /removed/);
  assert.match(undoLine('restored'), /as it was before/);
  assert.match(undoLine('changed'), /nothing was undone/);
  assert.match(undoLine('missing'), /no longer there/);
});

test('the card undoes exactly the save it shows, offers it once, and links to the notes', () => {
  const card = read('./NoteCard.tsx');
  assert.match(card, /api\.undoSonicNote\(card\.note_id, card\.rev\)/);
  assert.match(card, /\{!card\.superseded && state\.kind !== 'undone' && \(/);
  assert.match(card, /if \(state\.kind !== 'saved'\) return;/);
  assert.match(card, /<Link className="note-link" to="\/memory\?topic=notes">/);
});

test('the chat page adds each card to the reply being written and draws them', () => {
  const chat = read('../pages/Chat.tsx');
  assert.match(chat, /if \(payload\.event === 'note_card'\) \{[\s\S]{0,400}parseNoteCard\(payload\);[\s\S]{0,400}noteCards: withNoteCard\(updated\[lastIndex\]\.noteCards, card\)/);
  assert.match(chat, /\{msg\.noteCards\?\.map\(card => <NoteCard key=\{`\$\{card\.note_id\}-\$\{card\.rev\}`\} card=\{card\} \/>\)\}/);
});

test('the API calls match the server\'s routes', () => {
  const api = read('../api.ts');
  assert.match(api, /fetch\(`\$\{BASE_URL\}\/api\/sonic-folder`, \{ headers/);
  assert.match(api, /api\/sonic-folder\/\$\{encodeURIComponent\(id\)\}`, \{\n    method: 'PUT',/);
  assert.match(api, /api\/sonic-folder\/\$\{encodeURIComponent\(id\)\}`, \{ method: 'DELETE'/);
  assert.match(api, /api\/sonic-folder\/\$\{encodeURIComponent\(id\)\}\/undo`, \{\n    method: 'POST',[\s\S]{0,160}JSON\.stringify\(\{ rev \}\)/);
  for (const name of ['getSonicFolder', 'editSonicNote', 'deleteSonicItem', 'undoSonicNote']) assert.match(api, new RegExp(`\\n  ${name},\\n`), name);
});

test('notes and scratch files are topics only while they have something, and a link can ask for one', () => {
  assert.deepEqual(topicList(['goal'], 0, 0, 2, 1), [NOTES, SCRATCH, 'all', 'goal']);
  assert.deepEqual(topicList(['goal'], 0, 0, 0, 0), ['all', 'goal']);
  assert.equal(activeTopicOf(NOTES, [], 0, 0, 1, 0), NOTES);
  assert.equal(activeTopicOf(NOTES, [], 0, 0, 0, 1), ALL_TOPIC);
  assert.equal(activeTopicOf(SCRATCH, [], 0, 0, 0, 1), SCRATCH);
  assert.equal(activeTopicOf(SCRATCH, [], 0, 0, 1, 0), ALL_TOPIC);
  assert.equal(activeTopicOf(NOTES, [], 0), ALL_TOPIC);
  assert.ok(isFolderTopic(NOTES) && isFolderTopic(SCRATCH) && !isFolderTopic(ALL_TOPIC) && !isFolderTopic('goal'));
  assert.equal(topicFromQuery('notes'), NOTES);
  assert.equal(topicFromQuery('scratch'), SCRATCH);
  assert.equal(topicFromQuery(null), ALL_TOPIC);
  assert.equal(topicFromQuery('anything'), ALL_TOPIC);
});

test('the Memory page loads the folder, follows the link, draws the list and clears it with Clear All', () => {
  const page = read('../pages/Memory.tsx');
  assert.match(page, /api\.getSonicFolder\(\)/);
  assert.match(page, /const askedTopic = searchParams\.get\('topic'\);/);
  assert.match(page, /if \(askedTopic !== seenAsk\) \{\s+setSeenAsk\(askedTopic\);\s+if \(topicFromQuery\(askedTopic\) !== ALL_TOPIC\) setTopic\(topicFromQuery\(askedTopic\)\);/);
  assert.match(page, /\{isFolderTopic\(activeTopic\) && \(\s+<SonicFolderPanel/);
  assert.match(page, /setFolder\(prev => \(\{ \.\.\.prev, notes: \[\], scratch: \[\] \}\)\);/);
  assert.match(page, /and the notes you asked Sonic to keep along with its scratch files\./);
  assert.match(page, /folder\.notes\.length === 0 && folder\.scratch\.length === 0\)\}/);
});

test('a scratch file can be read and deleted but not edited, and deleting asks first', () => {
  const panel = read('./SonicFolderPanel.tsx');
  assert.match(panel, /\{notes && <button[^>]*onClick=\{\(\) => startEditing\(item\)\}>Edit<\/button>\}/);
  assert.match(panel, /if \(!window\.confirm\(`Delete "\$\{item\.title\}"\? This cannot be undone\.`\)\) return;/);
});

test('the trace names the new tools', () => {
  assert.equal(toolStepLabel('save_note'), 'Saved a note');
  assert.equal(toolStepLabel('read_notes'), 'Checked your notes');
  assert.equal(toolStepLabel('scratch_file'), 'Used a scratch file');
  assert.equal(toolStepLabel('run_scratch'), 'Ran a scratch script');
});
