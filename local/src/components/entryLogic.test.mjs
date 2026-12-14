// A link into the app goes to the landing page unless we know who is asking (a cleared browser used to walk in as the shared guest).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { needsFrontDoor } from './entryLogic.ts';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');

test('a browser that knows nothing about its visitor is sent to the landing page', () => {
  assert.equal(needsFrontDoor(false, null, false), true);
  assert.equal(needsFrontDoor(false, '', false), true);
});

test('signed in, a chosen identity, or the embedded widget each go straight in', () => {
  assert.equal(needsFrontDoor(true, null, false), false);
  assert.equal(needsFrontDoor(false, 'guest', false), false);
  assert.equal(needsFrontDoor(false, 'someone@example.com', false), false);
  assert.equal(needsFrontDoor(false, null, true), false);
});

test('the door stands outside the app shell, and waits until sign-in is known', () => {
  assert.match(read('../App.tsx'), /<RequireEntry>\s*<Layout[\s\S]*?<\/RequireEntry>/);
  const gate = read('./RequireEntry.tsx');
  assert.match(gate, /if \(!isLoaded\) return null;/);
  assert.match(gate, /needsFrontDoor\(!!isSignedIn, localStorage\.getItem\('principal'\), getEmbeddedMode\(\)\)\) return <Navigate to="\/" replace \/>;/);
});

test('signing out forgets who it was, after the sign-out itself', () => {
  const api = read('../api.ts');
  const logout = api.slice(api.indexOf('logout: async () => {'), api.indexOf('window.location.href = "/";', api.indexOf('logout: async () => {')));
  assert.ok(logout.indexOf('clerk.signOut()') > -1);
  assert.ok(logout.indexOf("removeItem('principal')") > logout.indexOf('clerk.signOut()'));
  assert.ok(logout.includes("removeItem('x-user-id')"));
});
