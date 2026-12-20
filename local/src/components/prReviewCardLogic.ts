/**
 * The logic of the pull request review card (components/PrReviewCard.tsx): one card per finished review (backend/services/pr_review_service.py), drawn from the `pr_review_card` event
 * (backend/utils/pr_review.py card_data). Pure, so it can be tested without a page. The server has already checked each finding's quote against the code; this only refuses what could not be drawn.
 */
export type ReviewSeverity = 'blocking' | 'should_fix' | 'note';

export interface ReviewFinding {
  /** Stable for the same code in the same repository: what a Dismiss is remembered by. */
  id: string;
  file: string;
  line: number;
  severity: ReviewSeverity;
  claim: string;
  why: string;
  quote: string;
  /** Other places the same problem was reported ("file:line"). */
  also: string[];
  /** The message the Fix this button sends: an ordinary edit request. */
  fix: string;
}

export interface PrReviewCardData {
  review_id: string;
  /** "pr": a pull request review (`number` is its number, `head` its commit); "working": the person's uncommitted changes (`number` is null, `head` is the branch they were compared with). */
  kind: 'pr' | 'working';
  repo: string;
  number: number | null;
  title: string;
  head: string;
  model: 'Haiku' | 'Sonnet';
  strong: boolean;
  cost: number | null;
  partial: boolean;
  reviewed: number;
  skipped: number;
  /** Findings left out because the person dismissed them in an earlier review. */
  hidden: number;
  /** Findings dropped because their quote was not in the code. */
  dropped: number;
  notes: string[];
  findings: ReviewFinding[];
}

export const MAX_FINDINGS_DRAWN = 12;
const SEVERITIES: ReviewSeverity[] = ['blocking', 'should_fix', 'note'];
const ID = /^[0-9a-f]{16}$/;

const text = (value: unknown): string => (typeof value === 'string' ? value.trim() : '');
const count = (value: unknown): number => (typeof value === 'number' && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0);
const strings = (value: unknown, most: number): string[] => (Array.isArray(value) ? value.filter((x): x is string => typeof x === 'string' && !!x.trim()).slice(0, most) : []);

/** The card from a `pr_review_card` event, or null when it cannot be drawn (no review id, repository or pull request number). A finding that cannot be drawn is left out; the rest are kept, worst first. */
export function parseReviewCard(payload: unknown): PrReviewCardData | null {
  if (!payload || typeof payload !== 'object') return null;
  const raw = payload as Record<string, unknown>;
  const reviewId = text(raw.review_id);
  const repo = text(raw.repo);
  const kind = raw.kind === 'working' ? 'working' : 'pr';
  const number = typeof raw.number === 'number' && Number.isInteger(raw.number) && raw.number > 0 ? raw.number : 0;
  if (!reviewId || !repo.includes('/') || (kind === 'pr' && !number)) return null;
  const findings: ReviewFinding[] = [];
  for (const item of Array.isArray(raw.findings) ? raw.findings : []) {
    if (!item || typeof item !== 'object') continue;
    const f = item as Record<string, unknown>;
    const id = text(f.id);
    const line = typeof f.line === 'number' && Number.isInteger(f.line) && f.line > 0 ? f.line : 0;
    if (!ID.test(id) || !text(f.file) || !line || !text(f.claim) || !text(f.fix)) continue;
    findings.push({
      id,
      file: text(f.file),
      line,
      severity: SEVERITIES.includes(f.severity as ReviewSeverity) ? (f.severity as ReviewSeverity) : 'note',
      claim: text(f.claim),
      why: text(f.why),
      quote: typeof f.quote === 'string' ? f.quote.trim() : '',
      also: strings(f.also, 3),
      fix: text(f.fix),
    });
    if (findings.length >= MAX_FINDINGS_DRAWN) break;
  }
  findings.sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity));
  return {
    review_id: reviewId,
    kind,
    repo,
    number: kind === 'working' ? null : number,
    title: text(raw.title),
    head: text(raw.head),
    model: raw.model === 'Sonnet' ? 'Sonnet' : 'Haiku',
    strong: raw.strong === true,
    cost: typeof raw.cost === 'number' && Number.isFinite(raw.cost) && raw.cost >= 0 ? raw.cost : null,
    partial: raw.partial === true,
    reviewed: count(raw.reviewed),
    skipped: count(raw.skipped),
    hidden: count(raw.hidden),
    dropped: count(raw.dropped),
    notes: strings(raw.notes, 3),
    findings,
  };
}

/** A card replaced by a newer one of the same review (the same pull request at the same commit), else added. */
export function withReviewCard(cards: PrReviewCardData[] | undefined, card: PrReviewCardData): PrReviewCardData[] {
  const rest = (cards ?? []).filter(existing => existing.review_id !== card.review_id);
  return [...rest, card];
}

export function severityLabel(severity: ReviewSeverity): string {
  return severity === 'blocking' ? 'Blocking' : severity === 'should_fix' ? 'Should fix' : 'Note';
}

/** What the review was of, in a few words: "owner/repo #7" or "owner/repo, working changes on main". */
export function reviewName(card: PrReviewCardData): string {
  return card.kind === 'working' ? `${card.repo}, working changes${card.head ? ` on ${card.head}` : ''}` : `${card.repo} #${card.number}`;
}

/** The card's heading. */
export function heading(card: PrReviewCardData): string {
  const what = card.kind === 'working' ? `Review of your working changes${card.head ? ` on ${card.head}` : ''}` : `Review of #${card.number}`;
  return card.kind === 'pr' && card.title ? `${what}: ${card.title}` : what;
}

/** What the review cost, in dollars and cents ("under $0.01" for less than that), or '' when the server had no price. */
export function costText(cost: number | null): string {
  if (cost === null) return '';
  return cost < 0.005 ? 'under $0.01' : `$${(Math.round(cost * 100) / 100).toFixed(2)}`;
}

/** The card's one-line summary: how many findings are showing, how many files were read, which model, what it cost. */
export function summaryText(card: PrReviewCardData, shown: number): string {
  const parts = [
    shown === 1 ? '1 finding' : `${shown} findings`,
    card.reviewed === 1 ? '1 file read' : `${card.reviewed} files read`,
    card.strong ? `${card.model} (stronger review)` : card.model,
  ];
  const cost = costText(card.cost);
  if (cost) parts.push(cost);
  return parts.join(' · ');
}

/** Lines under the summary for what the person should know the review did not do. */
export function caveats(card: PrReviewCardData): string[] {
  const lines: string[] = [];
  if (card.partial) lines.push('The review stopped at its budget, so some files were not read.');
  if (card.skipped > 0) lines.push(card.skipped === 1 ? '1 changed file was not reviewed.' : `${card.skipped} changed files were not reviewed.`);
  if (card.hidden > 0) lines.push(card.hidden === 1 ? '1 finding you dismissed earlier is not shown.' : `${card.hidden} findings you dismissed earlier are not shown.`);
  if (card.dropped > 0) lines.push(card.dropped === 1 ? '1 more was dropped because its quote was not in the code.' : `${card.dropped} more were dropped because their quote was not in the code.`);
  return lines;
}

/** The text the Copy button puts on the clipboard: plain, ready to paste into a pull request comment. */
export function copyText(card: PrReviewCardData, finding: ReviewFinding): string {
  const lines = [`[${severityLabel(finding.severity)}] ${finding.file}:${finding.line} (${reviewName(card)})`, finding.claim];
  if (finding.quote) lines.push('', 'Code:', finding.quote);
  if (finding.why) lines.push('', `How it fails: ${finding.why}`);
  return lines.join('\n');
}

/** The body of POST /api/pr-review/dismiss. */
export function dismissBody(card: PrReviewCardData, finding: ReviewFinding, undo: boolean): { repo: string; finding_id: string; undo: boolean } {
  return { repo: card.repo, finding_id: finding.id, undo };
}

/** Findings still showing: those not dismissed in this card. */
export function showing(card: PrReviewCardData, dismissed: ReadonlySet<string>): ReviewFinding[] {
  return card.findings.filter(finding => !dismissed.has(finding.id));
}

/** The message the card's "Post to GitHub" button sends: an ordinary request, so Sonic calls post_pr_review (which reads the saved findings and shows its own approval card). Only a review of a pull request can be
 *  posted, and only while it has a finding the person has not dismissed here; null otherwise. The number and repository are the server's, from the card. */
export function postMessage(card: PrReviewCardData, dismissed: ReadonlySet<string>): string | null {
  if (card.kind !== 'pr' || card.number === null) return null;
  if (!card.findings.some(finding => !dismissed.has(finding.id))) return null;
  // The commit names THIS card's review: a newer review of the same pull request replaces the saved one, and Sonic passes the commit so the older card cannot post the newer review's findings.
  const commit = /^[0-9a-f]{7,40}$/i.test(card.head) ? ` (commit ${card.head})` : '';
  return `Post the findings of your review of pull request #${card.number} in ${card.repo}${commit} to GitHub as a review.`;
}
