import { fileKind } from './folderFiles.ts';          // with the extension: the test runner loads this file directly, and needs it (the build allows it)
import { toLf, writeBlockReason, type EditProposal } from './localEditsCore.ts';

// Saving a file from the file pane (components/FileReader.tsx). It is not a second way to write to the person's disk: it makes an edit proposal like the ones Sonic makes and hands it to the same
// apply as theirs (hooks/useLocalWorkspace.ts applyEdits), so it gets the same write-block rules, the same check that the file on disk is still what was opened (a changed file is refused, never overwritten),
// the same all-or-nothing write, the same Undo, and the folder's copy on the server is refreshed the same way.

/** Whether the pane offers Edit for this file, and if not why (words for the person, or null when it is not worth saying). */
export function editBlock(path: string, file: { text: string; truncated: boolean }, canWrite: boolean): { allowed: true } | { allowed: false; why: string | null } {
  if (!canWrite) return { allowed: false, why: null };
  const kind = fileKind(path);
  if (kind !== 'markdown' && kind !== 'code' && kind !== 'text') return { allowed: false, why: null };
  if (file.truncated) return { allowed: false, why: 'This file is too long to edit here: only the start of it is shown.' };
  if (file.text === '') return { allowed: false, why: null };
  const blocked = writeBlockReason(path);
  if (blocked) return { allowed: false, why: `This file cannot be edited here (${blocked}).` };
  return { allowed: true };
}

/** The text as the editing box holds it: line endings as the browser's text box gives them back (always \n), so an untouched file is not "changed" just for having \r\n. */
export function boxText(text: string): string {
  return toLf(text).text;
}

/** One whole-file replacement of `before` (the text as it was read) by `after`. The apply checks `before` is still what is on disk, and keeps the file's own line endings. */
export function paneEditProposal(path: string, before: string, after: string, folder: string, id: string): EditProposal {
  const name = path.slice(path.lastIndexOf('/') + 1);
  return {
    proposal_id: id,
    summary: `Edited ${name} in the file pane`,
    folder,
    files: [],
    edits: [{ type: 'replace', path, old_string: before, new_string: after }],
  };
}

/** What a failed save says to the person. The one that matters: the file changed on disk after it was opened, so their text was not written over it. */
export function saveFailure(errors: readonly string[]): string {
  const text = errors.join(' ');
  if (/no longer in the file|matches more than one place/i.test(text)) {
    return 'This file changed on disk after you opened it, so your edit was not saved (nothing was overwritten). Copy your text if you want to keep it, then load the new version.';
  }
  return text || 'The file could not be saved.';
}
