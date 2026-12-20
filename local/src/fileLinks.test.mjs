// Which words in a reply are files of the connected folder (fileLinks.ts), and that the chat wires them to the file pane and opens a file when Sonic's show_file asks.
// Run with: node --test src/fileLinks.test.mjs   (from local/)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { decodeLink, makeFileIndex, pathText } from './fileLinks.ts';
import { fileKind, languageOf } from './folderFiles.ts';
import { resolveAsset } from './localPages.ts';

const isSecret = name => name === '.env' || name.startsWith('.env.') || name === 'credentials.json' || name.endsWith('.pem');
const read = name => readFileSync(new URL(name, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

const PATHS = ['README.md', 'docs/guide.md', 'docs/plan.md', 'plans/plan.md', 'src/app.py', 'src/lib/util.ts', 'notes/Todo.md', 'src/Node.js.md', 'assets/logo.png'];
const index = makeFileIndex(PATHS, isSecret);

test('a path is read from the decoration around it, and what cannot be inside the folder is no path at all', () => {
  assert.equal(pathText('docs/guide.md'), 'docs/guide.md');
  assert.equal(pathText('  ./docs/guide.md  '), 'docs/guide.md');
  assert.equal(pathText('././docs/guide.md'), 'docs/guide.md');
  assert.equal(pathText('docs/guide.md:12'), 'docs/guide.md');
  assert.equal(pathText('docs/guide.md:12-40'), 'docs/guide.md');
  for (const bad of ['', '   ', '/etc/passwd', 'C:\\x\\y.md', 'a\\b.md', 'https://example.com/a.md', 'mailto:a@b.c', 'two words.md', 'x'.repeat(301)]) assert.equal(pathText(bad), null, bad);
});

test('a word is a file only when the folder holds it: exactly, ignoring case, or by a name only one file has', () => {
  assert.equal(index.find('docs/guide.md'), 'docs/guide.md');
  assert.equal(index.find('./docs/guide.md:7'), 'docs/guide.md');
  assert.equal(index.find('readme.md'), 'README.md');
  assert.equal(index.find('notes/todo.md'), 'notes/Todo.md');
  assert.equal(index.find('guide.md'), 'docs/guide.md');          // Sonic often says only the name
  assert.equal(index.find('util.ts'), 'src/lib/util.ts');
  assert.equal(index.find('lib/util.ts'), 'src/lib/util.ts');
  assert.equal(index.find('logo.png'), 'assets/logo.png');
});

test('a name two files share is not guessed, and what the folder does not hold stays plain code', () => {
  assert.equal(index.find('plan.md'), null);          // docs/plan.md and plans/plan.md
  assert.equal(index.find('docs/plan.md'), 'docs/plan.md');
  for (const text of ['Node.js', 'Next.js', 'e.g.', 'nope.md', 'docs/made-up.md', 'src', 'guide', 'docs']) assert.equal(index.find(text), null, text);
});

test('hidden files and secrets are never in the index, even when the list holds them', () => {
  const sneaky = makeFileIndex(['.env', '.sonic/memory.md', 'docs/.hidden.md', 'keys/server.pem', 'config/credentials.json', '~$lock.md', 'ok.md'], isSecret);
  for (const text of ['.env', '.sonic/memory.md', 'memory.md', 'docs/.hidden.md', 'server.pem', 'credentials.json', '~$lock.md']) assert.equal(sneaky.find(text), null, text);
  assert.equal(sneaky.find('ok.md'), 'ok.md');
});

test('nothing outside the folder is ever a file of it', () => {
  for (const text of ['../README.md', '/README.md', 'docs/../../README.md', 'https://example.com/README.md', 'C:\\README.md']) assert.equal(index.find(text), null, text);
});

test('a reply shows a file as a button that opens it, a link written as a plain path likewise, and nothing is linked without an index', () => {
  const markdown = read('components/MessageMarkdown.tsx');
  assert.match(markdown, /const file = fileIndex && typeof children === 'string' \? fileIndex\.find\(children\) : null;/);
  assert.match(markdown, /<button type="button" className="reply-code reply-file" title="Open in the file pane" onClick=\{\(\) => onOpenFile\?\.\(file\)\}>/);
  assert.match(markdown, /!\/\^\(\[a-z\]\[a-z0-9\+\.-\]\*:\|\[#\/\]\)\/i\.test\(href\) && fileIndex \? fileIndex\.find\(decodeLink\(href\)\.split\('#'\)\[0\]\) : null/, 'only a relative path is looked up, never a web address');
  assert.match(markdown, /const linkedFile = !isMemoryLink && !isDownloadLink/);
  assert.match(markdown, /\[messageId, onOpenMemory, getTokenRef, CodeBlock, fileIndex, onOpenFile\]/, 'the map is rebuilt when the index changes');
  assert.doesNotMatch(markdown, /dangerouslySetInnerHTML/);
});

test('the chat reads the folder list for the index, passes it to every message, and opens the file Sonic shows', () => {
  const chat = read('pages/Chat.tsx');
  assert.match(chat, /const fileIndex = useFolderFileIndex\(getPageSource, `\$\{folderOrigin \?\? ''\}\|\$\{workspace\.folderName \?\? ''\}\|\$\{workspace\.status\}\|\$\{workspace\.fileCount \?\? ''\}\|\$\{workspace\.lastEdit\?\.id \?\? ''\}`\);/);
  assert.match(chat, /<ChatMessageList\n\s+messages=\{messages\}\n\s+fileIndex=\{fileIndex\}/);
  assert.match(chat, /fileIndex=\{fileIndex\} onOpenFile=\{pagePanel\.openFile\}/);
  assert.match(chat, /if \(payload\.event === 'show_file'\) \{[^}]*typeof payload\.path === 'string' && payload\.path\) pagePanel\.openFile\(payload\.path, true\);/s);
  const api = read('api.ts');
  assert.match(api, /filePane = false/);
  assert.match(api, /file_pane: filePane,/);
  assert.match(chat, /extension\.tab\?\.url \?\? null,\n\s+!isEmbedded\n\s+\);/, 'only a page that has the pane says so');
  const hook = read('hooks/useFolderFileIndex.ts');
  assert.match(hook, /source\.access\(false\)\.then\(allowed => \(allowed \? source\.list\(\) : null\)\)/);
  assert.match(hook, /makeFileIndex\(result\.files, isSecretName, result\.more\)/);
  assert.match(hook, /loaded\.key === refreshKey \? loaded\.index : null/, 'an index for an older folder state is not used');
});

test('a file button looks like a file, and is a button for the keyboard', () => {
  const css = read('components/__styles__/ReplyText.css');
  assert.match(css, /button\.reply-file \{[^}]*cursor: pointer;/s);
  assert.match(css, /button\.reply-file:hover, \.message-text button\.reply-file:focus-visible/);
});

test('two files whose names differ only by case are told apart exactly, and not guessed between when the case does not decide', () => {
  const both = makeFileIndex(['docs/Notes.md', 'docs/notes.md'], isSecret);
  assert.equal(both.find('docs/Notes.md'), 'docs/Notes.md');
  assert.equal(both.find('docs/notes.md'), 'docs/notes.md');
  assert.equal(both.find('DOCS/NOTES.MD'), null);
});

test('a link that is not valid to decode is left as written, never an error that stops the reply being drawn', () => {
  assert.equal(decodeLink('docs/my%20file.md'), 'docs/my file.md');
  assert.equal(decodeLink('notes/50%off.md'), 'notes/50%off.md');
  assert.equal(decodeLink('docs/100%.md'), 'docs/100%.md');
  assert.doesNotThrow(() => decodeLink('%E0%A4%A'));
  assert.equal(index.find(decodeLink('docs/guide.md')), 'docs/guide.md');
});

test('names that Object.prototype also has are not file types', () => {
  for (const name of ['report.constructor', 'x.toString', 'y.valueOf', 'z.hasOwnProperty', 'w.__proto__', 'constructor']) {
    assert.equal(fileKind(name), 'other', name);
    assert.equal(languageOf(name), 'text', name);
    assert.equal(resolveAsset('', name, isSecret), null, name);
  }
  assert.equal(fileKind('logo.png'), 'image');
  assert.equal(fileKind('app.py'), 'code');
  assert.equal(languageOf('app.py'), 'python');
  assert.equal(resolveAsset('', 'style.css', isSecret), 'style.css');
});

test('an index made from a list that was cut short links only exact paths, never a bare name that an unseen file could share', () => {
  const partial = makeFileIndex(['docs/guide.md', 'README.md'], isSecret, true);
  assert.equal(partial.find('docs/guide.md'), 'docs/guide.md');
  assert.equal(partial.find('./docs/guide.md:3'), 'docs/guide.md');
  assert.equal(partial.find('guide.md'), null);
  assert.equal(partial.find('readme.md'), null);
  assert.equal(makeFileIndex(['docs/guide.md'], isSecret, false).find('guide.md'), 'docs/guide.md');
});
