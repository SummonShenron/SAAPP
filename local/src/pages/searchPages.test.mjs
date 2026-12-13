// What search engines read (index.html, public/robots.txt, public/sitemap.xml). The text in index.html is what a crawler sees before the app runs, so it must keep saying what the landing page says.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const page = read('../../index.html');
const landing = read('./LandingPage.tsx');
const HOME = 'https://sonicassistant.com/';

test('the page has a real title, a description short enough to be shown whole, and one home address', () => {
  const title = page.match(/<title>([^<]+)<\/title>/)[1];
  assert.ok(title.startsWith('Sonic Assistant') && title.length <= 60, title);
  const description = page.match(/name="description" content="([^"]+)"/)[1];
  assert.ok(description.length >= 50 && description.length <= 160, String(description.length));
  assert.ok(page.includes(`<link rel="canonical" href="${HOME}" />`));
});

test('the text read before the app runs is inside the root, so the app replaces it, and matches the landing page', () => {
  const root = page.match(/<div id="root">([\s\S]*?)<\/div>/)[1];
  assert.match(root, /<h1>Sonic Assistant<\/h1>/);
  for (const line of ['An AI assistant that remembers you, helps you code, and runs your checks.', "Built by Jack Harper. A RAG pipeline with each person's data kept separate."]) {
    assert.ok(root.includes(line), line);
    assert.ok(landing.includes(line), `the landing page no longer says: ${line}`);
  }
  assert.ok(root.includes('href="/#/privacy"') && root.includes('href="/#/terms"'));
});

test('a link into the app takes the introduction away before the app starts, and the front page keeps it', () => {
  const script = page.match(/<script>([^<]*intro[^<]*)<\/script>/)[1];
  const run = hash => {
    let removed = false;
    new Function('location', 'document', script)({ hash }, { getElementById: id => (id === 'intro' ? { remove: () => { removed = true; } } : null) });
    return removed;
  };
  assert.equal(run(''), false);
  assert.equal(run('#/'), false);
  assert.equal(run('#/chat'), true);
  assert.ok(page.indexOf('id="intro"') < page.indexOf(script) && page.indexOf(script) < page.indexOf('src="/src/main.tsx"'));
});

test('the introduction stays up while sign-in gets ready, instead of a bare loading line', () => {
  const gate = read('../components/Clerk.tsx');
  assert.match(gate, /document\.getElementById\('intro'\)\?\.outerHTML/);
  assert.match(gate, /isReady \? children : intro \? \(/);
  assert.match(gate, /dangerouslySetInnerHTML=\{\{ __html: intro \}\}/);
});

test('crawlers are let in and pointed at a sitemap that lists only real addresses', () => {
  const robots = read('../../public/robots.txt');
  assert.match(robots, /^User-agent: \*\r?\nAllow: \/\r?$/m);
  assert.ok(robots.includes(`Sitemap: ${HOME}sitemap.xml`));
  const listed = [...read('../../public/sitemap.xml').matchAll(/<loc>([^<]+)<\/loc>/g)].map(m => m[1]);
  assert.deepEqual(listed, [HOME]);
});
