import {
  LOOKS_BINARY, MAX_LIST_FILES, MAX_READ_BYTES, NOT_FOUND, NOT_SHOWN, SKIP_DIRS, fileKind, isReadablePath, listReadableFiles, readFolderImage, readFolderText, type TextFile,
} from './folderFiles.ts';          // with the extension: the test runner loads this file directly, and needs it (the build allows it)
import type { IsSecret } from './localPages.ts';
import type { FsDirectoryHandle } from './localWorkspace';

// Where the file reader (components/FileReader.tsx) gets a folder from. Two places, behind one shape:
//  - the BROWSER's folder, read straight from the person's disk through the handle they gave (live: a file can be checked for a change, and edited);
//  - the SERVER's copy of a folder a runner sent (backend/utils/runner_files.py), for a browser that has no folder access: text files only, read-only, and as fresh as the runner's last send.
// Neither sends anything anywhere new: the server copy is read back from the server that already holds it.

export interface FolderSource {
  kind: 'browser' | 'server';
  /** Whether the folder may be read now. `ask` is true only inside a click (the browser may show its permission prompt). */
  access(ask: boolean): Promise<boolean>;
  list(): Promise<{ files: string[]; more: boolean }>;
  /** One text file; throws an Error whose message is for the person. */
  readText(path: string): Promise<TextFile>;
  /** A picture as a temporary address (the caller revokes it), or null when this folder cannot show it. */
  readImage(path: string): Promise<string | null>;
  /** "size:modified" of the file right now, null when it is gone. Only a folder read from disk has one; without it the reader cannot tell the file changed. */
  stamp?(path: string): Promise<string | null>;
}

export interface BrowserDeps {
  isSecret: IsSecret;
  hasAccess: (handle: FsDirectoryHandle, ask: boolean) => Promise<boolean>;
  stamp: (handle: FsDirectoryHandle, path: string) => Promise<string | null>;
}

export function browserSource(handle: FsDirectoryHandle, deps: BrowserDeps): FolderSource {
  return {
    kind: 'browser',
    access: ask => deps.hasAccess(handle, ask),
    list: () => listReadableFiles(handle, deps.isSecret),
    readText: path => readFolderText(handle, path, deps.isSecret),
    readImage: path => readFolderImage(handle, path, deps.isSecret),
    stamp: path => deps.stamp(handle, path),
  };
}

/** What the server's copy of a folder offers (api.ts): every path in it, and one file's text. A missing file is an Error from `file` with `status` 404. */
export interface ServerFolderClient {
  files(): Promise<string[]>;
  file(path: string): Promise<{ text: string; size: number }>;
}

export function serverSource(client: ServerFolderClient, isSecret: IsSecret): FolderSource {
  return {
    kind: 'server',
    access: async () => true,
    async list() {
      // As the browser's own walk does: not into dependency or build folders, and nothing the reader cannot show.
      const readable = (await client.files()).filter(path => isReadablePath(path, isSecret) && fileKind(path) !== 'other' && fileKind(path) !== 'image' && !path.split('/').slice(0, -1).some(part => SKIP_DIRS.has(part)));
      // The nearest the top first, as the browser's own list is.
      readable.sort((a, b) => a.split('/').length - b.split('/').length || a.localeCompare(b));
      return readable.length > MAX_LIST_FILES ? { files: readable.slice(0, MAX_LIST_FILES), more: true } : { files: readable, more: false };
    },
    async readText(path) {
      if (!isReadablePath(path, isSecret)) throw new Error(NOT_SHOWN);
      let got;
      try {
        got = await client.file(path);
      } catch (error) {
        const status = (error as { status?: number } | null)?.status;
        throw new Error(status === 404 ? NOT_FOUND : error instanceof Error && error.message ? error.message : NOT_FOUND, { cause: error });
      }
      if (got.text.slice(0, 8000).includes('\0')) throw new Error(LOOKS_BINARY);
      const truncated = got.text.length > MAX_READ_BYTES;
      return { text: truncated ? got.text.slice(0, MAX_READ_BYTES) : got.text, truncated, size: got.size };
    },
    // The server's copy holds text files only.
    readImage: async () => null,
  };
}
