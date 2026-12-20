// The two places the file reader gets a folder from (folderSource.ts): the browser's own folder and the server's copy of one a runner sent.
// Run with: node --test src/folderSource.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { LOOKS_BINARY, MAX_LIST_FILES, MAX_READ_BYTES, NOT_FOUND, NOT_SHOWN } from './folderFiles.ts';
import { browserSource, serverSource } from './folderSource.ts';

const isSecret = name => name === '.env' || name.startsWith('.env.') || name === 'credentials.json' || name.endsWith('.pem');

function client(files, { missing = [] } = {}) {
  const calls = { files: 0, file: [] };
  return {
    calls,
    async files() { calls.files += 1; return Object.keys(files); },
    async file(path) {
      calls.file.push(path);
      if (missing.includes(path) || !(path in files)) throw Object.assign(new Error('That file could not be read.'), { status: 404 });
      return { text: files[path], size: files[path].length };
    },
  };
}

test('a runner folder lists only what the reader can show, the nearest the top first, hidden and secret files left out', async () => {
  const source = serverSource(client({
    'src/deep/x.py': 'x', 'README.md': '# r', 'docs/guide.md': '# g', '.env': 'KEY=1', 'config/credentials.json': '{}', 'key.pem': 'k', 'logo.png': 'p', 'bin/tool.exe': 'z', '.git/config': 'c', 'node_modules/a/index.js': 'j',
  }), isSecret);
  const listed = await source.list();
  assert.deepEqual(listed, { files: ['README.md', 'docs/guide.md', 'src/deep/x.py'], more: false });
});

test('a runner folder list is capped and says there is more', async () => {
  const many = Object.fromEntries(Array.from({ length: MAX_LIST_FILES + 5 }, (_, i) => [`f${String(i).padStart(5, '0')}.md`, 'x']));
  const listed = await serverSource(client(many), isSecret).list();
  assert.equal(listed.files.length, MAX_LIST_FILES);
  assert.equal(listed.more, true);
});

test('a runner folder file is read as text with its size, and what the server does not hold is "not found" in the person’s words', async () => {
  const fake = client({ 'docs/guide.md': '# Guide\n' });
  const source = serverSource(fake, isSecret);
  assert.deepEqual(await source.readText('docs/guide.md'), { text: '# Guide\n', truncated: false, size: 8 });
  await assert.rejects(() => source.readText('docs/nope.md'), error => error.message === NOT_FOUND);
});

test('a path the reader must not show is refused before the server is asked', async () => {
  const fake = client({ '.env': 'KEY=1', 'a/.git/config': 'x', 'logo.png': 'p' });
  const source = serverSource(fake, isSecret);
  for (const bad of ['.env', 'a/.git/config', '../x.md', '/etc/passwd']) {
    await assert.rejects(() => source.readText(bad), error => error.message === NOT_SHOWN, bad);
  }
  assert.deepEqual(fake.calls.file, []);
});

test('a runner folder file that is long is cut at the reading limit, and one that looks binary is refused', async () => {
  const source = serverSource(client({ 'big.md': 'a'.repeat(MAX_READ_BYTES + 10), 'odd.txt': 'ok\0\0bad' }), isSecret);
  const big = await source.readText('big.md');
  assert.equal(big.truncated, true);
  assert.equal(big.text.length, MAX_READ_BYTES);
  assert.equal(big.size, MAX_READ_BYTES + 10);
  await assert.rejects(() => source.readText('odd.txt'), error => error.message === LOOKS_BINARY);
});

test('a runner folder has no pictures, no change check and is always readable', async () => {
  const source = serverSource(client({}), isSecret);
  assert.equal(source.kind, 'server');
  assert.equal(await source.access(false), true);
  assert.equal(await source.readImage('logo.png'), null);
  assert.equal(source.stamp, undefined);
});

test('another failure of the server is passed on in its own words, not turned into "not found"', async () => {
  const source = serverSource({ files: async () => [], file: async () => { throw Object.assign(new Error('Server is busy.'), { status: 503 }); } }, isSecret);
  await assert.rejects(() => source.readText('a.md'), error => error.message === 'Server is busy.');
});

test('the browser source is the person’s own folder: it asks for access with the click, and can be checked for a change', async () => {
  const seen = [];
  const handle = { name: 'proj', kind: 'directory', async *entries() {} };
  const source = browserSource(handle, {
    isSecret,
    hasAccess: async (given, ask) => { seen.push(['access', given === handle, ask]); return true; },
    stamp: async (given, path) => { seen.push(['stamp', given === handle, path]); return '4:99'; },
  });
  assert.equal(source.kind, 'browser');
  assert.equal(await source.access(true), true);
  assert.equal(await source.stamp('a.md'), '4:99');
  assert.deepEqual(seen, [['access', true, true], ['stamp', true, 'a.md']]);
  assert.deepEqual(await source.list(), { files: [], more: false });
});
