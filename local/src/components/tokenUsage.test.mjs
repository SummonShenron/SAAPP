// Run with: node --test src/components/tokenUsage.test.mjs   (from local/)
// The Tokens card (2026-12-02): what the side panel says a conversation and its last reply used, and where it is wired in.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { formatCost, isRecording, pressRecord, readRecordings, readTokenUsage, recordingRows, tokenMark, tokenNote, tokenRows, tokenSummary, withRecording } from './sessionColumnLogic.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

// The shape backend/utils/turn_tokens.py summarize() makes, sent as the `tokens` event and as `token_usage` on a conversation.
const forUser = { last: { in: 12400, cached: 9000, out: 380, calls: 2 }, conversation: { in: 48200, cached: 20000, out: 3100, calls: 9 }, replies: 4 };
const forAdmin = { ...forUser, last: { ...forUser.last, cost_usd: 0.005 }, conversation: { ...forUser.conversation, cost_usd: 0.041 } };

test('figures are read from the server shape, and anything else is no figure', () => {
  assert.equal(readTokenUsage(forUser).conversation.in, 48200);
  assert.equal(readTokenUsage(forUser).conversation.costUsd, null);
  assert.equal(readTokenUsage(forAdmin).last.costUsd, 0.005);
  assert.equal(readTokenUsage({ event: 'tokens', ...forUser }).replies, 4);
  for (const bad of [undefined, null, {}, { last: forUser.last }, { ...forUser, replies: 0 }, { ...forUser, last: { ...forUser.last, in: -1 } }, { ...forUser, conversation: { ...forUser.conversation, out: 'x' } }]) {
    assert.equal(readTokenUsage(bad), null, JSON.stringify(bad));
  }
});

// A line as it reads on screen.
const lines = usage => tokenRows(usage).map(row => ({ label: row.label, value: row.parts.map(part => part.text).join(' · ') }));

test('the card shows tokens to everyone and a cost only when the server sent one', () => {
  assert.deepEqual(lines(readTokenUsage(forUser)), [
    { label: 'This conversation', value: '48k in · 3.1k out' },
    { label: 'Last reply', value: '12k in · 380 out' },
    { label: 'Last reply from cache', value: '9.0k' },
  ]);
  assert.deepEqual(lines(readTokenUsage(forAdmin))[3], { label: 'Estimated cost', value: '4.1¢ · last 0.5¢' });
  assert.equal(tokenRows(readTokenUsage({ ...forUser, last: { ...forUser.last, cached: 0 } })).length, 2);
  assert.deepEqual(tokenSummary(readTokenUsage(forUser)), [{ text: '48k in', tone: 'in' }, { text: '3.1k out', tone: 'out' }]);          // collapsed: in and out, not one total
  assert.deepEqual(tokenSummary(readTokenUsage(forUser), false), [{ text: '48k', tone: 'in' }, { text: '3.1k', tone: 'out' }]);          // the strip has room for the numbers only
});

test('what went in is green and what came out is red, and nothing else is coloured', () => {
  const rows = tokenRows(readTokenUsage(forAdmin));
  assert.deepEqual(rows.slice(0, 2).map(row => row.parts.map(part => part.tone)), [['in', 'out'], ['in', 'out']]);
  assert.ok(rows.slice(2).every(row => row.parts.every(part => part.tone === undefined)));
  assert.match(read('./SessionColumn.tsx'), /className=\{part\.tone \? `sc-tokens-\$\{part\.tone\}` : undefined\}/);
  const css = read('./__styles__/SessionColumn.css');
  assert.match(css, /\.sc-tokens-in \{ color: var\(--accent-success\); \}/);
  assert.match(css, /\.sc-tokens-out \{ color: var\(--accent-danger\); \}/);
});

test('money reads in cents until it is a dollar', () => {
  assert.equal(formatCost(0.00004), '<0.1¢');
  assert.equal(formatCost(0.0041), '0.4¢');
  assert.equal(formatCost(0.99), '99.0¢');
  assert.equal(formatCost(1.234), '$1.23');
});

test('the note says what the number leaves out and how many replies it covers', () => {
  assert.match(tokenNote(readTokenUsage(forUser)), /4 replies.*Background memory work is not included/);
  assert.match(tokenNote(readTokenUsage({ ...forUser, replies: 1 })), /1 reply:/);
});

test('the column and the phone strip show the card to signed-in people, and the page feeds it', () => {
  const column = read('./SessionColumn.tsx');
  assert.match(column, /\{tokens && \(\s+<Card\s+id="tokens"/);
  assert.match(column, /<TokensBody \{\.\.\.tokens\} \/>/);
  const rail = read('./SessionRail.tsx');
  assert.match(rail, /open === 'tokens' && <div className="rail-pop" role="dialog" aria-label="Tokens"><TokensBody \{\.\.\.tokens\} \/><\/div>/);
  assert.match(rail, /!connection && !tokens && !changes\) return null/);
  // Collapsed, both views show in (green) and out (red) with nothing opened, and only once there are figures.
  assert.match(rail, /\{tokens\.usage && tokenSummary\(tokens\.usage, false\)\.map\(part => <span key=\{part\.tone\} className=\{`rail-count sc-tokens-\$\{part\.tone\}`\} aria-hidden="true">\{part\.text\}<\/span>\)\}\s+\{isRecording.+\s+<\/button>/);
  assert.match(rail, /className=\{`rail-btn rail-tokens/);
  assert.match(rail, /tokenSummary\(tokens\.usage\)\.map\(part => part\.text\)\.join/);          // said in words to a screen reader
  assert.match(column, /\{tokens\.usage && tokenSummary\(tokens\.usage\)\.map\(part => <span key=\{part\.tone\} className=\{`sc-tokens-\$\{part\.tone\}`\}>\{part\.text\}<\/span>\)\}/);
  assert.match(read('./__styles__/SessionRail.css'), /\.rail-tokens \{ flex-direction: column;[^}]*height: auto;/);
  const chat = read('../pages/Chat.tsx');
  assert.equal(chat.match(/tokens=\{tokenCard\}/g).length, 2);          // the column and the strip
  assert.match(chat, /const shownTokens = tokenUse && tokenUse\.sessionId === sessionId \? tokenUse\.usage : null;/);
  assert.match(chat, /const tokenCard = isGuestPrincipal\(principal\) \? null : \{ usage: shownTokens, recording: tokenRecording\.recording, busy: tokenRecording\.busy, onRecord: tokenRecording\.press \};/);
  assert.match(chat, /if \(payload\.event === 'tokens'\) noteTokens\(sessionId, payload\);/);
  assert.match(chat, /noteTokens\(sid, conversation\.token_usage\);/);                        // after catching up with a turn the page lost
  assert.match(chat, /noteTokens\(sessionId, conversation\.token_usage\);/);                  // on load
  assert.match(chat, /noteTokens\(newSessionId, conversation\.token_usage\);/);               // on switching
  assert.match(read('../api.ts'), /token_usage\?: unknown;/);
  assert.match(read('../../../app.py'), /'event': 'tokens'/);
});

// The conversation's totals after so many replies, as the server would send them to an admin.
const totals = (inTokens, out, replies, cost) => readTokenUsage({ replies, last: { in: 1, cached: 0, out: 1 }, conversation: { in: inTokens, cached: 0, out, ...(cost === undefined ? {} : { cost_usd: cost }) } });

test('Record and Stop measure only what happened between the two presses, in exact counts', () => {
  const before = totals(48200, 3100, 4, 0.041);
  const running = pressRecord(null, before);
  assert.deepEqual([isRecording(running), running.to], [true, null]);
  const after = totals(72510, 4304, 7, 0.062);
  const live = recordingRows(running, after);
  assert.deepEqual(live[0], { label: 'Recording (3 replies)', parts: [{ text: '24,310 in', tone: 'in' }, { text: '1,204 out', tone: 'out' }] });
  assert.deepEqual(live[1], { label: 'Recorded cost', parts: [{ text: '2.1¢' }] });
  const stopped = pressRecord(running, after);
  assert.equal(isRecording(stopped), false);
  const later = totals(999999, 99999, 20, 1);          // replies after Stop are not in it
  assert.deepEqual(recordingRows(stopped, later).map(row => row.label), ['Recorded (3 replies)', 'Recorded cost']);
  assert.equal(recordingRows(stopped, later)[0].parts[0].text, '24,310 in');
  const again = pressRecord(stopped, later);          // the next press starts afresh from here
  assert.deepEqual([isRecording(again), again.from], [true, tokenMark(later)]);
  assert.equal(recordingRows(again, later)[0].label, 'Recording (0 replies)');
});

test('a recording from a new conversation starts at zero, shows no cost it was not told, and never goes below nothing', () => {
  const running = pressRecord(null, null);
  assert.deepEqual(running.from, { in: 0, out: 0, replies: 0, costUsd: 0 });
  assert.deepEqual(recordingRows(running, totals(1200, 80, 1)), [{ label: 'Recording (1 reply)', parts: [{ text: '1,200 in', tone: 'in' }, { text: '80 out', tone: 'out' }] }]);
  assert.equal(recordingRows(pressRecord(null, totals(500, 50, 2)), null)[0].parts[0].text, '0 in');          // figures not loaded yet
});

test('recordings are kept per conversation, only the newest few, and anything unreadable is none', () => {
  const running = pressRecord(null, null);
  let all = {};
  for (let index = 0; index < 25; index += 1) all = withRecording(all, `s${index}`, running);
  assert.deepEqual([Object.keys(all).length, Object.keys(all)[0], Object.keys(all).at(-1)], [20, 's5', 's24']);
  assert.equal(Object.keys(withRecording(all, 's5', running)).at(-1), 's5');          // used again: it is the newest
  assert.deepEqual(readRecordings(JSON.stringify({ a: running })), { a: running });
  for (const bad of [null, 'nonsense', 'null', '[1]', JSON.stringify({ a: 1 }), JSON.stringify({ a: { from: running.from } }), JSON.stringify({ a: { from: { ...running.from, in: -1 }, to: null } })]) {
    assert.deepEqual(readRecordings(bad), {}, String(bad));
  }
});

test('the button reads fresh totals at the press, shows that it is on, and both layouts mark it', () => {
  const hook = read('../hooks/useTokenRecording.ts');
  assert.match(hook, /const usage = await readNow\(sid\);/);
  assert.match(hook, /withRecording\(current, sid, pressRecord\(current\[sid\] \?\? null, usage\)\)/);
  assert.match(hook, /localStorage\.setItem\(KEY, JSON\.stringify\(next\)\)/);
  assert.match(hook, /recording: all\[sessionId\] \?\? null/);
  const chat = read('../pages/Chat.tsx');
  assert.match(chat, /const conversation = await api\.getConversation\(forSession, \{ limit: 1 \}\);/);
  assert.match(chat, /return readTokenUsage\(conversation\.token_usage\) \?\? known;/);
  const column = read('./SessionColumn.tsx');
  assert.match(column, /onClick=\{onRecord\} disabled=\{busy\} aria-pressed=\{live\}/);
  assert.match(column, /\{live \? 'Stop' : 'Record'\}/);
  assert.match(column, /\{recording && recordingRows\(recording, usage\)\.map\(line\)\}/);
  assert.match(column, /isRecording\(tokens\.recording\) && <span className="sc-rec-mark sc-rec-live" title="Recording" \/>/);
  assert.match(read('./SessionRail.tsx'), /\{isRecording\(tokens\.recording\) && <span className="rail-dot rail-dot-rec"/);
  assert.match(read('./__styles__/SessionColumn.css'), /\.sc-rec-mark \{[^}]*accent-danger/);
});
