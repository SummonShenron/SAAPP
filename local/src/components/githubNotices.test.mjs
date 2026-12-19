// Run with: npm test (from local/). The strip for failed check runs and new reviews (components/GithubNotices.tsx): its plain logic, and where the page puts it.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { INVESTIGATE_FAILED, NOTICES_SHOWN, addToDraft, investigationOf, noticesOf, pullNumberOf, reviewRequestOf, visibleNotices, watchesOf } from './githubNoticesLogic.ts';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...parts) => fs.readFileSync(path.join(here, ...parts), 'utf8');

// the shape backend/utils/github_watch.py listing() sends
const sent = (id, over = {}) => ({ id, kind: 'run_failed', repo: 'jack/my-app', title: 'CI failed on main', detail: 'Backend tests: Run tests', url: 'https://github.com/jack/my-app/actions/runs/9', ask: 'Look', updated_at: '2026-12-14T00:00:00+00:00', can_investigate: false, ...over });

test('a reply from the server becomes rows, and anything else becomes none', () => {
  assert.deepEqual(noticesOf({ notices: [sent('a')] }), [sent('a')]);
  for (const junk of [null, undefined, {}, { notices: 'x' }, { notices: [null, {}, { id: 'b' }, { title: 't' }] }]) assert.deepEqual(noticesOf(junk), []);
});

test('a link that does not go to GitHub is dropped', () => {
  for (const url of ['javascript:alert(1)', 'https://github.com.evil.example/x', 'http://github.com/x']) assert.equal(noticesOf({ notices: [sent('a', { url })] })[0].url, '');
});

test('only a few rows show until asked for the rest', () => {
  const all = Array.from({ length: NOTICES_SHOWN + 2 }, (_, i) => sent(String(i)));
  assert.deepEqual([visibleNotices(all, false).rows.length, visibleNotices(all, false).more], [NOTICES_SHOWN, 2]);
  assert.deepEqual([visibleNotices(all, true).rows.length, visibleNotices(all, true).more], [all.length, 0]);
});

test('a request goes after what is already typed, never over it', () => {
  assert.equal(addToDraft('', 'Look'), 'Look');
  assert.equal(addToDraft('   ', 'Look'), 'Look');
  assert.equal(addToDraft('half a thought', 'Look'), 'half a thought\n\nLook');
});

test('asking only fills the message box, on a strip that signed-in people get', () => {
  const layout = read('Layout.tsx');
  assert.ok(layout.includes('<GithubNotices enabled={authReady && !guest} onAsk={(draft) => navigate("/chat", { state: { draft } })} onInvestigate={(autoSend) => navigate("/chat", { state: { autoSend } })} />'));
  assert.ok(read('..', 'pages', 'Chat.tsx').includes('setInput(typed => addToDraft(typed, draft));'));
  const strip = read('GithubNotices.tsx');
  assert.ok(strip.includes('onClick={() => onAsk(notice.ask)}') && !strip.includes('handleSend'));
  assert.ok(strip.includes('if (!document.hidden) load();'));
});

test('only a notice the server says can be investigated shows the button', () => {
  assert.equal(noticesOf({ notices: [sent('a', { can_investigate: true })] })[0].can_investigate, true);
  for (const value of [false, 'true', 1, null, undefined]) assert.equal(noticesOf({ notices: [sent('a', { can_investigate: value })] })[0].can_investigate, false);
  const strip = read('GithubNotices.tsx');
  assert.ok(strip.includes('{notice.can_investigate && <button'));
  assert.ok(strip.includes('onInvestigate(outcome.ask)'), 'the request goes to the chat only when the server allowed it');
  assert.ok(read('..', 'pages', 'Chat.tsx').includes("(routeLocation.state as { autoSend?: unknown } | null)?.autoSend"), 'the chat already sends an autoSend once');
});

test('the investigation is sent only when the server said ok with a request, and otherwise says why', () => {
  assert.deepEqual(investigationOf({ ok: true, ask: 'Look at #12' }), { ask: 'Look at #12' });
  assert.deepEqual(investigationOf({ ok: false, reason: 'Daily limit' }), { reason: 'Daily limit' });
  for (const junk of [null, undefined, {}, { ok: true }, { ok: true, ask: '   ' }, { ok: 'true', ask: 'x' }, { ok: false }]) assert.deepEqual(investigationOf(junk), { reason: INVESTIGATE_FAILED });
});

test('the watched pull requests come as rows with an id, a repository and a whole number', () => {
  const good = { id: 'w1', repo: 'jack/my-app', number: 12 };
  assert.deepEqual(watchesOf({ watches: [good, { ...good, id: '' }, { ...good, repo: '' }, { ...good, number: 0 }, { ...good, number: 1.5 }, { ...good, number: '12' }, null] }), [good]);
  for (const junk of [null, undefined, {}, { watches: 'x' }]) assert.deepEqual(watchesOf(junk), []);
});

test('each watch has a Stop that removes it at once and asks the server, and comes back if that fails', () => {
  const strip = read('GithubNotices.tsx');
  assert.ok(strip.includes('api.stopGithubWatch(id).catch(load)'));
  assert.ok(strip.includes("I stop when it is merged or closed."));
  assert.ok(strip.includes('if (!enabled || (notices.length === 0 && watches.length === 0)) return null;'));
});

test('the review request names the repository and says "full review with Sonic", and a repository or number that is not whole gives none', () => {
  assert.equal(reviewRequestOf('jack/my-app', 12), 'In the repo `jack/my-app`, review pull request #12 with Sonic: a full review, file by file.');
  for (const [repo, number] of [['', 12], ['my-app', 12], ['jack/my app', 12], ['jack/my-app/x', 12], ['jack/my-app', 0], ['jack/my-app', 1.5], ['jack/my-app', '12'], ['jack/my-app', null]]) assert.equal(reviewRequestOf(repo, number), '');
});

test('the pull request a notice is about comes from its GitHub link and a failed run has none', () => {
  assert.equal(pullNumberOf('https://github.com/jack/my-app/pull/12'), 12);
  assert.equal(pullNumberOf('https://github.com/jack/my-app/pull/12/files#diff'), 12);
  for (const url of ['https://github.com/jack/my-app/actions/runs/9', '', 'https://github.com.evil.example/jack/my-app/pull/12', 'https://github.com/jack/my-app/pull/0', 'https://github.com/jack/my-app/pull/abc', 'https://github.com/jack/my-app/pulls', 'see https://github.com/jack/my-app/pull/12']) assert.equal(pullNumberOf(url), null);
});

test('Review with Sonic sends the request to the chat from a notice about a pull request and from each watched one, and never from anything else', () => {
  const strip = read('GithubNotices.tsx');
  assert.ok(strip.includes('onInvestigate(reviewRequestOf(notice.repo, pullNumberOf(notice.url)))'));
  assert.ok(strip.includes('onInvestigate(reviewRequestOf(watched.repo, watched.number))'));
  assert.ok(strip.includes('{reviewRequestOf(notice.repo, pullNumberOf(notice.url)) && <button') && strip.includes('{reviewRequestOf(watched.repo, watched.number) && <button'), 'no button without a real pull request');
  assert.equal((strip.match(/Review with Sonic/g) || []).length >= 2, true);
});

test('the words the button sends are the words the server routes to the file-by-file review (the same sentence is checked in backend/tests/test_pr_review_service.py)', () => {
  const backend = fs.readFileSync(path.join(here, '..', '..', '..', 'backend', 'tests', 'test_pr_review_service.py'), 'utf8');
  assert.ok(backend.includes(reviewRequestOf('jack/my-app', 12)), 'the backend test uses the exact sentence the page sends');
});
