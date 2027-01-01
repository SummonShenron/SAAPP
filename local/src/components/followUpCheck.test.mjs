import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFileSync } from 'node:fs';
import { DUE_RETRY_MS, RUNNING_EVERY_MS, dueClock, isShown, placeFollowUp, postedIn, soonClock, watchForFollowUp, writeOut } from './followUpCheck.ts';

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

const held = (start = []) => {
  const chat = { messages: start };
  chat.update = change => { chat.messages = change(chat.messages); };
  return chat;
};
// The words are let out when the test says, as the real pacer does over a moment.
const typist = () => {
  const made = [];
  const pacer = release => {
    const one = { push: text => { one.words = text; }, drain: done => { one.done = done; } };
    one.type = () => { release(one.words); one.done(); };
    made.push(one);
    return one;
  };
  return { made, pacer };
};
const reminder = (id, reminderId, text = 'call mom', sentAt = '2027-01-01T15:00:00+00:00') => ({ id, reminderId, text, sentAt });

test('two reminders posted in one pass share a time and are both shown', () => {
  const chat = held();
  const { made, pacer } = typist();
  writeOut(reminder('a', 'r1', 'one'), null, chat.update, pacer);
  writeOut(reminder('b', 'r2', 'two'), null, chat.update, pacer);
  made.forEach(one => one.type());
  assert.deepEqual(chat.messages.map(m => m.text), ['one', 'two']);
});

test('a reminder arrives empty, writes its words and stops streaming', () => {
  const chat = held();
  const { made, pacer } = typist();
  writeOut(reminder('a', 'r1'), null, chat.update, pacer);
  assert.deepEqual([chat.messages[0].text, chat.messages[0].streaming], ['', true]);
  made[0].type();
  assert.deepEqual([chat.messages[0].text, chat.messages[0].streaming], ['call mom', false]);
});

test('one the chat shows is not written again, and one the chat lost is', () => {
  const chat = held();
  const { made, pacer } = typist();
  writeOut(reminder('a', 'r1'), null, chat.update, pacer);
  made[0].type();
  const before = chat.messages;
  writeOut(reminder('b', 'r1'), null, chat.update, pacer);          // the server sends it again
  made[1].type();
  assert.equal(chat.messages, before);
  assert.equal(isShown(chat.messages, reminder('c', 'r1')), true);

  chat.messages = [{ id: 'history', text: 'read before the reminder was saved' }];          // the history arrives late and replaces the list
  assert.equal(isShown(chat.messages, reminder('c', 'r1')), false);
  writeOut(reminder('c', 'r1'), null, chat.update, pacer);
  made[2].type();
  assert.deepEqual(chat.messages.map(m => m.text), ['read before the reminder was saved', 'call mom']);
});

test('a list replaced while it is writing is left alone', () => {
  const chat = held();
  const { made, pacer } = typist();
  writeOut(reminder('a', 'r1'), null, chat.update, pacer);
  const replaced = [{ id: 'other', text: 'another chat' }];
  chat.messages = replaced;
  made[0].type();
  assert.equal(chat.messages, replaced);
});

const flush = () => new Promise(resolve => setImmediate(resolve));

// The clock with the real look loop, as the hook wires them.
function timed(t) {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const state = { busy: false, told: [], answer: null };
  const clock = dueClock(() => { void watch.look(); });
  const watch = watchForFollowUp({
    ask: async () => {
      state.told.push(clock.take());
      await new Promise(resolve => { state.answer = resolve; });
      return { message: null };
    },
    hidden: () => false,
    busy: () => state.busy,
    arrived: () => {},
  });
  return { state, clock, watch };
}

test('the look at the due time is told it is due, and one before it is not', async t => {
  const { state, clock, watch } = timed(t);
  clock.expect(5);
  void watch.look();
  state.answer(); await flush();
  t.mock.timers.tick(5500);
  assert.deepEqual(state.told, [false, true]);
  state.answer(); await flush();
  t.mock.timers.tick(10_000);
  assert.deepEqual(state.told, [false, true]);
});

test('a look still waiting at the due time does not use it up: the next one is told', async t => {
  const { state, clock, watch } = timed(t);
  clock.expect(5);
  void watch.look();
  t.mock.timers.tick(5500);
  assert.deepEqual(state.told, [false]);
  state.answer(); await flush();
  t.mock.timers.tick(DUE_RETRY_MS);
  assert.deepEqual(state.told, [false, true]);
});

test('while a reply is being written the due look is tried again, and asks once it is done', t => {
  const { state, clock } = timed(t);
  state.busy = true;
  clock.expect(2);
  t.mock.timers.tick(2500);
  t.mock.timers.tick(DUE_RETRY_MS);
  assert.deepEqual(state.told, []);
  state.busy = false;
  t.mock.timers.tick(DUE_RETRY_MS);
  assert.deepEqual(state.told, [true]);
});

test('an ended clock asks nothing, even when an answer comes in late', t => {
  const { state, clock } = timed(t);
  clock.expect(2);
  clock.end();
  clock.expect(2);
  t.mock.timers.tick(60_000);
  assert.deepEqual(state.told, []);
});

test('the chat page writes a reminder out through these', () => {
  const page = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(page, /if \(isShown\(shownMessagesRef\.current, arriving\)\) return;/);
  assert.match(page, /writeOut\(arriving, abortControllerRef\.current \? turnMessageIdRef\.current : null, setMessages, release => new StreamPacer\(release\)\);/);
  assert.match(page, /reminderId: typeof m\.reminder_id === 'string' \? m\.reminder_id : undefined,/);
});

test('while a run is going the next look comes sooner, and stops when it is over or the chat is left', t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let looks = 0;
  const soon = soonClock(() => { looks += 1; });
  soon.expect(false);
  soon.expect(undefined);
  t.mock.timers.tick(60_000);
  assert.equal(looks, 0);
  soon.expect(true);
  t.mock.timers.tick(RUNNING_EVERY_MS - 1);
  assert.equal(looks, 0);
  t.mock.timers.tick(1);
  assert.equal(looks, 1);
  soon.expect(true);
  soon.expect(true);          // one timer however many looks said so
  t.mock.timers.tick(RUNNING_EVERY_MS);
  assert.equal(looks, 2);
  soon.expect(true);
  soon.expect(false);
  t.mock.timers.tick(60_000);
  assert.equal(looks, 2);
  soon.expect(true);
  soon.end();
  soon.expect(true);
  t.mock.timers.tick(60_000);
  assert.equal(looks, 2);
});

test('a look hands over the reminders and the replies for runs, oldest kinds first', () => {
  assert.deepEqual(postedIn({ message: 'due', recent: ['earlier'], results: ['ran'] }), ['earlier', 'ran', 'due']);
  assert.deepEqual(postedIn({ message: null }), []);
});

test('the look for reminders also brings runs and comes round sooner for them', () => {
  const hook = readFileSync(new URL('../hooks/useFollowUpCheck.ts', import.meta.url), 'utf8');
  assert.match(hook, /const soon = soonClock\(\(\) => remind\(\)\);/);
  assert.match(hook, /soon\.expect\(answer\.running\);/);
  assert.match(hook, /const posted = postedIn\(answer\);/);
  assert.match(hook, /soon\.end\(\);/);
});

test('two replies for runs written in the same pass are both shown, and neither twice', () => {
  const at = '2026-01-01T10:00:00Z';
  const first = { id: 'a', sentAt: at, taskJobId: 'job-1' };
  const second = { id: 'b', sentAt: at, taskJobId: 'job-2' };
  const one = placeFollowUp([], first, null);
  const both = placeFollowUp(one, second, null);
  assert.deepEqual(both.map(m => m.taskJobId), ['job-1', 'job-2']);
  assert.equal(isShown(both, { ...second, id: 'c' }), true);
  assert.deepEqual(placeFollowUp(both, { ...first, id: 'd' }, null), both);
});

test('the chat page reads the id of a run\'s reply from the server', () => {
  const page = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(page, /taskJobId: typeof m\.task_job_id === 'string' \? m\.task_job_id : undefined,/);
});
