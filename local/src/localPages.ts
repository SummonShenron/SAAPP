// Opening an HTML page from the connected folder (components/PagePanel.tsx). The page is read in the browser, with the files it pulls in written INTO it (styles, scripts, pictures, fonts), because
// the frame it is shown in can fetch nothing (pageSandbox.ts). Nothing here is uploaded.
//
// What may be written in: only the file types below, only from inside the chosen folder, never a hidden file or folder, never a file whose name marks it as holding secrets. The panel lists
// what was included, since a page that is Run could send out what is written in it.
import type { FsDirectoryHandle, FsFileHandle } from './localWorkspace';

export const PAGE_FILE = /\.(html?|svg)$/i;
export const MAX_PAGE_FILES = 300;
const MAX_DEPTH = 8;
const MAX_ENTRIES = 20_000;
export const MAX_ASSET_BYTES = 3_000_000;
export const MAX_TOTAL_BYTES = 8_000_000;
export const MAX_ASSETS = 80;
/** Not searched for pages. Build output (dist, build) is searched: opening a built page is the point. */
const SKIP_DIRS = new Set(['node_modules', '__pycache__', 'venv', 'coverage', 'chroma_db', 'index-db']);

export const ASSET_TYPES: Record<string, string> = {
  css: 'text/css', js: 'text/javascript', mjs: 'text/javascript',
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp', avif: 'image/avif', svg: 'image/svg+xml', ico: 'image/x-icon',
  woff: 'font/woff', woff2: 'font/woff2', ttf: 'font/ttf', otf: 'font/otf',
};

export type IsSecret = (lowerName: string) => boolean;

/** The pages in the folder, the nearest the top first. `more` says the list was cut short. */
export async function listPageFiles(root: FsDirectoryHandle): Promise<{ files: string[]; more: boolean }> {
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
      } else if (PAGE_FILE.test(entry.name)) {
        if (files.length >= MAX_PAGE_FILES) return { files, more: true };
        files.push(`${prefix}${entry.name}`);
      }
    }
    if (seen >= MAX_ENTRIES) return { files, more: true };
  }
  return { files, more: false };
}

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
}

export function folderOf(path: string): string {
  return path.split('/').slice(0, -1).join('/');
}

/** The path inside the folder that a reference (a link, a picture, a style sheet) means, or null when it may not be read at all: from the internet, outside the folder, hidden, or secret. Any file type. */
export function resolveInFolder(fromDir: string, ref: string, isSecret: IsSecret): string | null {
  const text = ref.trim();
  if (!text || text.startsWith('#') || text.startsWith('//') || /^[a-z][a-z0-9+.-]*:/i.test(text)) return null;
  let path = text.split(/[?#]/)[0];
  try {
    path = decodeURIComponent(path);
  } catch {
    return null;
  }
  if (path.includes('\\') || path.includes('\0')) return null;
  const parts = path.startsWith('/') ? [] : fromDir.split('/').filter(Boolean);
  for (const part of path.split('/')) {
    if (part === '' || part === '.') continue;
    if (part === '..') {
      if (!parts.length) return null;      // above the chosen folder
      parts.pop();
    } else if (part.startsWith('.')) {
      return null;
    } else {
      parts.push(part);
    }
  }
  const name = parts[parts.length - 1];
  if (!name || isSecret(name.toLowerCase())) return null;
  return parts.join('/');
}

/** The same, for a file a page may have written into it: only the types in ASSET_TYPES. */
export function resolveAsset(fromDir: string, ref: string, isSecret: IsSecret): string | null {
  const path = resolveInFolder(fromDir, ref, isSecret);
  return path && Object.hasOwn(ASSET_TYPES, extensionOf(path.slice(path.lastIndexOf('/') + 1))) ? path : null;
}

export async function readFile(root: FsDirectoryHandle, path: string): Promise<File | null> {
  const parts = path.split('/');
  try {
    let dir = root;
    for (const part of parts.slice(0, -1)) dir = await dir.getDirectoryHandle(part);
    return await (await dir.getFileHandle(parts[parts.length - 1])).getFile();
  } catch {
    return null;
  }
}

function base64(bytes: Uint8Array): string {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/** Reads what a page refers to, keeping the count and the two lists the panel shows. */
export function assetReader(root: FsDirectoryHandle, isSecret: IsSecret) {
  const included = new Set<string>();
  const missing = new Set<string>();
  let total = 0;
  let count = 0;

  const take = async (fromDir: string, ref: string): Promise<{ path: string; file: File } | null> => {
    const text = ref.trim();
    if (!text || text.startsWith('#') || text.startsWith('data:') || text.startsWith('blob:') || /^(https?:)?\/\//i.test(text)) return null;      // nothing of the folder's
    const path = resolveAsset(fromDir, text, isSecret);
    const file = path ? await readFile(root, path) : null;
    if (!path || !file || file.size > MAX_ASSET_BYTES || total + file.size > MAX_TOTAL_BYTES || count >= MAX_ASSETS) {
      missing.add(text.slice(0, 120));
      return null;
    }
    total += file.size;
    count += 1;
    included.add(path);
    return { path, file };
  };

  return {
    included,
    missing,
    async text(fromDir: string, ref: string): Promise<{ path: string; text: string } | null> {
      const got = await take(fromDir, ref);
      return got ? { path: got.path, text: await got.file.text() } : null;
    },
    async dataUrl(fromDir: string, ref: string): Promise<string | null> {
      const got = await take(fromDir, ref);
      if (!got) return null;
      return `data:${ASSET_TYPES[extensionOf(got.path)]};base64,${base64(new Uint8Array(await got.file.arrayBuffer()))}`;
    },
  };
}

export type AssetReader = ReturnType<typeof assetReader>;

async function replaceEach(text: string, pattern: RegExp, replace: (match: RegExpMatchArray) => Promise<string>): Promise<string> {
  let out = '';
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    out += text.slice(last, match.index) + await replace(match);
    last = match.index + match[0].length;
  }
  return out + text.slice(last);
}

/** A stylesheet with its @imports and url(...)s written in. `fromDir` is the folder of the stylesheet (references are relative to it). */
export async function inlineCss(css: string, fromDir: string, reader: AssetReader, depth = 0): Promise<string> {
  const imported = await replaceEach(css, /@import\s+(?:url\(\s*)?["']?([^"')\s;]+)["']?\s*\)?([^;\n]*);/gi, async (match) => {
    if (depth >= 3) return match[0];
    const sheet = await reader.text(fromDir, match[1]);
    if (!sheet) return match[0];
    const inner = await inlineCss(sheet.text, folderOf(sheet.path), reader, depth + 1);
    return match[2].trim() ? `@media ${match[2].trim()} {\n${inner}\n}` : inner;
  });
  return replaceEach(imported, /url\(\s*(?:"([^"]*)"|'([^']*)'|([^)"'\s]+))\s*\)/gi, async (match) => {
    const data = await reader.dataUrl(fromDir, match[1] ?? match[2] ?? match[3] ?? '');
    return data ? `url("${data}")` : match[0];
  });
}

/** Text about to sit inside a script or style element must not be able to close it. */
export function keepInside(text: string, tag: 'script' | 'style'): string {
  return text.replace(new RegExp(`</(${tag})`, 'gi'), '<\\/$1');
}

export interface FolderPage {
  kind: 'html' | 'svg';
  source: string;
  included: string[];
  missing: string[];
  /** Said to the person when part of the page cannot work here. */
  note: string;
}

const MODULES_NOTE = 'This page loads its code in separate modules, which cannot be run here. A built single-file page can.';

/** One page from the folder with what it pulls in written into it. Needs a browser (DOMParser). */
export async function readPage(root: FsDirectoryHandle, path: string, isSecret: IsSecret): Promise<FolderPage> {
  const file = await readFile(root, path);
  if (!file) throw new Error('That file could not be read. It may have been moved or deleted.');
  if (file.size > MAX_ASSET_BYTES) throw new Error('That page is too large to open here (over 3 MB).');
  const raw = await file.text();
  if (/\.svg$/i.test(path)) return { kind: 'svg', source: raw, included: [], missing: [], note: '' };

  const reader = assetReader(root, isSecret);
  const here = folderOf(path);
  const doc = new DOMParser().parseFromString(raw, 'text/html');
  let note = '';

  for (const style of Array.from(doc.querySelectorAll('style'))) {
    style.textContent = keepInside(await inlineCss(style.textContent ?? '', here, reader), 'style');
  }
  for (const link of Array.from(doc.querySelectorAll('link[rel~="stylesheet" i][href]'))) {
    const sheet = await reader.text(here, link.getAttribute('href')!);
    if (!sheet) continue;
    const style = doc.createElement('style');
    const media = link.getAttribute('media');
    if (media) style.setAttribute('media', media);
    style.textContent = keepInside(await inlineCss(sheet.text, folderOf(sheet.path), reader), 'style');
    link.replaceWith(style);
  }
  const deferred: Element[] = [];
  for (const script of Array.from(doc.querySelectorAll('script'))) {
    const isModule = (script.getAttribute('type') ?? '').toLowerCase() === 'module';
    const src = script.getAttribute('src');
    if (src !== null) {
      const got = await reader.text(here, src);
      if (!got) continue;
      script.removeAttribute('src');
      script.removeAttribute('integrity');
      script.removeAttribute('crossorigin');
      script.textContent = keepInside(got.text, 'script');
      // An inline script ignores defer and would run before the page below it exists, so it is moved to the end (a module waits by itself).
      if (script.hasAttribute('defer') && !isModule) deferred.push(script);
    }
    if (isModule && /(^|[;\s])(import|export)\b[^;'"]*?\bfrom\s*['"]\.{0,2}\/|\bimport\s*\(?\s*['"]\.{0,2}\//m.test(script.textContent ?? '')) note = MODULES_NOTE;
  }
  deferred.forEach((script) => doc.body.appendChild(script));

  for (const el of Array.from(doc.querySelectorAll('[style]'))) {
    const value = el.getAttribute('style')!;
    if (/url\(/i.test(value)) el.setAttribute('style', await inlineCss(value, here, reader));
  }
  const pictures: [string, string][] = [['img', 'src'], ['source', 'src'], ['video', 'poster'], ['input[type="image" i]', 'src'], ['image', 'href'], ['image', 'xlink:href']];
  for (const [selector, attribute] of pictures) {
    for (const el of Array.from(doc.querySelectorAll(selector))) {
      const value = el.getAttribute(attribute);
      if (value === null) continue;
      const data = await reader.dataUrl(here, value);
      if (!data) continue;
      el.setAttribute(attribute, data);
      el.removeAttribute('srcset');
    }
  }

  return { kind: 'html', source: `<!doctype html>${doc.documentElement.outerHTML}`, included: [...reader.included], missing: [...reader.missing], note };
}
