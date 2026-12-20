// The file reader in the side panel: which files it lists and may open, how a file is read (cut, refused, sniffed), how the tree is ordered, and what a markdown document is and is not
// allowed to do. What a browser draws cannot be checked here (no DOM); the component files are checked as source for the rules that matter.
// Run with: node --test src/components/fileReader.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  LOOKS_BINARY, MAX_IMAGE_BYTES, MAX_LIST_FILES, MAX_READ_BYTES, NOT_FOUND, NOT_SHOWN, buildTree, fileKind, isReadablePath, languageOf, listReadableFiles, readFolderImage, readFolderText,
  sizeText, slugOf, splitFrontMatter,
} from '../folderFiles.ts';
import { resolveAsset, resolveInFolder } from '../localPages.ts';

// A stand-in for localWorkspace's isSecretName (that module needs the browser's IndexedDB wrapper to load); the reader is checked below to pass the real one.
const isSecretName = name => name === '.env' || name.startsWith('.env.') || name === 'credentials.json' || name === 'credentials.png' || name === 'id_rsa' || name.endsWith('.pem');

const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

// A folder whose files are real File objects (so slice, size and text behave as in a browser). A value that is an object is a sub-folder; a Uint8Array is a binary file.
function folder(tree, name = 'project') {
  const file = (key, value) => ({ kind: 'file', name: key, getFile: async () => new File([value], key) });
  const isDir = value => value !== null && typeof value === 'object' && !(value instanceof Uint8Array);
  return {
    kind: 'directory', name,
    async *values() { for (const [key, value] of Object.entries(tree)) yield isDir(value) ? folder(value, key) : file(key, value); },
    async getDirectoryHandle(key) { if (!isDir(tree[key])) throw new Error('no'); return folder(tree[key], key); },
    async getFileHandle(key) { if (tree[key] === undefined || isDir(tree[key])) throw new Error('no'); return file(key, tree[key]); },
  };
}

test('a path is sorted into what the reader does with it by its extension or well-known name', () => {
  const kinds = {
    'README.md': 'markdown', 'docs/guide.MARKDOWN': 'markdown', 'notes.mdx': 'markdown',
    'index.html': 'page', 'drawing.svg': 'page',
    'logo.png': 'image', 'photo.JPG': 'image',
    'app.py': 'code', 'src/App.tsx': 'code', 'Dockerfile': 'code', 'Makefile': 'code', 'config.yaml': 'code', 'data.json': 'code',
    'notes.txt': 'text', 'LICENSE': 'text', 'run.log': 'text', 'data.csv': 'text',
    'archive.zip': 'other', 'movie.mp4': 'other', 'program.exe': 'other', 'noextension': 'other', 'book.pdf': 'other',
  };
  for (const [path, kind] of Object.entries(kinds)) assert.equal(fileKind(path), kind, path);
});

test('the highlighter is told the right language, and "text" when there is none', () => {
  assert.equal(languageOf('a/b/app.py'), 'python');
  assert.equal(languageOf('x.tsx'), 'tsx');
  assert.equal(languageOf('Dockerfile'), 'docker');
  assert.equal(languageOf('notes.txt'), 'text');
  assert.equal(languageOf('README'), 'text');
});

test('a path may be opened only when nothing in it is hidden, above the folder, or a secret', () => {
  for (const ok of ['a.md', 'docs/guide/a.md', 'env.example']) assert.equal(isReadablePath(ok, isSecretName), true, ok);
  for (const bad of ['', '.env', 'src/.env', 'a/.git/config', '../a.md', 'a/../b.md', 'a//b.md', './a.md', 'a\\b.md', 'a\0b.md', 'credentials.json', 'keys/id_rsa', 'cert.pem', 'Credentials.JSON', '~$lock.docx']) {
    assert.equal(isReadablePath(bad, isSecretName), false, JSON.stringify(bad));
  }
});

test('the list has text, documents and pictures, nearest the top first, and leaves out hidden folders, libraries, build output and secrets', async () => {
  const root = folder({
    'z.md': 'z', 'a.py': 'a', 'pic.png': 'p', 'page.html': 'h', 'data.bin': 'b', 'archive.zip': 'zz', '.env': 'SECRET=1', 'credentials.json': '{}', 'server.pem': 'k', '~$doc.md': 'lock', '.hidden.md': 'h',
    docs: { 'guide.md': 'g', deeper: { 'deep.md': 'd' } },
    node_modules: { 'n.md': 'n' }, '.git': { 'g.txt': 'g' }, venv: { 'v.py': 'v' }, dist: { 'out.js': 'o' }, build: { 'b.js': 'b' },
  });
  assert.deepEqual(await listReadableFiles(root, isSecretName), { files: ['a.py', 'page.html', 'pic.png', 'z.md', 'docs/guide.md', 'docs/deeper/deep.md'], more: false });
});

test('a long list is cut at its limit and says so', async () => {
  const many = Object.fromEntries(Array.from({ length: MAX_LIST_FILES + 5 }, (_, i) => [`f${String(i).padStart(5, '0')}.md`, 'x']));
  const found = await listReadableFiles(folder(many), isSecretName);
  assert.equal(found.files.length, MAX_LIST_FILES);
  assert.equal(found.more, true);
});

test('the tree puts folders before files and sorts names the way a person does', () => {
  const tree = buildTree(['b.md', 'docs/10-last.md', 'docs/2-second.md', 'docs/Alpha.md', 'a.md', 'docs/sub/x.md', 'Zed/z.md']);
  assert.deepEqual(tree.map(node => `${node.children ? 'dir' : 'file'}:${node.name}`), ['dir:docs', 'dir:Zed', 'file:a.md', 'file:b.md']);
  const docs = tree[0];
  assert.deepEqual(docs.children.map(node => node.name), ['sub', '2-second.md', '10-last.md', 'Alpha.md']);
  assert.equal(docs.children[0].children[0].path, 'docs/sub/x.md', 'a file keeps its whole path');
  assert.equal(docs.path, 'docs');
  assert.deepEqual(buildTree([]), []);
});

test('a text file is read whole, and a long one is cut at the limit and says how long it really is', async () => {
  const short = await readFolderText(folder({ 'a.md': '# Hello\nthere' }), 'a.md', isSecretName);
  assert.deepEqual(short, { text: '# Hello\nthere', truncated: false, size: 13 });
  const long = 'x'.repeat(MAX_READ_BYTES + 500);
  const cut = await readFolderText(folder({ docs: { 'big.txt': long } }), 'docs/big.txt', isSecretName);
  assert.equal(cut.truncated, true);
  assert.equal(cut.text.length, MAX_READ_BYTES);
  assert.equal(cut.size, MAX_READ_BYTES + 500);
});

test('a file that is hidden, secret, outside the folder, missing or binary is refused in words for the person, and never read', async () => {
  const root = folder({ '.env': 'SECRET=1', 'credentials.json': '{}', 'real.bin': new Uint8Array([72, 105, 0, 1, 2]), 'ok.md': 'fine', nested: { '.hidden': { 'a.md': 'x' } } });
  for (const path of ['.env', 'credentials.json', '../outside.md', 'nested/.hidden/a.md']) {
    await assert.rejects(readFolderText(root, path, isSecretName), { message: NOT_SHOWN }, path);
  }
  await assert.rejects(readFolderText(root, 'missing.md', isSecretName), { message: NOT_FOUND });
  await assert.rejects(readFolderText(root, 'real.bin', isSecretName), { message: LOOKS_BINARY });
  assert.equal((await readFolderText(root, 'ok.md', isSecretName)).text, 'fine');
});

test('a picture is read only from an allowed place, only if it is a picture and not too large', async () => {
  const root = folder({ 'logo.png': new Uint8Array([137, 80, 78, 71]), 'notes.md': 'text', '.secret.png': new Uint8Array([1]), 'huge.png': new Uint8Array(MAX_IMAGE_BYTES + 1), docs: { 'a.svg': '<svg/>' } });
  const made = [];
  try {
    for (const path of ['logo.png', 'docs/a.svg']) {
      const url = await readFolderImage(root, path, isSecretName);
      assert.match(url ?? '', /^blob:/, path);
      made.push(url);
    }
    for (const path of ['notes.md', '.secret.png', 'huge.png', 'missing.png', '../x.png', 'credentials.png']) assert.equal(await readFolderImage(root, path, isSecretName), null, path);
  } finally {
    made.forEach(url => URL.revokeObjectURL(url));
  }
});

test('front matter is split off the top of a document, and only from the very top', () => {
  assert.deepEqual(splitFrontMatter('---\ntitle: A\ntags: [x]\n---\n# Body\n'), { front: 'title: A\ntags: [x]', body: '# Body\n' });
  assert.deepEqual(splitFrontMatter('---\r\ntitle: A\r\n---\r\nBody'), { front: 'title: A', body: 'Body' });
  assert.deepEqual(splitFrontMatter('# Title\n\n---\nnot: front\n---\n'), { front: null, body: '# Title\n\n---\nnot: front\n---\n' });
  assert.deepEqual(splitFrontMatter('---\nnever closed\n# Body'), { front: null, body: '---\nnever closed\n# Body' });
  assert.deepEqual(splitFrontMatter(''), { front: null, body: '' });
});

test('a heading gets the anchor GitHub would give it, so links written for GitHub work', () => {
  assert.equal(slugOf('Getting Started'), 'getting-started');
  assert.equal(slugOf("What's new in v2.1?"), 'whats-new-in-v21');
  assert.equal(slugOf('  Spaced   out  '), 'spaced-out');
  assert.equal(slugOf('snake_case and kebab-case'), 'snake_case-and-kebab-case');
  assert.equal(slugOf('Café menu'), 'café-menu');
});

test('a link or picture in a document reaches only files inside the folder that may be opened', () => {
  assert.equal(resolveInFolder('docs', 'guide.md', isSecretName), 'docs/guide.md');
  assert.equal(resolveInFolder('docs', './sub/a.md#install', isSecretName), 'docs/sub/a.md');
  assert.equal(resolveInFolder('docs/sub', '../top.md', isSecretName), 'docs/top.md');
  assert.equal(resolveInFolder('docs', '/README.md', isSecretName), 'README.md', 'a leading slash means the top of the folder');
  assert.equal(resolveInFolder('docs', 'my%20file.md', isSecretName), 'docs/my file.md');
  for (const ref of ['https://example.com/a.md', 'http://x/y', '//cdn.example.com/a.md', 'mailto:a@b.c', 'javascript:alert(1)', 'data:text/html,x', '#section', '', '   ', '../../outside.md', '.env', 'docs/.git/config', '%2eenv', 'credentials.json', 'a\\b.md']) {
    assert.equal(resolveInFolder('docs', ref, isSecretName), null, JSON.stringify(ref));
  }
  assert.equal(resolveAsset('docs', 'guide.md', isSecretName), null, 'a page may still only have styles, scripts, pictures and fonts written into it');
  assert.equal(resolveAsset('docs', 'style.css', isSecretName), 'docs/style.css');
});

// ---- what a document may do: checked in the source, since no browser is here ----------------------------------------------------------------

test('a markdown document is drawn without raw HTML, loads nothing from the internet, and opens outside links with no opener', () => {
  const doc = read('./MarkdownFile.tsx');
  const code = doc.replace(/\/\/.*|\/\*\*[\s\S]*?\*\//g, '');
  assert.doesNotMatch(code, /rehype-raw|rehypeRaw|dangerouslySetInnerHTML|allowDangerousHtml|innerHTML/, 'a document is never drawn as markup');
  assert.equal((code.match(/<img/g) ?? []).length, 1, 'one picture tag, and it only shows an address made from the folder');
  assert.match(code, /<img className="fr-img" src=\{mine\.url\} alt=\{alt\} \/>/);
  assert.match(code, /img: \(\{ src, alt \}[^)]*\) => <FolderImage /, 'every markdown picture goes through the folder loader');
  assert.match(code, /target="_blank" rel="noopener noreferrer"/);
  assert.match(code, /const path = useMemo\(\(\) => resolve\(src\), \[resolve, src\]\);\s*const \[result/, 'a picture is looked up in the folder first');
  assert.match(code, /if \(!path\) return undefined;/, 'a reference outside the folder (the internet) is never fetched');
  assert.match(code, /URL\.revokeObjectURL/, 'the temporary addresses are given back');
  assert.match(code, /const path = ref \? resolve\(ref\) : null;/, 'a link to a file is checked before it is made clickable');
  assert.match(code, /className="fr-deadlink"/, 'a link that fails the check is only text');
});

test('the reader opens files through a source that checks the path, never writes by itself, and sends a page to the sandbox instead of running it', () => {
  const reader = read('./FileReader.tsx');
  assert.match(reader, /import \{ isSecretName \} from '\.\.\/localWorkspace';/, 'the real list of secret names, not a copy');
  assert.match(reader, /setList\(await source\.list\(\)\)/);
  assert.match(reader, /const file = await source\.readText\(path\);/);
  assert.match(reader, /await onOpenPage\(path\);\n\s+return;/, 'an HTML page is never drawn here');
  const sources = read('../pageSource.ts');
  assert.match(sources, /isSecret: isSecretName, hasAccess: hasReadPermission, stamp: fileStamp/);
  assert.match(sources, /serverSource\(\{ files: listRunnerFolderFiles, file: readRunnerFolderFile \}, isSecretName\)/);
  assert.doesNotMatch(reader.replace(/\/\/.*/g, ''), /createWritable|iframe|srcDoc|dangerouslySetInnerHTML|fetch\(/);
  const panel = read('./PagePanel.tsx');
  assert.match(panel, /content\.view === 'browse' \? <FolderBrowser getSource=\{getSource\} onOpenPage=\{openPage\} \/>/);
  assert.match(panel, /content\.view === 'file' \? <FileView key=\{content\.id\} path=\{content\.path\} getSource=\{getSource\} onOpenPage=\{openPage\} onSave=\{onSave\} \/>/);
  assert.match(panel, /await openFromFolder\(handle, path\);/, 'the page opens through the same reader as before, sandbox and all');
});

test('the store opens the file list and one file, and the folder menu offers them', () => {
  const store = read('./pagePanelStore.ts');
  assert.match(store, /openBrowse: \(\) => \{ if \(state\.available && mayLeave\(false\)\) update\(\{ content: \{ view: 'browse' \}, unsaved: null \}\); \}/);
  assert.match(store, /openFile: \(path: string, quiet = false\) => \{ if \(state\.available && mayLeave\(quiet\)\) update\(\{ content: \{ view: 'file', id: \+\+opened, path \}, unsaved: null \}\); \}/);
  assert.match(read('../pages/Chat.tsx'), /\{ label: 'Browse files', run: pagePanel\.openBrowse \}/);
});

test('the styles for the reader exist for what it draws', () => {
  const css = read('./__styles__/FileReader.css');
  for (const selector of ['.fr-tree', '.fr-md', '.fr-md .fr-table', '.fr-md .fr-code', '.fr-md .fr-noimg', '.fr-md .fr-deadlink', '.fr-scroll', '.fr-plain', '.fr-front']) assert.ok(css.includes(selector), selector);
});

test('a size is said in words', () => {
  assert.equal(sizeText(0), '0 bytes');
  assert.equal(sizeText(999), '999 bytes');
  assert.equal(sizeText(1500), '1.5 KB');
  assert.equal(sizeText(25_000), '25 KB');
  assert.equal(sizeText(2_400_000), '2.4 MB');
});
