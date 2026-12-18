/**
 * The `.sonic/` folder of the person's connected project, read live from the folder their browser already has open (local/src/localWorkspace.ts), for the folder drawer
 * (SonicFolderDrawer.tsx). Sonic writes there through an edit card ("Applied to your folder"), and those files are NOT in SAAPP's own copy of the folder that the drawer's
 * other groups come from, so without this a file Sonic just made never showed.
 *
 * READ ONLY: nothing here writes. Pure (the folder is passed in as a structural type), so it is tested without a browser (projectSonic.test.mjs).
 */

export const PROJECT_SONIC_DIR = '.sonic';
/** Fired on the window after an edit card was applied or undone in the connected folder, so an open drawer reads the folder again. */
export const PROJECT_FILES_CHANGED_EVENT = 'sonic-project-files-changed';

export const MAX_FILES = 80;
export const MAX_DEPTH = 3;
export const MAX_TEXT_BYTES = 200_000;
const SKIPPED_DIRS = new Set(['node_modules', '.git', '__pycache__']);

export interface FileLike {
  kind: 'file';
  name: string;
  getFile(): Promise<{ size: number; lastModified: number; text(): Promise<string> }>;
}
export interface DirLike {
  kind: 'directory';
  name: string;
  values(): AsyncIterable<FileLike | DirLike>;
  getDirectoryHandle(name: string): Promise<DirLike>;
  getFileHandle(name: string): Promise<FileLike>;
}

export interface ProjectSonicFile {
  /** Relative to `.sonic/`, with `/` between folders: `review-checklist.md`, `skills/x.md`. */
  path: string;
  size: number;
  modified: number;
}
export type ProjectSonicListing =
  | { status: 'none' }                                         // no `.sonic` folder in the project
  | { status: 'ok'; files: ProjectSonicFile[]; truncated: boolean };

function isMissing(error: unknown): boolean {
  const name = (error as { name?: string } | null)?.name;
  return name === 'NotFoundError' || name === 'TypeMismatchError';
}

/** Every file under `.sonic/` (at most MAX_FILES, MAX_DEPTH folders deep), sorted by path. A file that looks like a secret is left out of the list. */
export async function listProjectSonic(root: DirLike, isSecret: (lowerName: string) => boolean): Promise<ProjectSonicListing> {
  let top: DirLike;
  try {
    top = await root.getDirectoryHandle(PROJECT_SONIC_DIR);
  } catch (error) {
    if (isMissing(error)) return { status: 'none' };
    throw error;
  }
  const files: ProjectSonicFile[] = [];
  let truncated = false;
  const walk = async (dir: DirLike, prefix: string, depth: number): Promise<void> => {
    for await (const entry of dir.values()) {
      if (files.length >= MAX_FILES) { truncated = true; return; }
      if (entry.kind === 'directory') {
        if (depth < MAX_DEPTH && !SKIPPED_DIRS.has(entry.name)) await walk(entry, `${prefix}${entry.name}/`, depth + 1);
        else truncated = true;
      } else if (!isSecret(entry.name.toLowerCase())) {
        const file = await entry.getFile();
        files.push({ path: `${prefix}${entry.name}`, size: file.size, modified: file.lastModified });
      }
    }
  };
  await walk(top, '', 1);
  files.sort((a, b) => a.path.localeCompare(b.path));
  return { status: 'ok', files, truncated };
}

/** A path from a listing, safe to walk: no empty part, no `.` or `..`, no backslash. */
export function safeParts(path: string): string[] | null {
  if (!path || path.includes('\\')) return null;
  const parts = path.split('/');
  return parts.every(p => p !== '' && p !== '.' && p !== '..') ? parts : null;
}

export type ProjectSonicRead = { ok: true; text: string } | { ok: false; reason: string };

/** The text of one file under `.sonic/`, or why it cannot be shown (gone, too big, not text, looks like a secret). */
export async function readProjectSonicFile(root: DirLike, path: string, isSecret: (lowerName: string) => boolean): Promise<ProjectSonicRead> {
  const parts = safeParts(path);
  if (!parts) return { ok: false, reason: 'That is not a file in the folder.' };
  const name = parts[parts.length - 1];
  if (isSecret(name.toLowerCase())) return { ok: false, reason: 'This file looks like it holds a secret, so it is not shown.' };
  try {
    let dir = await root.getDirectoryHandle(PROJECT_SONIC_DIR);
    for (const part of parts.slice(0, -1)) dir = await dir.getDirectoryHandle(part);
    const file = await (await dir.getFileHandle(name)).getFile();
    if (file.size > MAX_TEXT_BYTES) return { ok: false, reason: `This file is ${Math.round(file.size / 1000).toLocaleString()} KB, too big to show here.` };
    const text = await file.text();
    if (text.includes('\u0000')) return { ok: false, reason: 'This file is not text.' };
    return { ok: true, text };
  } catch (error) {
    if (isMissing(error)) return { ok: false, reason: 'This file is no longer in the folder.' };
    throw error;
  }
}

/** The name a downloaded copy gets: the file's own name. */
export function projectDownloadName(path: string): string {
  const last = path.split('/').pop() || 'file.txt';
  return last.replace(/[^A-Za-z0-9._-]+/g, '_');
}
