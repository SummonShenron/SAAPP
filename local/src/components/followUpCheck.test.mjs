import assert from 'node:assert/strict';
import { test } from 'node:test';
import { placeFollowUp, unshown, watchForFollowUp } from './followUpCheck.ts';

function setup(overrides = {}) {
  const seen = { asked: 0, arrived: [] };
  const state = { hidden: false, busy: false, message: { content: 'How did it go?' } };
  const watch = watchForFollowUp({
    ask: async () => { seen.asked += 1; return { message: state.message }; },
    hidden: () => state.hidden,
    busy: () => state.busy,
    arrived: m => seen.arrived.push(m),
    ...overrides,
  });
  return { watch, seen, state };
}

test('what comes back is handed to the chat, and nothing is', async () => {
  const { watch, seen, state } = setup();
  await watch.look();
  state.message = null;
  await watch.look();
  assert.equal(seen.asked, 2);
  assert.deepEqual(seen.arrived, [{ content: 'How did it go?' }]);
});

test('nothing is asked while the tab is hidden or a reply is being written', async () => {
  const { watch, seen, state } = setup();
  state.hidden = true;
  await watch.look();
  state.hidden = false;
  state.busy = true;
  await watch.look();
  assert.equal(seen.asked, 0);
});

test('two looks at once ask once, and a failed look can be tried again', async () => {
  let fail = true;
  let asked = 0;
  const { watch } = setup({
    ask: async () => { asked += 1; if (fail) throw new Error('offline'); return { message: null }; },
  });
  await Promise.all([watch.look(), watch.look()]);
  assert.equal(asked, 1);
  fail = false;
  await watch.look();
  assert.equal(asked, 2);
});

test('an answer that arrives after the chat was left is dropped', async () => {
  let answer;
  const { watch, seen } = setup({ ask: () => new Promise(resolve => { answer = resolve; }) });
  const looking = watch.look();
  watch.end();
  answer({ message: { content: 'late' } });
  await looking;
  await watch.look();
  assert.deepEqual(seen.arrived, []);
});

test('a look that stalls is given up on, and the next one goes ahead', async () => {
  let asked = 0;
  const { watch } = setup({
    timeoutMs: 5,
    ask: signal => new Promise((_, reject) => { asked += 1; signal.addEventListener('abort', () => reject(new Error('aborted'))); }),
  });
  await watch.look();
  await watch.look();
  assert.equal(asked, 2);
});

test('a follow-up goes last, or above the turn whose reply is being written', () => {
  const chat = [{ id: 'a' }, { id: 'turn' }, { id: 'steer' }, { id: 'reply' }];
  const ids = list => list.map(m => m.id);
  assert.deepEqual(ids(placeFollowUp(chat, { id: 'new' }, null)), ['a', 'turn', 'steer', 'reply', 'new']);
  assert.deepEqual(ids(placeFollowUp(chat, { id: 'new' }, 'turn')), ['a', 'new', 'turn', 'steer', 'reply']);
  assert.deepEqual(ids(placeFollowUp(chat, { id: 'new' }, 'gone')), ['a', 'turn', 'steer', 'reply', 'new']);
  const shown = [{ id: 'a', sentAt: 't1' }];
  assert.deepEqual(ids(placeFollowUp(shown, { id: 'again', sentAt: 't1' }, null)), ['a']);
  assert.deepEqual(ids(placeFollowUp(shown, { id: 'new', sentAt: 't2' }, null)), ['a', 'new']);
});

test('one the server wrote a while ago goes above what was sent since', () => {
  const ids = list => list.map(m => m.id);
  const chat = [
    { id: 'old', sentAt: '2026-10-09T07:00:00+00:00' },
    { id: 'turn', sentAt: '2026-10-09T08:02:00.000Z' },          // the page's own clock writes Z, the server +00:00
    { id: 'reply' },
  ];
  const question = { id: 'q', sentAt: '2026-10-09T08:00:00.500000+00:00' };
  assert.deepEqual(ids(placeFollowUp(chat, question, null)), ['old', 'q', 'turn', 'reply']);
  assert.deepEqual(ids(placeFollowUp(chat, question, 'reply')), ['old', 'q', 'turn', 'reply']);
  assert.deepEqual(ids(placeFollowUp(chat, { id: 'q', sentAt: '2026-10-09T09:00:00+00:00' }, 'turn')), ['old', 'q', 'turn', 'reply']);
  assert.deepEqual(ids(placeFollowUp(chat, { id: 'q', sentAt: '2026-10-09T09:00:00+00:00' }, null)), ['old', 'turn', 'reply', 'q']);
});

test('a posted reminder sent again is given to the page once, oldest first', () => {
  const seen = new Set();
  const first = { sent_at: '2027-01-01T15:00:00+00:00' };
  const second = { sent_at: '2027-01-01T15:05:00+00:00' };
  assert.deepEqual(unshown(seen, second, [first, second]), [first, second]);
  assert.deepEqual(unshown(seen, null, [first, second]), []);
  assert.deepEqual(unshown(seen, undefined, undefined), []);
});
