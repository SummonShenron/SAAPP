// Run with: node --test src/pages/sonicHealthWeb.test.mjs   (from local/)
// The Sonic Health rows for web research and the step combo (2026-12-09): the arithmetic behind each cell, that every failure reason the server counts is named, and that the page renders them.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { WEB_FAIL_REASONS, webRows } from './sonicHealthWeb.ts';

const cell = (rows, id, which = 'current') => rows.find(row => row.id === id)[which];

test('with no counters every row is a dash, never NaN or a divide by zero', () => {
  const rows = webRows({}, {});
  assert.equal(rows.length, 14);
  for (const row of rows) {
    assert.equal(row.current, '-', row.id);
    assert.equal(row.previous, '-', row.id);
  }
});

test('the web-first row says how many turns were told to search and how many still used no web tool', () => {
  assert.equal(cell(webRows({ web_first_nudged: 8, web_first_still_no_tool: 2 }, {}), 'web-first'), '8 turns; 25% still used no web tool');
  assert.equal(cell(webRows({ web_first_still_no_tool: 2 }, {}), 'web-first'), '-');          // no nudged turn: no share to give
});

test('the research rows give plan and empty-turn shares, the confirmed share of rows, and pages per turn', () => {
  const totals = { research_turns: 4, research_planned: 3, research_no_rows: 1, research_rows_checked: 9, research_rows_unconfirmed: 3, research_pages_opened: 10 };
  const rows = webRows(totals, { research_turns: 1, research_planned: 1, research_rows_checked: 1, research_pages_opened: 2 });
  assert.equal(cell(rows, 'research-turns'), '4 turns; wrote a plan in 75%; ended with no row in 25%');
  assert.equal(cell(rows, 'research-rows'), '75% of 12 rows');
  assert.equal(cell(rows, 'research-pages'), '2.5');
  assert.equal(cell(rows, 'research-rows', 'previous'), '100% of 1 rows');
});

test('the failure row lists only the reasons that happened, biggest first, and names every reason the server counts', () => {
  assert.equal(cell(webRows({ web_fail_refused: 3, web_fail_timeout: 5, web_fail_other: 0 }, {}), 'web-fails'), '8: timed out 5 / site refused 3');
  const server = readFileSync(new URL('../../../backend/utils/self_counters.py', import.meta.url), 'utf8');
  const reasons = /WEB_FAIL_KEYS = \(([^)]*)\)/.exec(server)?.[1].match(/"web_fail_([a-z_]+)"/g)?.map(word => word.replaceAll('"', '').replace('web_fail_', '')) ?? [];
  assert.ok(reasons.length >= 10, 'found the server list');
  assert.deepEqual(WEB_FAIL_REASONS.map(([key]) => key).sort(), [...reasons].sort());
});

test('tab lookups, whole-page searches and second readings show their outcomes as shares', () => {
  const rows = webRows({ tabs_looked: 10, tabs_answered: 6, tabs_links_only: 3, tabs_none_found: 1, tabs_site_refused: 2, reader_find: 4, reader_find_none: 1, review_runs: 5, review_blocked: 1 }, {});
  assert.equal(cell(rows, 'tabs'), '10 lookups: answered 60%, links only 30%, none found 10%; site refused 2');
  assert.equal(cell(rows, 'page-searches'), '4 searches; 25% found nothing');
  assert.equal(cell(rows, 'reviews'), '5 readings; 20% found something blocking');
});

test('the combo rows are per combo turn, and the mid-chain share is of the turns that ran out', () => {
  const rows = webRows({ combo_turns: 10, combo_hits: 25, combo_steps_granted: 60, combo_ceiling_hit: 2, combo_long: 5, combo_limit_turns: 4, combo_limit_alive: 1, combo_failed_checks: 5, combo_drops: 3 }, {});
  assert.equal(cell(rows, 'combo-turns'), '10 turns; 2.5 landed actions and 6.0 steps handed back each');
  assert.equal(cell(rows, 'combo-limits'), 'at the ceiling in 20%; a chain of 3 or more in 50%');
  assert.equal(cell(rows, 'combo-ran-out'), '40% ran out of steps; 25% of those were mid-chain');
  assert.equal(cell(rows, 'combo-failures'), '0.50 failed checks and 0.30 dropped chains per turn');
});

test('the page imports and renders the rows', () => {
  const page = readFileSync(new URL('./SonicHealth.tsx', import.meta.url), 'utf8');
  assert.match(page, /import \{ webRows \} from '\.\/sonicHealthWeb';/);
  assert.match(page, /\{webRows\(totals, previousTotals\)\.map\(row => \(\s+<tr key=\{`web-\$\{row\.id\}`\}>/);
});

test('the letter rows give how many were asked for and offered, and how the guesses fared by the answers', () => {
  const rows = webRows({ letter_shown: 4, letter_applied: 3, letter_capture_asked: 10, letter_capture_proposed: 4, letter_capture_refused: 2, letter_approved: 1,
    letter_delivered: 5, letter_expired: 1, letter_held: 2, letter_missed: 1, letter_unsure: 1 }, {});
  assert.equal(cell(rows, 'letter-offers'), 'asked for 4 (sealed 75%); Sonic offered 4 of 10 looks (25% approved, 2 refused by the checks)');
  assert.equal(cell(rows, 'letter-outcomes'), "5 opened (1 expired unopened); of 4 guesses answered, held up 50%, didn't 25%, not sure 25%");
  assert.equal(cell(webRows({}, {}), 'letter-outcomes'), '-');
});
