// The Sonic Health rows for how Sonic searches the web and spends its steps (2026-12-09): research turns and how many of their rows were confirmed against a page, the web-first line and whether it works,
// why web tools failed, tab lookups, whole-page searches, and the combo that hands steps back for acting. Pure, like sonicHealthLoopTrace.ts: it turns two sets of counter totals (this period and the one
// before) into label / current / previous cells, so the page only renders them and a test can pin the arithmetic. Counts only (backend/utils/self_counters.py), so there is nothing about a person here.

import type { LoopTraceRow, Totals } from './sonicHealthLoopTrace';

const n = (totals: Totals, key: string): number => {
  const value = totals[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
};

const pct = (part: number, whole: number): string => (whole > 0 ? `${Math.round((part / whole) * 100)}%` : '-');
const avg = (sum: number, count: number, digits = 1): string => (count > 0 ? (sum / count).toFixed(digits) : '-');

/** Why a web tool failed: the fixed words of backend/utils/web_failures.py (a test holds the two lists together), in the words a person reads. */
export const WEB_FAIL_REASONS: Array<[string, string]> = [
  ['guard', 'the rule for turns that carry remembered text'],
  ['site_rules', 'a tab or search page, or a robots file'],
  ['not_configured', 'browser not set up'],
  ['search_unavailable', 'search down'],
  ['browser_service', 'browser service'],
  ['not_found', 'page not found'],
  ['refused', 'site refused'],
  ['timeout', 'timed out'],
  ['address', 'bad address'],
  ['not_a_page', 'not a web page'],
  ['page_action', 'page action failed'],
  ['other', 'other'],
];

const failures = (totals: Totals): string => {
  const found = WEB_FAIL_REASONS.map(([key, label]) => [label, n(totals, `web_fail_${key}`)] as const).filter(([, count]) => count > 0).sort((a, b) => b[1] - a[1]);
  const whole = found.reduce((sum, [, count]) => sum + count, 0);
  return whole > 0 ? `${whole}: ${found.map(([label, count]) => `${label} ${count}`).join(' / ')}` : '-';
};

const webFirst = (totals: Totals): string => {
  const nudged = n(totals, 'web_first_nudged');
  return nudged > 0 ? `${nudged} turns; ${pct(n(totals, 'web_first_still_no_tool'), nudged)} still used no web tool` : '-';
};

const researchTurns = (totals: Totals): string => {
  const turns = n(totals, 'research_turns');
  return turns > 0 ? `${turns} turns; wrote a plan in ${pct(n(totals, 'research_planned'), turns)}; ended with no row in ${pct(n(totals, 'research_no_rows'), turns)}` : '-';
};

const researchRows = (totals: Totals): string => {
  const checked = n(totals, 'research_rows_checked');
  const whole = checked + n(totals, 'research_rows_unconfirmed');
  return whole > 0 ? `${pct(checked, whole)} of ${whole} rows` : '-';
};

const researchPages = (totals: Totals): string => avg(n(totals, 'research_pages_opened'), n(totals, 'research_turns'));

const tabs = (totals: Totals): string => {
  const looked = n(totals, 'tabs_looked');
  if (looked <= 0) return '-';
  return `${looked} lookups: answered ${pct(n(totals, 'tabs_answered'), looked)}, links only ${pct(n(totals, 'tabs_links_only'), looked)}, none found ${pct(n(totals, 'tabs_none_found'), looked)}; site refused ${n(totals, 'tabs_site_refused')}`;
};

const pageSearches = (totals: Totals): string => {
  const searches = n(totals, 'reader_find');
  return searches > 0 ? `${searches} searches; ${pct(n(totals, 'reader_find_none'), searches)} found nothing` : '-';
};

const comboTurns = (totals: Totals): string => {
  const turns = n(totals, 'combo_turns');
  return turns > 0 ? `${turns} turns; ${avg(n(totals, 'combo_hits'), turns)} landed actions and ${avg(n(totals, 'combo_steps_granted'), turns)} steps handed back each` : '-';
};

const comboLimits = (totals: Totals): string => {
  const turns = n(totals, 'combo_turns');
  return turns > 0 ? `at the ceiling in ${pct(n(totals, 'combo_ceiling_hit'), turns)}; a chain of 3 or more in ${pct(n(totals, 'combo_long'), turns)}` : '-';
};

const comboRanOut = (totals: Totals): string => {
  const turns = n(totals, 'combo_turns');
  const ranOut = n(totals, 'combo_limit_turns');
  return turns > 0 ? `${pct(ranOut, turns)} ran out of steps; ${pct(n(totals, 'combo_limit_alive'), ranOut)} of those were mid-chain` : '-';
};

const comboFailures = (totals: Totals): string => {
  const turns = n(totals, 'combo_turns');
  return turns > 0 ? `${avg(n(totals, 'combo_failed_checks'), turns, 2)} failed checks and ${avg(n(totals, 'combo_drops'), turns, 2)} dropped chains per turn` : '-';
};

const reviews = (totals: Totals): string => {
  const runs = n(totals, 'review_runs');
  return runs > 0 ? `${runs} readings; ${pct(n(totals, 'review_blocked'), runs)} found something blocking` : '-';
};

const letterOffers = (totals: Totals): string => {
  const asked = n(totals, 'letter_capture_asked');
  const shown = n(totals, 'letter_shown');
  if (asked <= 0 && shown <= 0) return '-';
  return `asked for ${shown} (sealed ${pct(n(totals, 'letter_applied'), shown)}); Sonic offered ${n(totals, 'letter_capture_proposed')} of ${asked} looks (${pct(n(totals, 'letter_approved'), n(totals, 'letter_capture_proposed'))} approved, ${n(totals, 'letter_capture_refused')} refused by the checks)`;
};

const letterOutcomes = (totals: Totals): string => {
  const delivered = n(totals, 'letter_delivered');
  const answered = n(totals, 'letter_held') + n(totals, 'letter_missed') + n(totals, 'letter_unsure');
  if (delivered <= 0 && answered <= 0) return '-';
  return `${delivered} opened (${n(totals, 'letter_expired')} expired unopened); of ${answered} guesses answered, held up ${pct(n(totals, 'letter_held'), answered)}, didn't ${pct(n(totals, 'letter_missed'), answered)}, not sure ${pct(n(totals, 'letter_unsure'), answered)}`;
};

/** The rows, in the order they are shown. `current` and `previous` are the totals for this period and the one before. */
export function webRows(current: Totals, previous: Totals): LoopTraceRow[] {
  const both = (label: string, id: string, note: string, cell: (totals: Totals) => string): LoopTraceRow => ({ id, label, current: cell(current), previous: cell(previous), note });
  return [
    both('Web-only turns told to search first (before that line, 14 of 66 such turns used no tool)', 'web-first', 'turns / share', webFirst),
    both('Turns marked Research', 'research-turns', 'turns / share', researchTurns),
    both('Research rows confirmed against a page the turn opened (the page says it, not that it meets the request)', 'research-rows', 'share of rows', researchRows),
    both('Pages opened per research turn', 'research-pages', 'pages', researchPages),
    both('Why web tools failed', 'web-fails', 'count / reasons', failures),
    both('Tab lookups', 'tabs', 'outcomes', tabs),
    both('Whole-page searches (read_url with a word to find)', 'page-searches', 'searches / share', pageSearches),
    both('Turns that earned steps back for acting', 'combo-turns', 'turns / per turn', comboTurns),
    both('... how often they hit the refund ceiling or chained 3 or more', 'combo-limits', 'share of those turns', comboLimits),
    both('... and ran out of steps anyway', 'combo-ran-out', 'share', comboRanOut),
    both('... failed checks met and chains dropped', 'combo-failures', 'per turn', comboFailures),
    both('Second readings of an applied edit', 'reviews', 'readings / share', reviews),
    both('Letters to later: asked for, and offered by Sonic', 'letter-offers', 'counts / shares', letterOffers),
    both("Letters opened, and how Sonic's guesses fared (by the person's tap)", 'letter-outcomes', 'counts / shares', letterOutcomes),
  ];
}
