// The page panel: what the safety wrapper is made of, what counts as a page, and which folder files may be written into one. What actually gets out of a frame cannot be checked here (no
// browser); it was measured in headless Edge against pageSandbox.ts with pages written to leak.
// Run with: node --test src/components/pagePanel.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  POLICY, SANDBOX, asksForOutside, defuseTags, downloadName, firstPageIn, frameDocument, hasScripts, isSelfContainedPage, pageKind, pageTitle, runPage,
} from '../pageSandbox.ts';
import {
  MAX_ASSET_BYTES, MAX_PAGE_FILES, MAX_TOTAL_BYTES, assetReader, inlineCss, keepInside, listPageFiles, resolveAsset,
} from '../localPages.ts';

const WHOLE = '<!doctype html><html><head><title>Spend by month</title><style>body{margin:0}</style></head><body><h1>x</h1></body></html>';

test('neither frame is ever given the app’s origin, and the policy lets nothing load from the network', () => {
  assert.deepEqual(SANDBOX, { preview: '', run: 'allow-scripts' });
  for (const mode of ['preview', 'run']) {
    const policy = POLICY[mode];
    assert.match(policy, /^default-src 'none';/);
    assert.doesNotMatch(policy, /https?:|\*|'self'|connect-src|frame-src/);
    assert.match(policy, /form-action 'none'/);
    assert.match(policy, /base-uri 'none'/);
  }
  assert.doesNotMatch(POLICY.preview, /script-src/);
  assert.match(POLICY.run, /script-src 'unsafe-inline' 'unsafe-eval'$/);
});

test('the wrapper puts the policy before the inner frame, and the page cannot break out of the attribute it travels in', () => {
  const hostile = '"></iframe><script>top.stolen=1</script><p a="&quot;';
  for (const mode of ['preview', 'run']) {
    const doc = frameDocument(hostile, mode, 'dark');
    assert.ok(doc.indexOf('http-equiv="Content-Security-Policy"') < doc.indexOf('<iframe'));
    assert.ok(doc.includes(`content="${POLICY[mode]}"`));
    assert.ok(doc.includes(`<iframe title="Page" sandbox="${SANDBOX[mode]}" srcdoc="`));
    assert.equal((doc.match(/<\/iframe>/g) ?? []).length, 2, 'the wrapper’s own end tag and the one inside the quoted page');
    assert.ok(doc.includes('srcdoc="&quot;></iframe>'), 'the quote is escaped, so the end tag after it is only text');
    assert.ok(doc.includes('&amp;quot;'), 'an ampersand in the page stays an ampersand');
    assert.ok(doc.includes('color-scheme:dark'));
  }
});

test('the app draws the frame with the sandbox of the chosen way and never allows the same origin', () => {
  const panel = readFileSync(new URL('./PagePanel.tsx', import.meta.url), 'utf8');
  assert.match(panel, /<iframe key=\{`\$\{mode\}-\$\{runs\}-\$\{scheme\}`\} className="pp-frame" title=\{title\} sandbox=\{SANDBOX\[mode\]\} srcDoc=\{frame\} \/>/);
  assert.equal((panel.match(/<iframe/g) ?? []).length, 1);
  assert.match(panel, /useState<PageMode>\('preview'\)/, 'every page starts with scripts off');
  assert.match(panel, /<Page key=\{content\.id\}/, 'a new opening is a new component, so Run does not carry over');
  assert.match(panel, /mode === 'run' \? runPage\(source, kind\) : previewPage\(source, kind\)/);
  const sandbox = readFileSync(new URL('../pageSandbox.ts', import.meta.url), 'utf8');
  assert.doesNotMatch(sandbox.replace(/\/\/.*|\/\*\*[\s\S]*?\*\//g, ''), /allow-same-origin/);
});

test('a page that runs gets stand-ins for storage and in-page links, ahead of its own scripts and after the doctype', () => {
  const run = runPage('<!-- c --><!DOCTYPE html><html><script>first()</script></html>', 'html');
  assert.ok(run.startsWith('<!-- c --><!DOCTYPE html><script>'));
  assert.ok(run.indexOf('localStorage') < run.indexOf('first()'));
  assert.ok(run.includes('a[href^="#"]'));
  assert.ok(runPage('<p>hi</p>', 'html').startsWith('<!doctype html><script>'));
  assert.match(runPage('<svg></svg>', 'svg'), /^<!doctype html><script>[\s\S]*<meta charset="utf-8"><style>[\s\S]*<svg><\/svg>$/);
});

test('tags that can ask the network are renamed wherever they are left in a preview', () => {
  const out = defuseTags('<style><link rel=prerender href=x></style><BASE href=y></base><meta http-equiv="refresh" content="0"><meta charset="utf-8"><basefont><linearGradient></linearGradient>&lt;link&gt;');
  assert.equal(out, '<style><x-link rel=prerender href=x></style><x-BASE href=y></x-base><x-meta http-equiv="refresh" content="0"><meta charset="utf-8"><basefont><linearGradient></linearGradient>&lt;link&gt;');
});

test('which fenced blocks can be opened', () => {
  assert.equal(pageKind('html', '<div>x</div>'), 'html');
  assert.equal(pageKind('HTML', WHOLE), 'html');
  assert.equal(pageKind('svg', '<svg viewBox="0 0 1 1"></svg>'), 'svg');
  assert.equal(pageKind('xml', '<?xml version="1.0"?>\n<svg></svg>'), 'svg');
  assert.equal(pageKind('text', WHOLE), 'html');
  assert.equal(pageKind('text', '<div>x</div>'), null);
  assert.equal(pageKind('xml', '<project></project>'), null);
  assert.equal(pageKind('tsx', '<svg></svg>'), null, 'a component that begins with a drawing is code');
  assert.equal(pageKind('python', 'print("<html>")'), null);
  assert.equal(pageKind('html', 'just words'), null);
});

test('only a whole page that needs nothing else is opened by itself', () => {
  assert.equal(isSelfContainedPage('html', WHOLE), true);
  assert.equal(isSelfContainedPage('html', WHOLE.replace('</html>', '')), false, 'cut off before the end');
  assert.equal(isSelfContainedPage('html', '<div><style></style></div>'), false, 'a piece of a page');
  assert.equal(isSelfContainedPage('html', '<!doctype html><html><body><div id="root"></div></body></html>'), false, 'a project’s empty entry page has no look of its own');
  assert.equal(isSelfContainedPage('html', WHOLE.replace('<h1>x</h1>', '<script type="module" src="/src/main.tsx"></script>')), false, 'needs a file beside it');
  assert.equal(isSelfContainedPage('svg', `<svg>${'<circle r="1"/>'.repeat(30)}</svg>`), true);
  assert.equal(isSelfContainedPage('svg', '<svg><path d="M0 0"/></svg>'), false, 'a small icon snippet');
});

test('the first whole page in a reply is found with its name, and nothing else is', () => {
  const reply = `Here you go.\n\n\`\`\`css\nbody{}\n\`\`\`\n\n\`\`\`html\n${WHOLE}\n\`\`\`\n\nWant bars instead?`;
  assert.deepEqual(firstPageIn(reply), { kind: 'html', source: WHOLE, title: 'Spend by month' });
  assert.equal(firstPageIn('```python\nprint(1)\n```'), null);
  assert.equal(firstPageIn(`words ${WHOLE} words`), null, 'not in a block');
  assert.equal(firstPageIn(`\`\`\`html\n${WHOLE.slice(0, 40)}`), null, 'a block that never closed');
  assert.equal(firstPageIn('```html\n<p>a piece</p>\n```'), null);
});

test('a page’s name and the name it downloads under', () => {
  assert.equal(pageTitle('<title> A &amp; B\n </title>'), 'A & B');
  assert.equal(pageTitle('<body><h1>The <em>chart</em></h1></body>'), 'The chart');
  assert.equal(pageTitle('<p>none</p>', 'file.html'), 'file.html');
  assert.equal(pageTitle(`<title>${'x'.repeat(200)}</title>`).length, 80);
  assert.equal(downloadName('A & B: 2026!', 'html'), 'a-b-2026.html');
  assert.equal(downloadName('../..', 'svg'), 'page.svg');
});

test('Run is offered only when there is something to run, and outside files are pointed out', () => {
  assert.equal(hasScripts(WHOLE), false);
  assert.equal(hasScripts('<svg><rect/></svg>'), false);
  assert.equal(hasScripts('<script>1</script>'), true);
  assert.equal(hasScripts('<button onclick="go()">x</button>'), true);
  assert.equal(hasScripts('<a href="javascript:go()">x</a>'), true);
  assert.equal(asksForOutside(WHOLE), false);
  assert.equal(asksForOutside('<a href="https://example.com">a link is not a file</a>'), false);
  assert.equal(asksForOutside('<script src="https://cdn.example/x.js"></script>'), true);
  assert.equal(asksForOutside('<img src="//cdn.example/x.png">'), true);
  assert.equal(asksForOutside('<link rel="stylesheet" href="https://cdn.example/x.css">'), true);
  assert.equal(asksForOutside('<style>body{background:url(https://cdn.example/x.png)}</style>'), true);
  assert.equal(asksForOutside('<script type="module">import x from "https://cdn.example/x.js"</script>'), true);
});

// ---- the connected folder ----

const isSecret = name => name === '.env' || name === 'secrets.json' || name.endsWith('.pem') || name === 'credentials.png';

test('only files inside the folder, of allowed kinds, that are neither hidden nor secret, can be written into a page', () => {
  assert.equal(resolveAsset('site', 'app.js', isSecret), 'site/app.js');
  assert.equal(resolveAsset('site/pages', '../css/a.css?v=2#x', isSecret), 'site/css/a.css');
  assert.equal(resolveAsset('site/pages', '/img/a.png', isSecret), 'img/a.png', 'from the top of the folder');
  assert.equal(resolveAsset('', './a%20b.PNG', isSecret), 'a b.PNG');
  for (const ref of ['../a.js', '../../x.js', '%2e%2e/a.js', 'https://x/a.js', '//x/a.js', 'data:text/js,1', 'file:///c/a.js', 'C:/a.js', '#top', '', '..\\a.js', '%5c..%5ca.js', '%00.js', '%E0%A4%A.js']) {
    assert.equal(resolveAsset('', ref, isSecret), null, ref);
  }
  assert.equal(resolveAsset('site', '../../a.js', isSecret), null, 'above the folder');
  assert.equal(resolveAsset('site', '.env', isSecret), null);
  assert.equal(resolveAsset('site', '.git/hooks/a.js', isSecret), null, 'a hidden folder');
  assert.equal(resolveAsset('site', '%2eenv.js', isSecret), null);
  assert.equal(resolveAsset('site', 'credentials.png', isSecret), null, 'a secret name, even with an allowed kind');
  assert.equal(resolveAsset('site', 'Credentials.PNG', isSecret), null, 'whatever its capitals');
  for (const ref of ['data.json', 'app.py', 'server.ts', 'notes.txt', 'key.pem', 'other.html', 'noextension']) assert.equal(resolveAsset('site', ref, isSecret), null, ref);
});

function folder(tree, name = 'project') {
  const child = (key, value) => (typeof value === 'object' && !value.size ? folder(value, key) : {
    kind: 'file', name: key,
    getFile: async () => ({ size: value.size ?? value.length, text: async () => String(value), arrayBuffer: async () => new TextEncoder().encode(String(value)).buffer }),
  });
  return {
    kind: 'directory', name,
    async *values() { for (const [key, value] of Object.entries(tree)) yield child(key, value); },
    async getDirectoryHandle(key) { if (typeof tree[key] !== 'object' || tree[key].size) throw new Error('no'); return folder(tree[key], key); },
    async getFileHandle(key) { if (tree[key] === undefined || (typeof tree[key] === 'object' && !tree[key].size)) throw new Error('no'); return child(key, tree[key]); },
  };
}

test('the list of pages leaves out hidden and library folders, and puts the nearest first', async () => {
  const root = folder({
    'z.html': 'z', 'a.htm': 'a', 'pic.SVG': 's', 'code.js': 'j', '~$doc.html': 'lock', '.hidden.html': 'h',
    deep: { 'in.html': 'i' }, dist: { 'built.html': 'b' }, node_modules: { 'n.html': 'n' }, '.git': { 'g.html': 'g' }, venv: { 'v.html': 'v' },
  });
  assert.deepEqual(await listPageFiles(root), { files: ['a.htm', 'pic.SVG', 'z.html', 'deep/in.html', 'dist/built.html'], more: false });
});

test('the list is cut at its limit and says so', async () => {
  const many = Object.fromEntries(Array.from({ length: MAX_PAGE_FILES + 5 }, (_, i) => [`p${String(i).padStart(4, '0')}.html`, 'x']));
  const found = await listPageFiles(folder(many));
  assert.equal(found.files.length, MAX_PAGE_FILES);
  assert.equal(found.more, true);
});

test('a stylesheet has its imports and pictures written in, and what may not be is left as it was and listed', async () => {
  const reader = assetReader(folder({
    css: { 'more.css': 'p{background:url("../img/a.png")}' },
    img: { 'a.png': 'PNG' },
    '.env': 'KEY=1',
  }), isSecret);
  const out = await inlineCss('@import "more.css";\n@import url(more.css) print;\ni{b:url(../.env)} j{b:url(https://x/y.png)} k{b:url(data:image/png;base64,AA)} l{b:url(#g)}', 'css', reader);
  assert.ok(out.startsWith('p{background:url("data:image/png;base64,UE5H")}\n@media print {\np{'));
  assert.ok(out.includes('url(../.env)') && out.includes('url(https://x/y.png)') && out.includes('url(#g)'));
  assert.ok(!out.includes('KEY'));
  assert.deepEqual([...reader.included].sort(), ['css/more.css', 'img/a.png']);
  assert.deepEqual([...reader.missing], ['../.env'], 'internet addresses and inline data are not the folder’s, so they are not listed');
});

test('a stylesheet that imports itself stops', async () => {
  const reader = assetReader(folder({ 'loop.css': '@import "loop.css";' }), isSecret);
  assert.equal(await inlineCss('@import "loop.css";', '', reader), '@import "loop.css";');
  assert.deepEqual([...reader.missing], [], 'stopped by the depth limit, not by running into the file count');
});

test('one file too large, or too much in all, is left out', async () => {
  const sized = size => ({ size, toString: () => 'x' });
  const reader = assetReader(folder({ 'big.png': sized(MAX_ASSET_BYTES + 1), 'a.png': sized(MAX_ASSET_BYTES) }), isSecret);
  assert.equal(await reader.dataUrl('', 'big.png'), null);
  const times = Math.floor(MAX_TOTAL_BYTES / MAX_ASSET_BYTES);
  for (let i = 0; i < times; i += 1) assert.ok(await reader.dataUrl('', 'a.png'));
  assert.equal(await reader.dataUrl('', 'a.png'), null, 'over the total');
});

test('no more than the count limit of files is written in', async () => {
  const reader = assetReader(folder({ 'a.png': 'P' }), isSecret);
  for (let i = 0; i < 80; i += 1) assert.ok(await reader.dataUrl('', 'a.png'), String(i));
  assert.equal(await reader.dataUrl('', 'a.png'), null);
});

test('text written into a script or style element cannot close it', () => {
  assert.equal(keepInside('a="</script>";b="</SCRIPT >"', 'script'), 'a="<\\/script>";b="<\\/SCRIPT >"');
  assert.equal(keepInside('/* </style> */', 'style'), '/* <\\/style> */');
});

test('the folder’s pages use the same secret-file rule as the upload', () => {
  const panel = readFileSync(new URL('./PagePanel.tsx', import.meta.url), 'utf8');
  assert.match(panel, /import \{ hasReadPermission, isSecretName, type FsDirectoryHandle \} from '\.\.\/localWorkspace';/);
  assert.match(panel, /readPage\(handle, path, isSecretName\)/);
});

test('the chat page offers the panel where it should and opens a finished page only in front of the person', () => {
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
  assert.match(chat, /pagePanel\.setAvailable\(!isEmbedded\)/);
  assert.match(chat, /useEffect\(\(\) => \{ pagePanel\.close\(\); \}, \[sessionId\]\);/);
  assert.match(chat, /if \(!failed && !stoppedByUser\) pacer\.finish\(\(\) => setReplyToOpen\(aiMessageId\)\);/);
  assert.match(chat, /reply\.sender !== 'ai' \|\| window\.matchMedia\('\(max-width: 768px\)'\)\.matches\) return;/);
  assert.match(chat, /pageContent && routeLocation\.pathname\.startsWith\('\/chat'\) && createPortal\(/, 'the chat stays mounted on other pages');
  assert.match(chat, /actions: \[\{ label: 'Browse files', run: pagePanel\.openBrowse \}, \{ label: 'Open a page', run: pagePanel\.openFiles \}/);
});
