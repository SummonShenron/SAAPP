// Run with: node --test src/components/sonicFolder.test.mjs   (from local/)
// Sonic's own .sonic folder on the page (2026-12-02): the diff card for a change to memory.md, the folder button in the top bar, and the panel where memory.md is read and edited.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { MEMORY_PATH, afterReload, asEditProposal, decideMemoryAuto, editorState, memoryCardActions, parseMemoryProposal, tabDownloadName, withMemoryProposal } from './sonicFolderCore.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

// The shape backend/services/sonic_folder_tools.py propose() makes, sent as the `memory_proposal` event.
const event = {
  event: 'memory_proposal', proposal_id: 'p1', summary: 'A change to memory.md', folder: "Sonic's .sonic folder",
  files: [{ path: '.sonic/memory.md', kind: 'edit', format: 'text', diff: '--- a\n+++ b\n+x', additions: 1, deletions: 0 }],
  base_rev: 3, before: '# Memory\n', after: '# Memory\n\nx\n', must_ask: '',
};

test('a proposal is read from the event, and one that could not be drawn or saved is refused', () => {
  const card = parseMemoryProposal(event);
  assert.equal(card.base_rev, 3);
  assert.equal(card.after, '# Memory\n\nx\n');
  assert.equal(card.must_ask, '');
  assert.equal(parseMemoryProposal({ ...event, base_rev: 0, before: '' }).base_rev, 0);          // the first save of the file
  for (const bad of [{ proposal_id: '' }, { base_rev: -1 }, { base_rev: '3' }, { base_rev: undefined }, { after: undefined }, { before: null }, { files: [] },
    { files: [{ ...event.files[0], path: '.sonic/AGENTS.md' }] }, { files: [event.files[0], event.files[0]] }]) {
    assert.equal(parseMemoryProposal({ ...event, ...bad }), null, JSON.stringify(bad));
  }
  assert.equal(parseMemoryProposal(null), null);
  assert.equal(MEMORY_PATH, '.sonic/memory.md');
});

test('the card carries no folder edits, so nothing can be written to the connected folder', () => {
  const drawn = asEditProposal(parseMemoryProposal(event));
  assert.deepEqual(drawn.edits, []);
  assert.equal(drawn.files[0].path, '.sonic/memory.md');
  assert.equal(drawn.proposal_id, 'p1');
});

test('a card the turn waits on says so, and is answered to its own address', () => {
  const held = parseMemoryProposal({ ...event, awaiting_decision: true });
  assert.equal(held.awaiting, true);
  assert.equal(asEditProposal(held).awaiting, true);
  assert.equal(parseMemoryProposal(event).awaiting, false);
  const chat = read('../pages/Chat.tsx');
  // The turn waiting is what Mini Patchy watches (turnWaiting.ts), quietly when the setting applies it.
  assert.match(chat, /payload\.event === 'memory_proposal'[\s\S]{0,900}if \(proposal\.awaiting\) \{\s+awaitedProposalRef\.current = proposal\.proposal_id;\s+turnAsked\(proposal\.proposal_id, decision\.auto\);/);
  assert.match(chat, /onDecision=\{\(proposalId, outcome, reason\) => localEditActionsRef\.current\.decideMemory\(proposalId, outcome, reason\)\}/);
  assert.match(chat, /if \(outcome !== 'undone'\) decideOnProposal\(proposalId, outcome, reason, api\.reportMemoryDecision\);/);
  assert.match(chat, /decide: decideOnProposal, decideMemory: decideOnMemory,[\s\S]*decide: decideOnProposal, decideMemory: decideOnMemory,/);
  assert.match(read('../api.ts'), /\/api\/sonic-folder\/proposals\/\$\{encodeURIComponent\(proposalId\)\}\/decision/);
  assert.match(read('../../../app.py'), /@app\.post\("\/api\/sonic-folder\/proposals\/\{proposal_id\}\/decision"\)/);
  assert.match(read('./LocalEditCard.tsx'), /onClick=\{declinable && !proposal\.awaiting \? decline : \(\) => setDeclining\(true\)\}/);          // a waiting turn can be told why
});

test('a change offered after a reply goes under it, and the turn is not waiting on it', () => {
  const offered = parseMemoryProposal({ ...event, awaiting_decision: false, after_reply: true });
  assert.equal(offered.afterReply, true);
  assert.equal(offered.awaiting, false);
  assert.equal(parseMemoryProposal(event).afterReply, false);
  const chat = read('../pages/Chat.tsx');
  assert.match(chat, /filter\(proposal => !!proposal\.afterReply === afterReply\)/);
  assert.match(chat, /\(memoryCards\(false\) \?\? \[\]\)\.map[\s\S]*<div className="message-text">[\s\S]{0,200}<\/div>\s+\{memoryCards\(true\)\}/);          // one asked for above the answer, one offered under it
});

test('the edit-approval setting counts, except after text written by someone else', () => {
  const card = parseMemoryProposal(event);
  assert.equal(decideMemoryAuto('ask', card, [], 1000).auto, false);
  assert.equal(decideMemoryAuto('sonic', card, [], 1000).auto, true);
  assert.equal(decideMemoryAuto('session', card, [], 1000).auto, true);
  const outside = parseMemoryProposal({ ...event, must_ask: 'Sonic read text written by someone else in this message' });
  for (const level of ['ask', 'sonic', 'session']) assert.equal(decideMemoryAuto(level, outside, [], 1000).auto, false, level);
  assert.match(decideMemoryAuto('session', outside, [], 1000).reason, /someone else/);
  assert.equal(decideMemoryAuto('sonic', card, [1, 2, 3, 4, 5, 6], 1000).auto, false);          // the same burst limit as folder changes
});

test('a reply keeps each proposal once', () => {
  const one = parseMemoryProposal(event);
  assert.equal(withMemoryProposal(undefined, one).length, 1);
  assert.equal(withMemoryProposal([one], one).length, 1);
  assert.equal(withMemoryProposal([one], { ...one, proposal_id: 'p2' }).length, 2);
});

test('Apply saves what the card showed over its revision, and Undo puts the old text back over the revision Apply made', async () => {
  const calls = [];
  let told = 0;
  const actions = memoryCardActions(async (text, baseRev, source) => { calls.push([text, baseRev, source]); return { text, rev: baseRev + 1 }; }, () => { told += 1; });
  assert.deepEqual(await actions.apply(parseMemoryProposal(event)), { ok: true, filesChanged: 1 });
  assert.deepEqual(await actions.undo('p1'), { ok: true, filesRestored: 1 });
  assert.deepEqual(calls, [['# Memory\n\nx\n', 3, 'card'], ['# Memory\n', 4, 'undo']]);
  assert.equal(told, 2);
  assert.equal((await actions.undo('p1')).ok, false);          // already undone
  assert.equal(calls.length, 2);
});

test('a refused save is shown as the server worded it, and nothing is left to undo', async () => {
  let told = 0;
  const actions = memoryCardActions(async () => { throw new Error('memory.md has changed since this was made, so nothing was saved.'); }, () => { told += 1; });
  const result = await actions.apply(parseMemoryProposal(event));
  assert.deepEqual(result, { ok: false, errors: ['memory.md has changed since this was made, so nothing was saved.'] });
  assert.equal((await actions.undo('p1')).ok, false);
  assert.equal(told, 0);
});

test('Save is offered only for a change that fits', () => {
  assert.deepEqual(editorState('a', 'a', 100, false), { dirty: false, tooLong: false, canSave: false });
  assert.deepEqual(editorState('ab', 'a', 100, false), { dirty: true, tooLong: false, canSave: true });
  assert.equal(editorState('ab', 'a', 100, true).canSave, false);
  assert.deepEqual(editorState('abcd', 'a', 3, false), { dirty: true, tooLong: true, canSave: false });
  assert.equal(editorState('abc', 'a', 3, false).canSave, true);
});

test('reading the file again never replaces text that has not been saved', () => {
  const untouched = { draft: 'old', saved: 'old', rev: 1 };
  assert.deepEqual(afterReload(untouched, { text: 'new', rev: 2 }), { draft: 'new', saved: 'new', rev: 2, changedUnderneath: false });
  const typing = { draft: 'mine', saved: 'old', rev: 1 };
  assert.deepEqual(afterReload(typing, { text: 'new', rev: 2 }), { draft: 'mine', saved: 'old', rev: 1, changedUnderneath: true });          // still against rev 1, so a save is refused
  assert.equal(afterReload(typing, { text: 'old', rev: 1 }).changedUnderneath, false);
});

test('the chat draws a diff card for the event the server sends, with its own words and no folder handlers', () => {
  const chat = read('../pages/Chat.tsx');
  const app = read('../../../app.py');
  assert.match(app, /'event': 'memory_proposal'/);
  assert.match(chat, /payload\.event === 'memory_proposal'/);
  assert.match(chat, /decideMemoryAuto\(approvalLevelRef\.current, proposal, autoAppliedAtRef\.current, Date\.now\(\)\)/);
  assert.match(chat, /<LocalEditCard\s+key=\{proposal\.proposal_id\}\s+proposal=\{asEditProposal\(proposal\)\}\s+canApply\s+declinable\s+wording=\{memoryCardWording\(proposal\.file\)\}\s+onApply=\{\(\) => memoryActions\.apply\(proposal\)\}\s+onUndo=\{proposalId => memoryActions\.undo\(proposalId\)\}\s+onDecision=\{[^\n]+\}\s+\/>/);
  assert.match(chat, /\(\) => window\.dispatchEvent\(new Event\(MEMORY_SAVED_EVENT\)\)/);
  const card = read('./LocalEditCard.tsx');
  assert.match(card, /\(proposal\.awaiting \|\| declinable\) && phase === 'pending'/);
  assert.match(card, /wording\?\.applied \?\? 'Applied to your folder\.'/);
});

test('the folder button is in the top bar for signed-in people only, and opens the panel', () => {
  const top = read('./TopBar.tsx');
  assert.match(top, /\{onOpenFolder && \(\s+<button type="button" className="topbar-btn" onClick=\{onOpenFolder\}/);
  assert.match(top, /data-help="topbar\.folder"/);
  const layout = read('./Layout.tsx');
  assert.match(layout, /onOpenFolder=\{authReady && !guest \? \(\) => setFolderOpen\(true\) : undefined\}/);
  assert.match(layout, /\{folderOpen && !guest && \([\s\S]{0,80}<SonicFolderDrawer onClose=\{\(\) => setFolderOpen\(false\)\} \/>/);
});

test('the panel edits memory.md through the same save, and the api names the revision', () => {
  const drawer = read('./SonicFolderDrawer.tsx');
  assert.match(drawer, /api\.saveSonicMemory\(draft, editor\.rev, 'editor'\)/);          // memory.md: no file named
  assert.match(drawer, /window\.addEventListener\(MEMORY_SAVED_EVENT, reload\)/);
  assert.match(drawer, /window\.confirm\('Close without saving your changes to memory\.md\?'\)/);
  const api = read('../api.ts');
  assert.match(api, /\/api\/sonic-folder\/memory`, \{\s+method: 'PUT'/);
  assert.match(api, /JSON\.stringify\(\{ text, base_rev: baseRev, source, file \}\)/);
  assert.match(read('../../../app.py'), /@app\.put\("\/api\/sonic-folder\/memory"\)/);
});

test('a saved tab downloads under a safe .txt name', () => {
  assert.equal(tabDownloadName('a_minor_sweep_on_5_strings.txt'), 'a_minor_sweep_on_5_strings.txt');
  assert.equal(tabDownloadName('Sweep A.TXT'), 'Sweep_A.txt');
  assert.equal(tabDownloadName('../../etc/passwd'), 'etc_passwd.txt');
  assert.equal(tabDownloadName('..\\evil/name?.txt'), 'evil_name_.txt');
  assert.equal(tabDownloadName(''), 'practice_tab.txt');
  assert.equal(tabDownloadName('   '), 'practice_tab.txt');
  assert.equal(tabDownloadName('x'.repeat(200)).length, 64);
});

test('the panel lists saved tabs under tabs/ with Copy, Download and Delete, and deleting takes the file out of whichever list it was in', () => {
  const drawer = read('./SonicFolderDrawer.tsx');
  assert.match(drawer, /\{tabs\.length > 0 && <GroupHeader label="tabs\/" id="tabs"/);          // the header is a toggle button now, not a plain div
  assert.match(drawer, /const file = scratch\.find\(f => f\.id === open\) \?\? tabs\.find\(f => f\.id === open\)/);
  assert.match(drawer, /file\.kind === 'tab' && <button[^>]*onClick=\{\(\) => \{ void copyTab\(file\.text\); \}\}>Copy</);
  assert.match(drawer, /file\.kind === 'tab' && <button[^>]*onClick=\{\(\) => downloadTab\(file\.title, file\.text\)\}>Download</);
  assert.match(drawer, /scratch: now\.scratch\.filter\(f => f\.id !== id\), tabs: now\.tabs\.filter\(f => f\.id !== id\)/);
  assert.match(drawer, /fileName = tabDownloadName\(title\)\) =>/);          // a saved tab's file name still comes from its title, cleaned
  assert.match(drawer, /link\.download = fileName/);
  assert.match(drawer, /downloadTab\(file\.title, file\.text\)/);          // and the tab's button passes no name of its own
  const api = read('../api.ts');
  assert.match(api, /tabs: SonicFolderItem\[\];/);
  assert.match(api, /kind: 'scratch' \| 'tab' \| 'topic';/);
});

test('each folder header is a toggle with aria-expanded, and a collapsed group hides its files', () => {
  const drawer = read('./SonicFolderDrawer.tsx');
  assert.match(drawer, /aria-expanded=\{expanded\}/);
  assert.match(drawer, /!collapsed\.has\('notes'\) && notes\.map/);
  assert.match(drawer, /!collapsed\.has\('tabs'\) && tabs\.map/);
  assert.match(drawer, /!collapsed\.has\('scratch'\) && scratch\.map/);
  assert.match(drawer, /!collapsed\.has\('project'\) && projectOtherFiles\.map/);
  assert.match(drawer, /<GroupHeader label="memory\/" id="project-memory"/);
  assert.match(drawer, /!collapsed\.has\('project-memory'\) && projectMemoryFiles\.map/);
});

test('on a narrow screen the buttons that open a group stay, and only a plain heading is hidden', () => {
  const css = read('./__styles__/SonicFolderDrawer.css');
  const narrow = css.slice(css.indexOf('@media (max-width: 640px)'));
  assert.match(narrow, /\.sonic-folder-group:not\(\.sonic-folder-group-toggle\) \{ display: none; \}/);
  assert.doesNotMatch(narrow, /\.sonic-folder-group(-toggle)? \{[^}]*display: none/);          // a collapsed group could never be opened again
  const heading = css.match(/^\.sonic-folder-group \{[^}]*\}/m)[0];
  assert.doesNotMatch(heading, /cursor/);          // the plain headings do nothing when pressed
  assert.match(css, /^\.sonic-folder-group-toggle \{[^}]*cursor: pointer/m);
});
