// Reading ordinary files from the connected folder, for the file reader in the side panel (components/FileReader.tsx). Everything is read in the browser through the folder handle the person
// already gave: nothing is uploaded and no server is asked.
//
// What may be shown: only text and pictures, only from inside the chosen folder, never a hidden file or folder, never a file whose name marks it as holding secrets (isSecretName), and never a
// file that looks binary. A file over MAX_READ_BYTES is cut and says so. The words in a file are somebody's writing, not Sonic's: the reader draws them as text and never runs or loads anything
// they point at (components/MarkdownFile.tsx).
import { extensionOf, folderOf, readFile, resolveInFolder, type IsSecret } from './localPages.ts';          // with the extension: the test runner loads this file directly, and needs it (the build allows it)
import type { FsDirectoryHandle, FsFileHandle } from './localWorkspace';

export { folderOf, resolveInFolder };

export const MAX_READ_BYTES = 1_000_000;
export const MAX_IMAGE_BYTES = 5_000_000;
export const MAX_LIST_FILES = 3000;
const MAX_DEPTH = 8;
const MAX_ENTRIES = 30_000;
const SNIFF_BYTES = 8000;
/** Not listed: other people's code, caches and build output that nobody reads. (Hidden folders such as .git are skipped for being hidden.) */
export const SKIP_DIRS = new Set(['node_modules', '__pycache__', 'venv', 'coverage', 'chroma_db', 'index-db', 'dist', 'build', 'target', 'site-packages']);

export type FileKind = 'markdown' | 'page' | 'image' | 'code' | 'text' | 'other';

const MARKDOWN = new Set(['md', 'markdown', 'mdown', 'mdx']);
const PAGES = new Set(['html', 'htm', 'svg']);
export const IMAGE_TYPES: Record<string, string> = {
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp', avif: 'image/avif', ico: 'image/x-icon', bmp: 'image/bmp', svg: 'image/svg+xml',
};
/** The language the highlighter is told for each extension (react-syntax-highlighter's Prism names). */
const LANGUAGES: Record<string, string> = {
  py: 'python', js: 'javascript', mjs: 'javascript', cjs: 'javascript', jsx: 'jsx', ts: 'typescript', tsx: 'tsx', json: 'json', jsonc: 'json', yml: 'yaml', yaml: 'yaml', toml: 'toml',
  css: 'css', scss: 'scss', sass: 'sass', less: 'less', sh: 'bash', bash: 'bash', zsh: 'bash', ps1: 'powershell', bat: 'batch', cmd: 'batch', sql: 'sql', java: 'java', kt: 'kotlin',
  go: 'go', rs: 'rust', rb: 'ruby', php: 'php', c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', hpp: 'cpp', cs: 'csharp', swift: 'swift', xml: 'markup', vue: 'markup', ini: 'ini',
  gradle: 'groovy', lua: 'lua', r: 'r', dart: 'dart', graphql: 'graphql', tf: 'hcl', proto: 'protobuf',
};
const NAME_LANGUAGES: Record<string, string> = { dockerfile: 'docker', makefile: 'makefile', gemfile: 'ruby', rakefile: 'ruby', procfile: 'text' };
const TEXT_EXTENSIONS = new Set(['txt', 'text', 'log', 'csv', 'tsv', 'cfg', 'conf', 'rst', 'tex', 'properties', 'lock', 'gitignore', 'editorconfig', 'npmrc']);
const TEXT_NAMES = new Set(['license', 'licence', 'readme', 'notice', 'authors', 'changelog', 'contributing', 'codeowners', 'copying']);

function nameOf(path: string): string {
  return path.slice(path.lastIndexOf('/') + 1);
}

/** What kind of thing a path names, from its extension or well-known name alone. 'other' is anything the reader does not list (it can still try one it is sent to). */
export function fileKind(path: string): FileKind {
  const name = nameOf(path).toLowerCase();
  const ext = extensionOf(name);
  if (MARKDOWN.has(ext)) return 'markdown';
  if (PAGES.has(ext)) return 'page';
  if (Object.hasOwn(IMAGE_TYPES, ext)) return 'image';      // hasOwn, never `in`: a file named x.constructor or x.toString is not a picture
  if (Object.hasOwn(LANGUAGES, ext) || Object.hasOwn(NAME_LANGUAGES, name)) return 'code';
  if (TEXT_EXTENSIONS.has(ext) || TEXT_NAMES.has(name)) return 'text';
  return 'other';
}

/** The highlighter's language for a path ("text" when it has none). */
export function languageOf(path: string): string {
  const name = nameOf(path).toLowerCase();
  const ext = extensionOf(name);
  return (Object.hasOwn(LANGUAGES, ext) ? LANGUAGES[ext] : undefined) ?? (Object.hasOwn(NAME_LANGUAGES, name) ? NAME_LANGUAGES[name] : undefined) ?? 'text';
}

/** Whether a path may be opened at all: no hidden part, nothing above the folder, no secrets. The list never offers one that fails this, and a link in a document is checked again here. */
export function isReadablePath(path: string, isSecret: IsSecret): boolean {
  if (!path || path.includes('\\') || path.includes('\0')) return false;
  const parts = path.split('/');
  if (parts.some(part => part === '' || part === '.' || part === '..' || part.startsWith('.') || part.startsWith('~$'))) return false;
  return !isSecret(parts[parts.length - 1].toLowerCase());
}

/** The files in the folder the reader can show, as paths from the folder, the nearest the top first. `more` says the list was cut short. */
export async function listReadableFiles(root: FsDirectoryHandle, isSecret: IsSecret): Promise<{ files: string[]; more: boolean }> {
  const files: string[] = [];
  const queue: { dir: FsDirectoryHandle; prefix: string; depth: number }[] = [{ dir: root, prefix: '', depth: 0 }];
  let seen = 0;
  while (queue.length) {
    const { dir, prefix, depth } = queue.shift()!;
    const entries: (FsFileHandle | FsDirectoryHandle)[] = [];
    try {
      for await (const entry of dir.values()) {
        entries.push(entry);
        if ((seen += 1) >= MAX_ENTRIES) break;
      }
    } catch {
      continue;      // a folder that cannot be read is left out
    }
    entries.sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      if (entry.name.startsWith('.') || entry.name.startsWith('~$')) continue;
      if (entry.kind === 'directory') {
        if (depth < MAX_DEPTH && !SKIP_DIRS.has(entry.name)) queue.push({ dir: entry, prefix: `${prefix}${entry.name}/`, depth: depth + 1 });
      } else if (fileKind(entry.name) !== 'other' && !isSecret(entry.name.toLowerCase())) {
        if (files.length >= MAX_LIST_FILES) return { files, more: true };
        files.push(`${prefix}${entry.name}`);
      }
    }
    if (seen >= MAX_ENTRIES) return { files, more: true };
  }
  return { files, more: false };
}

export interface TreeNode {
  name: string;
  path: string;
  /** null for a file. */
  children: TreeNode[] | null;
}

/** The list as folders and files: folders first, then by name (numbers in names in order, case ignored). */
export function buildTree(paths: string[]): TreeNode[] {
  const root: TreeNode = { name: '', path: '', children: [] };
  const folders = new Map<string, TreeNode>([['', root]]);
  for (const path of paths) {
    const parts = path.split('/');
    let parent = root;
    for (let i = 0; i < parts.length; i += 1) {
      const here = parts.slice(0, i + 1).join('/');
      const isFile = i === parts.length - 1;
      let node = folders.get(here);
      if (!node && isFile) {
        node = { name: parts[i], path: here, children: null };
        parent.children!.push(node);
      } else if (!node) {
        node = { name: parts[i], path: here, children: [] };
        folders.set(here, node);
        parent.children!.push(node);
      }
      parent = node;
    }
  }
  const order = (nodes: TreeNode[]): TreeNode[] => {
    nodes.sort((a, b) => Number(b.children !== null) - Number(a.children !== null) || a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true }));
    nodes.forEach(node => node.children && order(node.children));
    return nodes;
  };
  return order(root.children!);
}

export interface TextFile {
  text: string;
  /** The file was longer than MAX_READ_BYTES and only its start is held. */
  truncated: boolean;
  size: number;
}

export const NOT_SHOWN = 'That file is not shown here: hidden files, files that look like they hold secrets, and anything outside the folder are never opened.';
export const NOT_FOUND = 'That file could not be read. It may have been moved or deleted.';
export const LOOKS_BINARY = 'That looks like a binary file (not text), so it is not shown here.';

/** One text file from the folder. Throws an Error whose message is for the person. */
export async function readFolderText(root: FsDirectoryHandle, path: string, isSecret: IsSecret): Promise<TextFile> {
  if (!isReadablePath(path, isSecret)) throw new Error(NOT_SHOWN);
  const file = await readFile(root, path);
  if (!file) throw new Error(NOT_FOUND);
  const head = new Uint8Array(await file.slice(0, SNIFF_BYTES).arrayBuffer());
  if (head.includes(0)) throw new Error(LOOKS_BINARY);
  const truncated = file.size > MAX_READ_BYTES;
  return { text: await (truncated ? file.slice(0, MAX_READ_BYTES) : file).text(), truncated, size: file.size };
}

/** A picture from the folder as a temporary address the page can show (the caller revokes it with URL.revokeObjectURL). Null when it may not or cannot be shown. */
export async function readFolderImage(root: FsDirectoryHandle, path: string, isSecret: IsSecret): Promise<string | null> {
  const ext = extensionOf(nameOf(path).toLowerCase());
  const type = Object.hasOwn(IMAGE_TYPES, ext) ? IMAGE_TYPES[ext] : undefined;
  if (!type || !isReadablePath(path, isSecret)) return null;
  const file = await readFile(root, path);
  if (!file || file.size > MAX_IMAGE_BYTES) return null;
  return URL.createObjectURL(new Blob([await file.arrayBuffer()], { type }));
}

/** A document's front matter (the block of settings between two --- lines at its very top) and what follows it. `front` is null when there is none. */
export function splitFrontMatter(text: string): { front: string | null; body: string } {
  if (!text.startsWith('---')) return { front: null, body: text };
  const match = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/.exec(text.slice(0, 8000));
  return match ? { front: match[1], body: text.slice(match[0].length) } : { front: null, body: text };
}

/** The anchor a heading gets (the way GitHub does it, so links written for it work): lower case, punctuation gone, spaces to hyphens. */
export function slugOf(text: string): string {
  return text.toLowerCase().trim().replace(/[^\p{L}\p{N}\s_-]/gu, '').replace(/\s+/g, '-');
}

/** A file's size in words a person reads. */
export function sizeText(bytes: number): string {
  if (bytes < 1000) return `${bytes} bytes`;
  if (bytes < 1_000_000) return `${(bytes / 1000).toFixed(bytes < 10_000 ? 1 : 0)} KB`;
  return `${(bytes / 1_000_000).toFixed(1)} MB`;
}
