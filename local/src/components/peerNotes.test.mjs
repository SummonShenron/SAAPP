import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { placePeerNotes, watchNotes } from './peerNotes.ts';

const at = minute => `2026-12-26T12:${String(minute).padStart(2, '0')}:00+00:00`;
const note = (id, minute) => ({ id, peer: 'muse', name: 'Muse', text: 'hello', reply: 'hi', at: at(minute) });
const shown = [{ id: 'a', sentAt: at(10) }, { id: 'b', sentAt: at(20) }];
const after = placed => Object.fromEntries([...placed.after].map(([id, notes]) => [id, notes.map(n => n.id)]));

test('a note sits after the last message sent before it', () => {
  const placed = placePeerNotes(shown, [note('n1', 15), note('n2', 16), note('n3', 30)], false);
  assert.deepEqual(after(placed), { a: ['n1', 'n2'], b: ['n3'] });
  assert.deepEqual(placed.top, []);
});

test('a note older than the chat goes on top, and waits when earlier messages are not loaded', () => {
  assert.deepEqual(placePeerNotes(shown, [note('n', 5)], false).top.map(n => n.id), ['n']);
  const hidden = placePeerNotes(shown, [note('n', 5)], true);
  assert.deepEqual([hidden.top, hidden.after.size], [[], 0]);
});

test('a message with no time counts as older than a note, and an empty chat shows it on top', () => {
  assert.deepEqual(after(placePeerNotes([{ id: 'old' }], [note('n', 5)], false)), { old: ['n'] });
  assert.deepEqual(after(placePeerNotes([{ id: 'old' }, { id: 'a', sentAt: at(10) }], [note('n', 15)], false)), { a: ['n'] });
  assert.deepEqual(placePeerNotes([], [note('n', 5)], false).top.map(n => n.id), ['n']);
});

test('a note older than every timed message still follows the untimed one before them', () => {
  const chat = [{ id: 'old' }, { id: 'a', sentAt: at(10) }];
  const placed = placePeerNotes(chat, [note('n', 5)], false);
  assert.deepEqual([after(placed), placed.top], [{ old: ['n'] }, []]);
  // An untimed message after a timed one does not count as older than the notes before it.
  const trailing = placePeerNotes([{ id: 'a', sentAt: at(10) }, { id: 'b' }], [note('early', 5), note('late', 15)], false);
  assert.deepEqual([trailing.top.map(n => n.id), after(trailing)], [['early'], { b: ['late'] }]);
});

/** A watch whose asks are answered by hand, and the clock it was given. */
function watched() {
  const asks = [], taken = [], clock = { run: null, started: 0, stopped: 0 };
  const watch = watchNotes(() => new Promise((resolve, reject) => asks.push({ resolve, reject })), notes => taken.push(notes), {
    start: run => { clock.run = run; return ++clock.started; },
    stop: () => { clock.run = null; clock.stopped += 1; },
  });
  return { asks, taken, clock, watch };
}
const settle = () => new Promise(resolve => setImmediate(resolve));

test('a slow older ask cannot take a newer answer away', async () => {
  const { asks, taken, watch } = watched();
  watch.ask(); watch.ask();
  asks[1].resolve({ notes: ['new'], watch: true });
  asks[0].resolve({ notes: ['old'], watch: true });
  await settle();
  assert.deepEqual(taken, [['new']]);
});

test('a failed first ask is tried again, and the clock stops for someone with no agent', async () => {
  const { asks, taken, clock, watch } = watched();
  watch.ask();
  asks[0].reject(new Error('down'));
  await settle();
  assert.equal(clock.started, 1);
  clock.run();
  asks[1].reject(new Error('still down'));
  await settle();
  assert.equal(clock.started, 1);          // one clock, however many failures
  clock.run();
  asks[2].resolve({ notes: [], watch: false });
  await settle();
  assert.deepEqual([clock.run, clock.stopped, taken], [null, 1, [[]]]);
});

test('once ended it uses no answer and leaves no clock running', async () => {
  const { asks, taken, clock, watch } = watched();
  watch.ask();
  asks[0].resolve({ notes: ['a'], watch: true });
  await settle();
  watch.ask();
  watch.end();
  asks[1].resolve({ notes: ['b'], watch: true });
  await settle();
  assert.deepEqual([taken, clock.run, clock.started], [[['a']], null, 1]);
  const late = watched();
  late.watch.ask();
  late.watch.end();
  late.asks[0].reject(new Error('down'));
  await settle();
  assert.equal(late.clock.started, 0);
});

test('the chat asks through that watch', () => {
  const hook = readFileSync(new URL('../hooks/usePeerNotes.ts', import.meta.url), 'utf8');
  assert.match(hook, /const watch = watchNotes\(\(\) => getPeerNotes\(sessionId\)/);
  assert.match(hook, /watch\.end\(\);/);
});

test('the card draws the words as plain text, and they never join the message list', () => {
  const card = readFileSync(new URL('./PeerNoteCard.tsx', import.meta.url), 'utf8');
  assert.ok(!/Markdown|dangerouslySetInnerHTML|<a\b|<img\b|<button\b/.test(card));
  assert.ok(card.includes('{note.text}') && card.includes('{note.reply}'));
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.ok(chat.includes("placePeerNotes(messages.filter(m => m.sender !== 'system'), peerNotes, earlierCount > 0)"));
  assert.ok(!/setMessages\([^;]*peerNotes/.test(chat));
});
