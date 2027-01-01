import type { WriteUp, WriteUpsResponse } from '../api';

const WHY: Record<string, string> = {
  nothing_said: 'there was nothing new to go on',
  nothing_worth_it: 'nothing seemed worth a write-up',
  refused_pick: 'the topic it chose broke one of its rules',
  not_enough_found: 'too little was found',
  not_supported: 'the pages did not back up enough of it',
  called_off: 'something changed while it was working, so nothing was kept',
};

/** What came of the last look, in words; '' when it has never looked. */
export function lastLookLine(look: WriteUpsResponse['last_look'], day: (iso: string) => string): string {
  if (!look) return '';
  if (look.outcome === 'written') return `Last looked ${day(look.at)}: wrote "${look.title}".`;
  if (look.outcome === 'failed') return `Last looked ${day(look.at)}: something went wrong. It tries again another day.`;
  const why = WHY[look.reason] ?? 'nothing came of it';
  return `Last looked ${day(look.at)}: ${look.title ? `considered "${look.title}", but ${why}` : why}.`;
}

const SKIPPED: Record<string, string> = {
  resting: 'the last two write-ups have not been opened, so it is resting for a week',
  week_full: 'it has written as many as it may this week',
  quiet: 'it is holding back for now',
  nothing_new: 'you have not written anything new',
  no_budget: 'there is not enough budget left for it',
  offers_off: 'offers are switched off in your profile',
};

/** Why no look has been taken since the last one; '' when there is nothing to say. */
export function skippedLine(skipped: WriteUpsResponse['skipped'], day: (iso: string) => string): string {
  const why = skipped ? SKIPPED[skipped.reason] : undefined;
  return why && skipped ? `Did not look ${day(skipped.at)}: ${why}.` : '';
}

/** What goes before the quote: only words they typed are called something they said. */
export const quoteLabel = (doc: Pick<WriteUp, 'source'>): string => doc.source === 'said' ? 'You said' : 'From your saved plans and goals';

/** The write-up as a Markdown file, with its sources numbered at the end. */
export function writeUpMarkdown(doc: WriteUp): string {
  const sources: { url: string; title: string }[] = [];
  const points = doc.points.map(point => {
    const marks = point.sources.map(source => {
      let at = sources.findIndex(one => one.url === source.url);
      if (at < 0) at = sources.push(source) - 1;
      return `[${at + 1}]`;
    });
    return `- ${point.text} ${marks.join('')}`;
  });
  return [
    `# ${doc.title}`, '', `${quoteLabel(doc)}: "${doc.quote}"`, '', ...points, '',
    ...(doc.next_step ? [`Next step, if you want one: ${doc.next_step}`, ''] : []),
    '## Sources', '', ...sources.map((source, i) => `${i + 1}. [${source.title.replace(/[[\]]/g, '')}](${source.url})`), '',
  ].join('\n');
}
