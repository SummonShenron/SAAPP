import assert from 'node:assert/strict';
import { test } from 'node:test';
import { watchForFollowUp } from './followUpCheck.ts';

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
