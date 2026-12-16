// Run with: node --test src/components/patchyWatch.test.mjs   (from local/)
// Mini Patchy checks his watch while a turn waits for the person to answer a card (2026-11-30): what counts as waiting (turnWaiting.ts), when he checks and what the check looks like (patchyWatch.ts), and that the cards,
// the chat page and the drawing are all joined up.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mock, test } from 'node:test';
import { patchyRootClass, patchyTitle, resolveMood } from './patchyLook.ts';
import { APPROVED_MS, EASING_SLOWER, WATCH_FIRST_MS, WATCH_REST_MS, playWatchChecks, watchDelay, watchStages, wristPoint } from './patchyWatch.ts';
import { readTurnWaiting, subscribeTurnWaiting, theyAnswered, turnAsked, turnMovedOn } from './turnWaiting.ts';

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const chat = read('../pages/Chat.tsx');
const mini = read('./MiniPatchy.tsx');
const parts = read('./PatchyParts.tsx');
const hook = read('../hooks/useWatchCheck.ts');
const css = read('./__styles__/MiniPatchy.css');

// ---- what the turn is waiting on ----

test('a turn waits on a card until that card is answered, and a yes and anything else are counted apart', () => {
  turnMovedOn();
  const { approved, noted } = readTurnWaiting();
  turnAsked('a');
  assert.equal(readTurnWaiting().cardId, 'a');
  theyAnswered('a', 'approved');
  assert.deepEqual(readTurnWaiting(), { cardId: null, approved: approved + 1, noted });
  turnAsked('b');
  theyAnswered('b', 'noted');
  assert.deepEqual(readTurnWaiting(), { cardId: null, approved: approved + 1, noted: noted + 1 });
  turnAsked('c');
  theyAnswered('c', null);                                                    // expired, or settled somewhere else: nothing to react to
  assert.deepEqual(readTurnWaiting(), { cardId: null, approved: approved + 1, noted: noted + 1 });
});

test('only the card the turn waits on counts: an old one pressed later, or the same one twice, changes nothing', () => {
  turnMovedOn();
  turnAsked('now');
  const before = readTurnWaiting();
  theyAnswered('older', 'approved');
  theyAnswered('', 'approved');
  assert.equal(readTurnWaiting(), before);
  theyAnswered('now', 'approved');
  const after = readTurnWaiting();
  theyAnswered('now', 'approved');
  assert.equal(readTurnWaiting(), after);
});

test('a card the page applies by itself is waited on, and its landing is not reacted to; the next card is ordinary again', () => {
  turnMovedOn();
  const { approved } = readTurnWaiting();
  turnAsked('auto', true);
  assert.equal(readTurnWaiting().cardId, 'auto');
  theyAnswered('auto', 'approved');
  assert.deepEqual([readTurnWaiting().cardId, readTurnWaiting().approved], [null, approved]);
  turnAsked('pressed');
  theyAnswered('pressed', 'approved');
  assert.equal(readTurnWaiting().approved, approved + 1);
  turnAsked('again', true);
  turnMovedOn();
  turnAsked('again');                                                         // asked afresh, and this time not by itself
  theyAnswered('again', 'approved');
  assert.equal(readTurnWaiting().approved, approved + 2);
});

test('a turn that moves on stops waiting; listeners hear changes only, the snapshot stays the same object between them, and an empty id is not a card', () => {
  turnMovedOn();
  let heard = 0;
  const stop = subscribeTurnWaiting(() => { heard += 1; });
  const idle = readTurnWaiting();
  turnMovedOn();
  turnAsked('');
  assert.deepEqual([heard, readTurnWaiting() === idle], [0, true]);
  turnAsked('x');
  turnMovedOn();
  assert.deepEqual([heard, readTurnWaiting().cardId], [2, null]);
  theyAnswered('x', 'approved');                                              // pressed after the turn moved on
  assert.equal(heard, 2);
  stop();
  turnAsked('y');
  assert.equal(heard, 2);
  turnMovedOn();
});

// ---- his mood while it waits ----

const calm = { laughing: false, nudged: false, faulted: false, celebrating: false, watching: false, drowsy: false, look: 'writing', budget: 'ok', waiting: true };

test('while it waits he waits, whatever step the turn is on; he watches the box while the person is in it, and a poke or a failure still come first', () => {
  for (const look of ['thinking', 'searching', 'puzzled', 'writing']) assert.equal(resolveMood({ ...calm, look }), 'waiting', look);
  assert.equal(resolveMood({ ...calm, waiting: false }), 'active');
  assert.equal(resolveMood({ ...calm, watching: true }), 'watching');
  assert.equal(resolveMood({ ...calm, drowsy: true }), 'waiting');
  assert.equal(resolveMood({ ...calm, laughing: true }), 'laugh');
  assert.equal(resolveMood({ ...calm, nudged: true }), 'soft');
  assert.equal(resolveMood({ ...calm, faulted: true }), 'error');
  assert.equal(patchyTitle({ mood: 'waiting', look: 'writing', energy: 'open' }), 'Waiting for you');
  assert.match(patchyRootClass({ mood: 'waiting', look: 'writing', energy: 'open', budget: 'ok', steered: false }), /^mp-root mp-waiting /);
});

test('the mood the page asks for reaches the rules: the hook takes it (false unless told) and passes it on', () => {
  const moods = read('../hooks/usePatchyMood.ts');
  assert.match(moods, /drowsyAfterMs = DROWSY_AFTER_MS, waiting = false,\s+\}: PatchySignals\)/);
  assert.match(moods, /resolveMood\(\{ laughing, nudged, faulted, celebrating, praised, sad: saddened, watching: engaged, drowsy, look, budget, waiting \}\);/);
});

// ---- the check itself ----

test('the first glance leaves time to read the card, the rest between two is longer, and a low person is never checked at', () => {
  assert.equal(watchDelay(0, 'open'), WATCH_FIRST_MS);
  assert.equal(watchDelay(1, 'open'), WATCH_REST_MS);
  assert.equal(watchDelay(0, 'easing'), WATCH_FIRST_MS * EASING_SLOWER);
  assert.equal(watchDelay(3, 'easing'), WATCH_REST_MS * EASING_SLOWER);
  assert.equal(watchDelay(0, 'subdued'), null);
  assert.equal(watchDelay(5, 'subdued'), null);
  assert.ok(WATCH_FIRST_MS >= 6000, 'time to read a card');
  assert.ok(WATCH_REST_MS >= 12000, 'never nagging');
  assert.ok(EASING_SLOWER > 1);
});

test('a check reads the watch and looks up; only a long wait brings it to his ear, every other check', () => {
  const beats = n => watchStages(n).map(stage => stage.beat);
  assert.deepEqual([0, 1, 3, 5].map(beats), Array(4).fill(['look', 'up']));
  assert.deepEqual([2, 4, 6].map(beats), Array(3).fill(['look', 'up', 'listen']));
});

test('played: nothing until the first delay, each beat for its time, a rest, the next check, and nothing at all after the stop', () => {
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const shown = [];
    const stop = playWatchChecks('open', beat => shown.push(beat));
    const pass = ms => mock.timers.tick(ms);
    pass(WATCH_FIRST_MS - 1);
    assert.deepEqual(shown, []);
    pass(1);
    assert.deepEqual(shown, ['look']);
    const [look, up] = watchStages(0);
    pass(look.ms - 1);
    assert.deepEqual(shown, ['look']);
    pass(1);
    assert.deepEqual(shown, ['look', 'up']);
    pass(up.ms);
    assert.deepEqual(shown, ['look', 'up', 'none']);
    pass(WATCH_REST_MS - 1);
    assert.equal(shown.length, 3);
    pass(1);
    assert.deepEqual(shown.slice(3), ['look']);
    pass(look.ms);
    pass(up.ms);
    pass(WATCH_REST_MS);
    pass(look.ms);
    pass(up.ms);
    assert.deepEqual(shown.slice(6), ['look', 'up', 'listen'], 'the third check ends at his ear');
    stop();
    const count = shown.length;
    pass(10 * (WATCH_REST_MS + WATCH_FIRST_MS));
    assert.equal(shown.length, count);
  } finally {
    mock.timers.reset();
  }
});

test('played for a low person: nothing, however long it takes', () => {
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const shown = [];
    playWatchChecks('subdued', beat => shown.push(beat));
    mock.timers.tick(600_000);
    assert.deepEqual(shown, []);
  } finally {
    mock.timers.reset();
  }
});

// ---- the drawing ----

const poseOf = name => parts.match(new RegExp(`\\n  ${name}: \\{ v: \\[([\\d, ]+)\\]`))[1].split(',').map(Number);

test('the watch sits on his arm just short of the hand: beside his chin when he reads it and beside his ear when he listens, clear of his face', () => {
  assert.deepEqual(wristPoint([76, 62, 76, 62, 76, 62]), [76, 62]);
  for (const pose of ['watch', 'listen']) {
    const arm = poseOf(pose);
    const [x, y] = wristPoint(arm);
    assert.ok(Math.hypot(x - arm[4], y - arm[5]) < 18 && Math.hypot(x - arm[4], y - arm[5]) > 6, `${pose}: near the hand and not under it`);
    assert.ok(x - 5 >= 72 && x + 5 <= 100 && y - 5 >= 0 && y + 5 <= 102, `${pose}: right of the head's shell and inside the drawing (${x}, ${y})`);
  }
  assert.ok(wristPoint(poseOf('listen'))[1] < wristPoint(poseOf('watch'))[1], 'higher at the ear');
});

test('the watch shows only while he is checking it, rides the arm, and ticks only at his ear', () => {
  assert.match(parts, /const timing = pose === 'watch' \|\| pose === 'listen';/);
  assert.match(parts, /className=\{`mp-watch \$\{fade\(timing\)\}`\}/);
  assert.match(parts, /watchRef\.current\?\.setAttribute\('transform', `translate\(\$\{wristPoint\(v\)\.join\(' '\)\}\)`\);/);
  assert.match(parts, /<g className=\{fade\(pose === 'listen'\)\}>\s+<g className="mp-ticks /);
  assert.match(css, /\.mp-ticks \{ animation: mp-ticks 0\.5s steps\(1\) infinite; \}/);
});

test('his face: a flat mouth while he reads or listens, one raised brow looking up, and he counts as calm while he waits', () => {
  assert.match(parts, /: checking === 'look' \|\| checking === 'listen' \? flat\(46, 42\.5, 54\)/);
  assert.match(parts, /className=\{`mp-brow-up mp-stroke-accent \$\{fade\(checking === 'up'\)\}`\}/);
  assert.match(parts, /const calm = [^\n]*mood === 'waiting';/);
});

test('Mini Patchy: he checks only in the waiting mood, the arm follows the beat without waving, and the head follows it in the stylesheet', () => {
  assert.match(mini, /const beat = useWatchCheck\(mood === 'waiting', energy\);/);
  assert.match(mini, /: mood === 'waiting' \? \(beat === 'listen' \? 'listen' : beat === 'none' \? 'hang' : 'watch'\)/);
  assert.match(mini, /const wave = mood === 'idle' &&/);
  assert.match(mini, /\$\{beat !== 'none' \? ` mp-check-\$\{beat\}` : ''\}/);
  assert.match(mini, /checking=\{beat\}/);
  for (const beat of ['look', 'up', 'listen']) assert.match(css, new RegExp(`\\.mp-check-${beat} \\.mp-turn \\{ transform: `), beat);
  assert.ok(css.indexOf('.mp-check-look .mp-turn') > css.indexOf('.mp-working .mp-turn'), 'after the bowed head of the work it interrupts');
});

test('the hook plays the script only while he is waiting and motion is welcome, and puts everything away afterwards', () => {
  assert.match(hook, /if \(!waiting \|\| !motionAllowed\(\)\) return undefined;/);
  assert.match(hook, /const stop = playWatchChecks\(energy, setBeat\);\s+return \(\) => \{ stop\(\); setBeat\('none'\); \};\n  \}, \[waiting, energy\]\);/);
  assert.match(hook, /return waiting && energy !== 'subdued' \? beat : 'none';/);
});

test('a yes earns one hop with an arm up, as long in the stylesheet as in the script, gentler while easing and none for a low person', () => {
  assert.match(mini, /if \(motionAllowed\(\) && energy !== 'subdued'\) setHopping\(true\);/);
  assert.match(mini, /window\.setTimeout\(\(\) => setHopping\(false\), APPROVED_MS\);/);
  assert.match(mini, /const approving = hopping && mood === 'active';/);
  assert.match(mini, /: approving \? 'cheer'/);
  assert.match(mini, /\$\{approving \? ' mp-approved' : ''\}/);
  const hop = css.match(/\.mp-approved \.mp-bob \{ animation: mp-approved ([\d.]+)s ease-out 1; \}/);
  assert.equal(Number(hop[1]) * 1000, APPROVED_MS);
  assert.match(css, /\.mp-e-easing\.mp-approved \.mp-bob \{ animation: mp-hop-small /);
  assert.ok(css.indexOf('.mp-approved { --mp-accent') > css.indexOf('.mp-working    { --mp-accent') && css.indexOf('.mp-approved { --mp-accent') > css.indexOf('.mp-working { --mp-accent'), 'green wins over the working yellow');
});

// ---- joined up ----

test('the chat page says when the turn starts waiting: for a change that awaits a decision (to their project or to memory.md), a question, a calendar change and a check that needs its Run', () => {
  assert.match(chat, /if \(proposal\.awaiting\) turnAsked\(proposal\.proposal_id, decision\.auto\);/);
  assert.match(chat, /if \(card\.mode === 'answer' && !card\.fallback\) turnAsked\(card\.choice_id\);/, 'never for the support card');
  assert.match(chat, /const card = parseChangeCard\(payload\);\s+if \(card\) \{\s+turnAsked\(card\.proposal_id\);/);
  assert.match(chat, /if \(\(payload\.job as RunnerJob\)\.status === 'awaiting_approval'\) turnAsked\(\(payload\.job as RunnerJob\)\.id\);/);
  assert.match(chat, /turnAsked\(proposal\.proposal_id, decision\.auto\);\s+\/\/ Mini Patchy watches this card/, 'a change to memory.md too');
  assert.match(chat, /const card = parseAbPick\(payload\);\s+const closedId = closedAbPick\(payload\);\s+if \(card\) turnAsked\(card\.choice_id\);/, 'the A/B card waits on a tap too');
  assert.equal((chat.match(/turnAsked\(/g) ?? []).length, 6);
  // a command list waits on nothing: each step is run by hand, after the turn
  assert.doesNotMatch(chat.slice(chat.indexOf("payload.event === 'command_steps'"), chat.indexOf("payload.event === 'runner_check'")), /turnAsked/);
});

test('and when it stops: words arriving, the whole reply, a typed message the turn took, and the end of the turn however it ends', () => {
  assert.match(chat, /turnMovedOn\(\);[^\n]*\n\s+streamedText = true;\s+pacer\.push\(payload\.text\);/);
  assert.match(chat, /turnMovedOn\(\);\s+const finalText = payload\.text;/);
  assert.match(chat, /if \(status === 'queued'\) \{\s+setPatchySteer\(c => c \+ 1\);[\s\S]{0,300}?turnMovedOn\(\);\s+\}/);
  const end = chat.slice(chat.indexOf('    } finally {\n      // Steers that were queued'), chat.indexOf('const stopGeneration'));
  assert.match(end, /\n      turnMovedOn\(\);\n/);
  // a progress line is also how the server says "still waiting", so it must not end the wait
  assert.doesNotMatch(chat.slice(chat.indexOf("payload.event === 'node_progress'"), chat.indexOf("payload.event === 'trace_facts'")), /turnMovedOn/);
});

test('Mini Patchy is told: waiting only while a turn runs, the hop for a yes, and his nod for any other answer', () => {
  assert.match(chat, /const turnWaiting = useTurnWaiting\(\);/);
  assert.match(chat, /waiting=\{loading && turnWaiting\.cardId !== null\}/);
  assert.match(chat, /approved=\{turnWaiting\.approved\}/);
  assert.match(chat, /steer=\{patchySteer \+ turnWaiting\.noted\}/);
});

test('every card says what was pressed', () => {
  assert.match(chat, /if \(outcome !== 'undone'\) theyAnswered\(proposalId, outcome === 'applied' \? 'approved' : 'noted'\);/);
  assert.match(read('./ChangeCard.tsx'), /await api\.decideChange\(card\.proposal_id, decision\);\s+theyAnswered\(card\.proposal_id, reply\.status === 'applied' \? 'approved' : reply\.status === 'declined' \? 'noted' : null\);\s+if \(!alive\.current\) return;/);
  assert.match(read('./ChoiceCard.tsx'), /const next = afterAnswer\(card, reply\.status\);\s+theyAnswered\(card\.choice_id, next === 'answered' \? 'noted' : null\);[^\n]*\n\s+if \(!alive\.current\) return;/);
  const runner = read('./RunnerCheckCard.tsx');
  assert.match(runner, /theyAnswered\(job\.id, action === 'run' \? 'approved' : 'noted'\);[^\n]*\n\s+if \(alive\.current\) setJob\(updated\);/);
  assert.match(runner, /if \(job\.status !== 'awaiting_approval'\) theyAnswered\(job\.id, null\);\s+\}, \[job\.id, job\.status\]\);/);
});
