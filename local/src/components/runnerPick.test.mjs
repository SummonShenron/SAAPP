// The computer picked for checks (runnerPick.ts): what is remembered, what counts, and that everything that talks to a runner follows it.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { RUNNER_PICK_KEY, effectiveRunnerPick, readRunnerPick, runnersInUse, saveRunnerPick, subscribeRunnerPick } from './runnerPick.ts';
import { terminalTarget } from './terminalLogic.ts';

function storage({ readOnly = false } = {}) {
  const kept = new Map();
  const refuse = () => { throw new Error('storage is full'); };
  globalThis.localStorage = {
    getItem: key => kept.get(key) ?? null,
    setItem: readOnly ? refuse : (key, value) => { kept.set(key, String(value)); },
    removeItem: readOnly ? refuse : key => { kept.delete(key); },
  };
  return kept;
}

test('a choice is remembered in the browser, can be cleared, and everything listening hears of both', () => {
  const kept = storage();
  let heard = 0;
  const stop = subscribeRunnerPick(() => { heard += 1; });
  assert.equal(readRunnerPick(), null);
  saveRunnerPick('b');
  assert.equal(readRunnerPick(), 'b');
  assert.equal(kept.get(RUNNER_PICK_KEY), 'b');
  saveRunnerPick(null);
  assert.equal(readRunnerPick(), null);
  assert.equal(kept.has(RUNNER_PICK_KEY), false);
  assert.equal(heard, 2);
  stop();
  saveRunnerPick('c');
  assert.equal(heard, 2);
});

test('a browser that will not store it keeps the choice until the page is reloaded', () => {
  storage({ readOnly: true });
  saveRunnerPick('b');
  assert.equal(readRunnerPick(), 'b');
  saveRunnerPick(null);
  assert.equal(readRunnerPick(), null);
  storage();                                   // storing works again: the browser's answer is used
  saveRunnerPick('d');
  assert.equal(readRunnerPick(), 'd');
  saveRunnerPick(null);
});

test('a choice naming a computer that is gone counts as none; before the list arrives it stands', () => {
  const runners = [{ id: 'a' }, { id: 'b' }];
  assert.equal(effectiveRunnerPick(runners, 'b'), 'b');
  assert.equal(effectiveRunnerPick(runners, 'gone'), null);
  assert.equal(effectiveRunnerPick([], 'b'), null);
  assert.equal(effectiveRunnerPick(null, 'b'), 'b');
  assert.equal(effectiveRunnerPick(runners, null), null);
});

test('the status lines get only the chosen computer, or all of them with no choice', () => {
  const runners = [{ id: 'a' }, { id: 'b' }];
  assert.deepEqual(runnersInUse(runners, 'b'), [{ id: 'b' }]);
  assert.equal(runnersInUse(runners, null), runners);
  assert.equal(runnersInUse(null, 'b'), null);
});

test('the terminal goes to the chosen computer only, and nowhere when that one cannot take commands', () => {
  const on = (id, over = {}) => ({ id, connected: true, projects: [{ id: `${id}-p`, name: 'app' }], ...over });
  assert.equal(terminalTarget([on('a'), on('b')], 'app').runnerId, 'a');
  assert.equal(terminalTarget([on('a'), on('b')], 'app', 'b').runnerId, 'b');
  assert.equal(terminalTarget([on('a'), on('b', { connected: false })], 'app', 'b'), null);
  assert.equal(terminalTarget([on('a'), on('b', { commands: false })], 'app', 'b'), null);
});

test('every chat message carries the choice to the server', () => {
  const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
  assert.match(api, /runnerId: string \| null = null,\s*research = false,\s*sharedPage: string \| null = null,\s*openTab: string \| null = null,\s*filePane = false\s*\): Promise<void>/);
  assert.match(api, /support_choice: supportChoice,[^}]*runner_id: runnerId,[^}]*research,[^}]*shared_page: sharedPage,[^}]*open_tab: openTab,\s*(?:\/\/[^\n]*\s*)?file_pane: filePane,\s*\}\),/);          // in the chat request itself (the Terminal's request has a field of the same name)
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(chat, /const \[runnerPick\] = useRunnerPick\(runnerList\);/);
  assert.match(chat, /supportChoice \?\? null,\s*runnerPick,\s*research,\s*sharedPage\?\.id \?\? null,\s*extension\.tab\?\.url \?\? null,\s*!isEmbedded\s*\);/);
});
