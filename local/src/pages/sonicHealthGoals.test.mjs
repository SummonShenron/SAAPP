import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

test('each goal card names the window its numbers cover instead of always "this week"', () => {
  const page = readFileSync(new URL('./SonicHealthGoals.tsx', import.meta.url), 'utf8');
  assert.match(page, /const span = goal\.window_label \?\? 'This week';/);
  assert.match(page, /label=\{span\} warn=/);
  assert.match(page, /label=\{goal\.previous_window_label \?\? 'the week before'\}/);
  assert.match(page, /<th>\{index === 0 \? span : ''\}<\/th>/);
  assert.doesNotMatch(page, /label="This week"|label="the week before"/);
});
