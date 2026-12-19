/** What the GitHub notices strip shows (backend/utils/github_watch.py sends it). Pure. */
export interface GithubNotice { id: string; kind: string; repo: string; title: string; detail: string; url: string; ask: string; updated_at: string; can_investigate: boolean }

export const NOTICE_POLL_MS = 60_000;
export const NOTICES_SHOWN = 3;

const text = (value: unknown): string => (typeof value === 'string' ? value : '');

/** The notices in a reply from the server: anything without an id and a title is left out, and a link that does not go to GitHub is dropped. */
export function noticesOf(response: unknown): GithubNotice[] {
  const rows = (response as { notices?: unknown } | null)?.notices;
  if (!Array.isArray(rows)) return [];
  return rows.flatMap((row: unknown) => {
    const n = (row ?? {}) as Record<string, unknown>;
    if (!text(n.id) || !text(n.title)) return [];
    const url = text(n.url);
    return [{
      id: text(n.id), kind: text(n.kind), repo: text(n.repo), title: text(n.title), detail: text(n.detail),
      url: url.startsWith('https://github.com/') ? url : '', ask: text(n.ask), updated_at: text(n.updated_at), can_investigate: n.can_investigate === true,
    }];
  });
}

/** The rows on screen and how many are folded away. */
export function visibleNotices(notices: GithubNotice[], expanded: boolean): { rows: GithubNotice[]; more: number } {
  const rows = expanded ? notices : notices.slice(0, NOTICES_SHOWN);
  return { rows, more: notices.length - rows.length };
}

/** A request added to the message box: after whatever is already typed there, never over it. */
export const addToDraft = (typed: string, added: string): string => (typed.trim() ? `${typed}\n\n${added}` : added);

/** A pull request Sonic is watching for the person (backend/utils/pr_watches.py listing), with the id its Stop button uses. */
export interface WatchedPr { id: string; repo: string; number: number }

/** The watched pull requests in a reply from the server: anything without an id, a repository and a whole positive number is left out. */
export function watchesOf(response: unknown): WatchedPr[] {
  const rows = (response as { watches?: unknown } | null)?.watches;
  if (!Array.isArray(rows)) return [];
  return rows.flatMap((row: unknown) => {
    const w = (row ?? {}) as Record<string, unknown>;
    const number = w.number;
    if (!text(w.id) || !text(w.repo) || typeof number !== 'number' || !Number.isInteger(number) || number < 1) return [];
    return [{ id: text(w.id), repo: text(w.repo), number }];
  });
}

export const INVESTIGATE_FAILED = 'I could not start that just now. Try again, or use Ask Sonic.';

/** What the Investigate button gets back: the request to send, or the reason it was not started (always some words to show). */
export function investigationOf(response: unknown): { ask: string } | { reason: string } {
  const r = (response ?? {}) as Record<string, unknown>;
  if (r.ok === true && text(r.ask).trim()) return { ask: text(r.ask) };
  return { reason: text(r.reason).trim() || INVESTIGATE_FAILED };
}

/** The words the "Review with Sonic" button sends (the chat sends them at once). It names the repository the way the other notice requests do, and says "full review ... with Sonic" so the server routes it to the
 * file-by-file review (backend/utils/pr_questions.py asks_deep_review) and not to the one-shot overview. '' for a repository or number that is not whole: no button then. */
export function reviewRequestOf(repo: string, number: unknown): string {
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo) || typeof number !== 'number' || !Number.isInteger(number) || number < 1) return '';
  return `In the repo \`${repo}\`, review pull request #${number} with Sonic: a full review, file by file.`;
}

/** The pull request a notice is about, read from its GitHub link (a failed run's link is not one): its number, or null. */
export function pullNumberOf(url: string): number | null {
  const match = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/(\d+)(?:[/?#].*)?$/.exec(url);
  const number = match ? Number(match[1]) : 0;
  return Number.isSafeInteger(number) && number > 0 ? number : null;
}
