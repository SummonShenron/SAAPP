/**
 * The logic of Sonic's own folder on the page (backend/utils/sonic_folder.py): reading the `memory_proposal` event (a change to memory.md Sonic proposes), whether the person's edit-approval setting
 * applies it without a click, saving and undoing it, and what the folder panel's editor may do. Pure (the save is passed in), so it is tested without a page.
 */
import { decideAutoApply, type ApprovalLevel, type AutoDecision } from '../editApproval.ts';
import type { EditProposal, EditProposalFile } from '../localEditsCore.ts';

export const MEMORY_PATH = '.sonic/memory.md';
/** Where a notes file's card says it is: `.sonic/notes/<name>` (backend/utils/sonic_folder.py TOPICS_PATH). */
export const NOTES_PATH = '.sonic/notes/';
/** Fired on the window after memory.md is saved from a card, so an open folder panel can read it again. */
export const MEMORY_SAVED_EVENT = 'sonic-memory-saved';

export interface MemoryProposal {
  proposal_id: string;
  summary: string;
  folder: string;
  files: EditProposalFile[];
  /** The notes file the change is to (`guitar.md`), or '' for memory.md. */
  file: string;
  /** The revision of the file the change was made from: the server refuses the save when the file has moved on. */
  base_rev: number;
  before: string;
  after: string;
  /** Why it must wait for a press whatever the setting ("" when it need not): the server says so after Sonic read text written by someone else. */
  must_ask: string;
  /** The turn is waiting for Save or Decline (the server's `awaiting_decision`). */
  awaiting?: boolean;
  /** Offered after a reply had been written (the server's `after_reply`): the card goes under that reply. */
  afterReply?: boolean;
  /** Set by this page from the edit-approval setting. */
  auto?: boolean;
  autoSkipReason?: string;
}

/** The proposal from a `memory_proposal` event, or null when it cannot be drawn or saved (no id, no diff, no text, no revision, or a file that is neither memory.md nor the notes file `file` names). */
export function parseMemoryProposal(payload: unknown): MemoryProposal | null {
  if (!payload || typeof payload !== 'object') return null;
  const raw = payload as Record<string, unknown>;
  const id = typeof raw.proposal_id === 'string' ? raw.proposal_id : '';
  const files = Array.isArray(raw.files) ? (raw.files as EditProposalFile[]) : [];
  const rev = typeof raw.base_rev === 'number' && Number.isInteger(raw.base_rev) && raw.base_rev >= 0 ? raw.base_rev : null;
  if (!id || rev === null || typeof raw.before !== 'string' || typeof raw.after !== 'string') return null;
  const file = typeof raw.file === 'string' ? raw.file : '';
  if (files.length !== 1 || typeof files[0]?.diff !== 'string') return null;
  if (files[0].path !== (file ? NOTES_PATH + file : MEMORY_PATH)) return null;          // the diff must be of the file the save will go to
  if (file.includes('/') || file.includes('\\')) return null;
  return {
    proposal_id: id,
    summary: typeof raw.summary === 'string' ? raw.summary : '',
    folder: typeof raw.folder === 'string' ? raw.folder : '',
    files,
    file,
    base_rev: rev,
    before: raw.before,
    after: raw.after,
    must_ask: typeof raw.must_ask === 'string' ? raw.must_ask : '',
    awaiting: raw.awaiting_decision === true,
    afterReply: raw.after_reply === true,
  };
}

/** The shape the diff card draws (components/LocalEditCard.tsx). It carries no folder edits: nothing is written to the connected folder. */
export function asEditProposal(proposal: MemoryProposal): EditProposal {
  return {
    proposal_id: proposal.proposal_id,
    summary: proposal.summary,
    folder: proposal.folder,
    files: proposal.files,
    edits: [],
    awaiting: proposal.awaiting,
    auto: proposal.auto,
    autoSkipReason: proposal.autoSkipReason,
  };
}

/** Whether this change is saved without a click: the same setting and limits as a change to the connected folder (memory.md is inside .sonic/), except that `must_ask` always waits. */
export function decideMemoryAuto(level: ApprovalLevel, proposal: MemoryProposal, recent: number[], now: number): AutoDecision {
  if (proposal.must_ask) return { auto: false, reason: proposal.must_ask };
  return decideAutoApply(level, asEditProposal(proposal), recent, now);
}

/** A reply's proposals with one more; the same one arriving twice replaces itself. */
export function withMemoryProposal(existing: MemoryProposal[] | undefined, proposal: MemoryProposal): MemoryProposal[] {
  return [...(existing ?? []).filter(p => p.proposal_id !== proposal.proposal_id), proposal];
}

/** Saves memory.md, or the notes file `file` ('' for memory.md; text '' on a notes file removes it, which is how Undo of a new file works). */
export type SaveMemory = (text: string, baseRev: number, source: 'card' | 'undo' | 'editor', file: string) => Promise<{ text: string; rev: number }>;

/** The words on a card, by the file it is about. */
export function memoryCardWording(file: string) {
  const name = file ? `notes/${file}` : 'memory.md';
  return {
    applied: `Saved to ${name}.`, autoApplied: `Saved to ${name} automatically (your edit-approval setting).`, undone: `Undone. ${name} is as it was before.`,
    declined: `Declined. ${name} was not changed.`, apply: `Save to ${name}`,
  };
}

const reason = (error: unknown): string => (error instanceof Error ? error.message : String(error));

/**
 * Apply and Undo for the diff cards. Apply saves exactly what the card showed over the revision it was made from; Undo puts back what was there, over the revision Apply made, so neither can
 * overwrite a change made in between. `saved` is called after each save that worked.
 */
export function memoryCardActions(save: SaveMemory, saved: () => void = () => {}) {
  const applied = new Map<string, { rev: number; before: string; file: string }>();
  return {
    async apply(proposal: MemoryProposal): Promise<{ ok: true; filesChanged: number } | { ok: false; errors: string[] }> {
      try {
        const result = await save(proposal.after, proposal.base_rev, 'card', proposal.file);
        applied.set(proposal.proposal_id, { rev: result.rev, before: proposal.before, file: proposal.file });
        saved();
        return { ok: true, filesChanged: 1 };
      } catch (error) {
        return { ok: false, errors: [reason(error)] };
      }
    },
    async undo(proposalId: string): Promise<{ ok: true; filesRestored: number } | { ok: false; errors: string[] }> {
      const done = applied.get(proposalId);
      if (!done) return { ok: false, errors: ['This page no longer knows what was there before. Edit the file from the folder icon up top.'] };
      try {
        await save(done.before, done.rev, 'undo', done.file);
        applied.delete(proposalId);
        saved();
        return { ok: true, filesRestored: 1 };
      } catch (error) {
        return { ok: false, errors: [reason(error)] };
      }
    },
  };
}

/** What the folder panel's editor shows about the text in it. */
export function editorState(draft: string, saved: string, limit: number, saving: boolean): { dirty: boolean; tooLong: boolean; canSave: boolean } {
  const dirty = draft !== saved;
  const tooLong = limit > 0 && draft.trim().length > limit;
  return { dirty, tooLong, canSave: dirty && !tooLong && !saving };
}

/**
 * The panel's editor when memory.md has been read again: text they have not saved is never replaced (their draft stays, still against the revision it started from, so saving it is refused rather
 * than silently overwriting), and an untouched editor takes the new text.
 */
export function afterReload(
  editor: { draft: string; saved: string; rev: number }, next: { text: string; rev: number },
): { draft: string; saved: string; rev: number; changedUnderneath: boolean } {
  if (editor.draft !== editor.saved) return { ...editor, changedUnderneath: next.rev !== editor.rev };
  return { draft: next.text, saved: next.text, rev: next.rev, changedUnderneath: false };
}

/** The name a saved tab is downloaded under: its own file name, made safe for any system (letters, digits, `_ . -`), always ending .txt. */
export function tabDownloadName(title: string): string {
  const stem = String(title || '').replace(/\.txt$/i, '').replace(/[^A-Za-z0-9_.-]+/g, '_').replace(/^[._-]+/, '').slice(0, 60);
  return `${stem || 'practice_tab'}.txt`;
}
