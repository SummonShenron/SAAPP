// Pairing another computer from the Connection panel (runnerPairing.ts): one press makes one code, the code outlives the panel, and it goes once it is used or expires.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { clearPairing, getPairingState, nextRunnerName, pairingStatus, startPairing, subscribePairing } from './runnerPairing.ts';

const NOW = Date.parse('2026-11-12T12:00:00Z');
const MINUTE = 60_000;
const runners = [{ id: 'a', name: 'laptop', connected: true }];
const code = (text, minutes = 10) => ({ code: text, expires_at: new Date(NOW + minutes * MINUTE).toISOString() });

/** A server that answers when told to, and counts the codes it was asked for. */
function server() {
  const asked = [];
  let answer;
  const create = (name, folderName) => {
    asked.push([name, folderName]);
    return new Promise((resolve, reject) => { answer = { resolve, reject }; });
  };
  return { asked, create, resolve: value => answer.resolve(value), reject: error => answer.reject(error) };
}

test('pressing again while the code is being made, or while it is still good, makes no other code', async () => {
  clearPairing();
  const api = server();
  const first = startPairing(runners, 'store-api', api.create, NOW);
  assert.equal(getPairingState().asking, true);
  await startPairing(runners, 'store-api', api.create, NOW);                       // a second press before the answer
  assert.equal(api.asked.length, 1);
  api.resolve(code('AAAAA'));
  await first;
  assert.deepEqual(api.asked, [['Runner 2', 'store-api']]);                       // a name, and the folder by name only
  assert.equal(getPairingState().asking, false);
  assert.equal(getPairingState().entry.pairing.code, 'AAAAA');
  assert.deepEqual(getPairingState().entry.knownIds, ['a']);
  await startPairing(runners, 'store-api', api.create, NOW + 9 * MINUTE);          // still good
  assert.equal(api.asked.length, 1);
});

test('once the code has expired, a press makes a new one', async () => {
  clearPairing();
  const api = server();
  const first = startPairing(runners, '', api.create, NOW);
  api.resolve(code('AAAAA'));
  await first;
  const second = startPairing(runners, '', api.create, NOW + 10 * MINUTE);
  assert.equal(api.asked.length, 2);
  assert.equal(getPairingState().entry, null);                                     // the dead code is not left on screen
  api.resolve(code('BBBBB', 20));
  await second;
  assert.equal(getPairingState().entry.pairing.code, 'BBBBB');
});

test('a code is waiting until it expires or a computer that was not there before is answering', () => {
  const entry = { pairing: code('AAAAA'), knownIds: ['a'] };
  assert.equal(pairingStatus(entry, runners, NOW), 'waiting');
  assert.equal(pairingStatus(entry, null, NOW), 'waiting');
  assert.equal(pairingStatus(entry, [...runners, { id: 'b', connected: false }], NOW), 'waiting');     // paired, not answering yet: the setup steps stay
  assert.equal(pairingStatus(entry, [...runners, { id: 'b', connected: true }], NOW), 'connected');
  assert.equal(pairingStatus(entry, runners, NOW + 10 * MINUTE), 'expired');
  assert.equal(pairingStatus(entry, runners, NOW + 10 * MINUTE - 1), 'waiting');
});

test('a refusal is said in the server\'s words, and the next press may try again', async () => {
  clearPairing();
  const api = server();
  const first = startPairing(runners, '', api.create, NOW);
  api.reject(new Error('You can have 5 runners at most. Remove one you no longer use first.'));
  await first;
  assert.deepEqual(getPairingState(), { entry: null, asking: false, error: 'You can have 5 runners at most. Remove one you no longer use first.' });
  const second = startPairing(runners, '', api.create, NOW);
  assert.equal(api.asked.length, 2);
  assert.equal(getPairingState().error, '');
  api.reject('nothing useful');
  await second;
  assert.equal(getPairingState().error, 'Could not make a code.');
});

test('whatever shows the code hears of every change, and Done clears it', async () => {
  clearPairing();
  const seen = [];
  const stop = subscribePairing(() => seen.push(getPairingState()));
  const api = server();
  const first = startPairing(runners, '', api.create, NOW);
  api.resolve(code('AAAAA'));
  await first;
  clearPairing();
  assert.deepEqual(seen.map(state => [state.asking, state.entry?.pairing.code ?? null]), [[true, null], [false, 'AAAAA'], [false, null]]);
  stop();
  clearPairing();
  assert.equal(seen.length, 3);
});

test('the new computer gets a name none of theirs has', () => {
  assert.equal(nextRunnerName([]), 'Runner 1');
  assert.equal(nextRunnerName([{ name: 'laptop' }]), 'Runner 2');
  assert.equal(nextRunnerName([{ name: ' runner 2 ' }]), 'Runner 3');
  assert.equal(nextRunnerName([{ name: 'Runner 3' }, { name: 'Runner 4' }]), 'Runner 5');
});
