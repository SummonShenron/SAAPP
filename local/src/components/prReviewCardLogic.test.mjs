// Run with: node --test src/components/prReviewCardLogic.test.mjs   (from local/; Node 22.18+ runs the TypeScript module directly)
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { caveats, copyText, costText, dismissBody, heading, parseReviewCard, postMessage, reviewName, severityLabel, showing, summaryText, withReviewCard } from './prReviewCardLogic.ts';

const finding = (over = {}) => ({
  id: '0123456789abcdef', file: 'backend/utils/document_purge.py', line: 19, severity: 'should_fix', claim: 'base_name strips copy anywhere', why: 'copyright.pdf becomes right.pdf',
  quote: "name = re.sub(r'copy', '', name)", also: ['b.py:9'], fix: 'Fix this problem found in the review of pull request #227', ...over,
});
const good = (over = {}) => ({
  review_id: 'summonshenron/saapp#227@5aeadf39', repo: 'SummonShenron/SAAPP', number: 227, title: 'Fix the purge', head: '5aeadf39', model: 'Haiku', strong: false, cost: 0.105, partial: false, reviewed: 14,
  skipped: 0, hidden: 0, dropped: 0, notes: [], findings: [finding()], ...over,
});

test('a card from the server is read as it is', () => {
  const card = parseReviewCard(good());
  assert.equal(card.repo, 'SummonShenron/SAAPP');
  assert.equal(card.number, 227);
  assert.equal(card.model, 'Haiku');
  assert.equal(card.findings.length, 1);
  assert.deepEqual(card.findings[0], finding());
});

test('a card with no review id, repository or pull request number cannot be drawn', () => {
  for (const bad of [null, 'x', 5, {}, good({ review_id: '' }), good({ repo: 'norepo' }), good({ number: 0 }), good({ number: 1.5 }), good({ number: '7' })]) assert.equal(parseReviewCard(bad), null);
});

test('a finding that cannot be drawn is left out and the others stay', () => {
  const card = parseReviewCard(good({ findings: [finding({ id: 'nope' }), finding({ file: '' }), finding({ line: 0 }), finding({ claim: ' ' }), finding({ fix: '' }), null, 'x', finding({ id: 'fedcba9876543210' })] }));
  assert.deepEqual(card.findings.map(f => f.id), ['fedcba9876543210']);
});

test('findings come worst first and an unknown severity is a note', () => {
  const card = parseReviewCard(good({ findings: [finding({ id: 'aaaaaaaaaaaaaaaa', severity: 'note' }), finding({ id: 'bbbbbbbbbbbbbbbb', severity: 'blocking' }), finding({ id: 'cccccccccccccccc', severity: 'whatever' }), finding({ id: 'dddddddddddddddd' })] }));
  assert.deepEqual(card.findings.map(f => f.severity), ['blocking', 'should_fix', 'note', 'note']);
});

test('no more than twelve findings are drawn, and no more than three notes and three other places', () => {
  const many = Array.from({ length: 20 }, (_, n) => finding({ id: n.toString(16).padStart(16, '0'), also: ['a', 'b', 'c', 'd', 'e'] }));
  const card = parseReviewCard(good({ findings: many, notes: ['1', '2', '3', '4', '5'] }));
  assert.equal(card.findings.length, 12);
  assert.equal(card.findings[0].also.length, 3);
  assert.equal(card.notes.length, 3);
});

test('counts and the model are read defensively', () => {
  const card = parseReviewCard(good({ model: 'GPT', cost: 'free', reviewed: -4, skipped: 'x', hidden: 2.9, dropped: null, partial: 'yes', strong: 'yes' }));
  assert.equal(card.model, 'Haiku');
  assert.equal(card.cost, null);
  assert.equal(card.reviewed, 0);
  assert.equal(card.skipped, 0);
  assert.equal(card.hidden, 2);
  assert.equal(card.dropped, 0);
  assert.equal(card.partial, false);
  assert.equal(card.strong, false);
  assert.equal(parseReviewCard(good({ model: 'Sonnet', strong: true, partial: true })).model, 'Sonnet');
});

test('a second card for the same review replaces the first, another review is added', () => {
  const first = parseReviewCard(good());
  const again = parseReviewCard(good({ cost: 0.2 }));
  const other = parseReviewCard(good({ review_id: 'x/y#1@abc', repo: 'x/y', number: 1 }));
  assert.deepEqual(withReviewCard(undefined, first).map(c => c.cost), [0.105]);
  assert.deepEqual(withReviewCard([first], again).map(c => c.cost), [0.2]);
  assert.equal(withReviewCard([first], other).length, 2);
});

test('the cost is in dollars and cents, small ones say so, and no price says nothing', () => {
  assert.equal(costText(0.105), '$0.11');
  assert.equal(costText(0.0123), '$0.01');
  assert.equal(costText(0.004), 'under $0.01');
  assert.equal(costText(0), 'under $0.01');
  assert.equal(costText(null), '');
});

test('the summary counts what is showing, the files read, the model and the cost', () => {
  const card = parseReviewCard(good());
  assert.equal(summaryText(card, 1), '1 finding · 14 files read · Haiku · $0.11');
  assert.equal(summaryText(card, 0), '0 findings · 14 files read · Haiku · $0.11');
  assert.equal(summaryText({ ...card, reviewed: 1, strong: true, model: 'Sonnet', cost: null }, 3), '3 findings · 1 file read · Sonnet (stronger review)');
});

test('what the review did not do is said in plain lines', () => {
  assert.deepEqual(caveats(parseReviewCard(good())), []);
  const lines = caveats(parseReviewCard(good({ partial: true, skipped: 2, hidden: 1, dropped: 3 })));
  assert.equal(lines.length, 4);
  assert.match(lines[0], /stopped at its budget/);
  assert.match(lines[1], /2 changed files were not reviewed/);
  assert.match(lines[2], /1 finding you dismissed earlier is not shown/);
  assert.match(lines[3], /3 more were dropped/);
});

test('Copy gives plain text with the file, line, pull request, claim, code and how it fails', () => {
  const card = parseReviewCard(good());
  const text = copyText(card, card.findings[0]);
  assert.equal(text.split('\n')[0], '[Should fix] backend/utils/document_purge.py:19 (SummonShenron/SAAPP #227)');
  for (const part of ['base_name strips copy anywhere', "name = re.sub(r'copy', '', name)", 'How it fails: copyright.pdf becomes right.pdf']) assert.ok(text.includes(part));
  const bare = parseReviewCard(good({ findings: [finding({ quote: '', why: '' })] }));
  assert.equal(copyText(bare, bare.findings[0]).split('\n').length, 2);
});

test('Dismiss and Undo send the repository and the finding id', () => {
  const card = parseReviewCard(good());
  assert.deepEqual(dismissBody(card, card.findings[0], false), { repo: 'SummonShenron/SAAPP', finding_id: '0123456789abcdef', undo: false });
  assert.equal(dismissBody(card, card.findings[0], true).undo, true);
});

test('dismissed findings are not counted as showing', () => {
  const card = parseReviewCard(good({ findings: [finding(), finding({ id: 'fedcba9876543210' })] }));
  assert.equal(showing(card, new Set()).length, 2);
  assert.deepEqual(showing(card, new Set(['0123456789abcdef'])).map(f => f.id), ['fedcba9876543210']);
});

test('every severity has its own label', () => {
  assert.deepEqual(['blocking', 'should_fix', 'note'].map(severityLabel), ['Blocking', 'Should fix', 'Note']);
});

// ---- a review of the person's working changes (no pull request) ------------------------------------------------------------------------------

const working = (over = {}) => good({ review_id: 'summonshenron/saapp#working@feat/x', kind: 'working', number: null, title: 'Working changes on feat/x', head: 'feat/x', ...over });

test('a working-changes card needs no pull request number and has none', () => {
  const card = parseReviewCard(working());
  assert.equal(card.kind, 'working');
  assert.equal(card.number, null);
  assert.equal(card.head, 'feat/x');
  assert.equal(parseReviewCard(working({ number: 12 })).number, null);
});

test('a pull request card still needs its number, and a card of unknown kind is read as a pull request', () => {
  assert.equal(parseReviewCard(good({ kind: 'pr', number: null })), null);
  assert.equal(parseReviewCard(good({ kind: 'something', number: null })), null);
  assert.equal(parseReviewCard(good({ kind: 'something' })).kind, 'pr');
  assert.equal(parseReviewCard(good()).kind, 'pr');
});

test('the heading and the copied text say what was reviewed', () => {
  const pr = parseReviewCard(good());
  const own = parseReviewCard(working());
  assert.equal(heading(pr), 'Review of #227: Fix the purge');
  assert.equal(heading(own), 'Review of your working changes on feat/x');
  assert.equal(heading(parseReviewCard(working({ head: '' }))), 'Review of your working changes');
  assert.equal(reviewName(pr), 'SummonShenron/SAAPP #227');
  assert.equal(reviewName(own), 'SummonShenron/SAAPP, working changes on feat/x');
  assert.ok(copyText(own, own.findings[0]).split('\n')[0].endsWith('(SummonShenron/SAAPP, working changes on feat/x)'));
  assert.ok(copyText(pr, pr.findings[0]).split('\n')[0].endsWith('(SummonShenron/SAAPP #227)'));
});

test('the post button asks for the findings of one pull request review to be posted, and only while a finding is still open', () => {
  const card = parseReviewCard(good({ findings: [finding(), finding({ id: 'fedcba9876543210', line: 30 })] }));
  assert.equal(postMessage(card, new Set()), 'Post the findings of your review of pull request #227 in SummonShenron/SAAPP (commit 5aeadf39) to GitHub as a review.');
  assert.ok(postMessage(card, new Set(['0123456789abcdef'])));
  assert.equal(postMessage(card, new Set(['0123456789abcdef', 'fedcba9876543210'])), null);
});

test('the post message names the commit of the review the card shows, and leaves it out when the card has none', () => {
  assert.match(postMessage(parseReviewCard(good({ head: 'ABCDEF1' })), new Set()), /\(commit ABCDEF1\)/);
  assert.equal(postMessage(parseReviewCard(good({ head: '' })), new Set()), 'Post the findings of your review of pull request #227 in SummonShenron/SAAPP to GitHub as a review.');
  assert.doesNotMatch(postMessage(parseReviewCard(good({ head: 'feat/x' })), new Set()), /commit/);
});

test('a review of working changes or one with no findings cannot be posted', () => {
  assert.equal(postMessage(parseReviewCard(good({ kind: 'working', number: null, head: 'feat/x' })), new Set()), null);
  assert.equal(postMessage(parseReviewCard(good({ findings: [] })), new Set()), null);
});
