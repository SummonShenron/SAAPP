import { isReadablePath } from './folderFiles.ts';          // with the extension: the test runner loads this file directly, and needs it (the build allows it)
import type { IsSecret } from './localPages.ts';

// Which words in one of Sonic's replies are a file of the person's connected folder, so they become a link that opens it in the file pane (components/FileReader.tsx).
//
// A word is a file only if it IS one: it is looked up in the folder's own list of files (hooks/useFolderFileIndex.ts), never guessed from how it looks, so `Node.js`, `e.g.` and a path Sonic made up stay plain code. Sonic
// often says just `guide.md` for `docs/guide.md`: that is the file when only one file in the folder has that name, and nothing when two do (a wrong guess would open the wrong document).

export interface FileIndex {
  /** The folder's path this text means, or null when it is not exactly one readable file of the folder. */
  find: (text: string) => string | null;
}

/** What the text would be as a path: without decoration (a ./ in front, a :12 or :12-40 line suffix), or null when it cannot be one at all. */
export function pathText(text: string): string | null {
  let value = text.trim();
  if (!value || value.length > 300 || /\s/.test(value)) return null;
  value = value.replace(/^(\.\/)+/, '').replace(/:\d+(?:-\d+)?$/, '');
  if (!value || value.startsWith('/') || value.includes('\\') || /^[a-z][a-z0-9+.-]*:/i.test(value)) return null;      // absolute, Windows, or a scheme: not inside the folder
  return value;
}

/** A link's address as a path, or what it was when it is not valid to decode (a link such as notes/50%off.md): a reply must never fail to draw because of how a link is written. */
export function decodeLink(href: string): string {
  try { return decodeURI(href); } catch { return href; }
}

/** `partial`: the list is only the start of a bigger folder (it was cut at its limit), so another file with the same name may exist unseen. Then only an exact path is a file; a bare name or a difference of case,
 *  which are decided by there being exactly one such file, are not (a wrong guess would open the wrong document). */
export function makeFileIndex(paths: readonly string[], isSecret: IsSecret, partial = false): FileIndex {
  const readable = paths.filter(path => isReadablePath(path, isSecret));
  const exact = new Set(readable);
  const lower = new Map<string, string[]>();
  const byEnding = new Map<string, string[]>();
  for (const path of readable) {
    const key = path.toLowerCase();
    lower.set(key, [...(lower.get(key) ?? []), path]);
    const parts = key.split('/');
    for (let i = 1; i < parts.length; i += 1) {
      const ending = parts.slice(i).join('/');
      byEnding.set(ending, [...(byEnding.get(ending) ?? []), path]);
    }
  }
  return {
    find(text) {
      const value = pathText(text);
      if (!value) return null;
      if (exact.has(value)) return value;
      if (partial) return null;
      const same = lower.get(value.toLowerCase());
      if (same) return same.length === 1 ? same[0] : null;
      const ends = byEnding.get(value.toLowerCase());
      return ends && ends.length === 1 ? ends[0] : null;
    },
  };
}
