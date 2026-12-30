/** The words and the download for Sonic's curiosity.md (backend/utils/curiosity_file.py), kept apart from the view so they can be tested. */

export interface CuriosityLine {
  number: number;
  text: string;
  origin: string;
  at: string;
  status: 'open' | 'stale' | 'answered' | 'dropped';
  answer: string;
  answered_in: string;
  answered_at: string;
  shared: boolean;
  chosen: boolean;
}

export interface CuriosityPage { available: boolean; share_chat: boolean; lines: CuriosityLine[] }

const WHERE: Record<string, string> = {
  channel: 'the shared channel',
  sonnet_checkins: 'a check-in with Home Sonnet',
  muse_checkins: 'a check-in with Muse',
  chat: 'a chat with you',
};

export const whereWords = (origin: string): string => WHERE[origin] ?? 'a conversation';

const day = (at: string): string => at.slice(0, 10);

export function stateWords(line: CuriosityLine): string {
  if (line.status === 'answered') return `Answered ${day(line.answered_at)} in ${whereWords(line.answered_in)}`;
  if (line.status === 'dropped') return 'Sonic let it go';
  if (line.status === 'stale') return 'Untouched for two weeks, so Sonic no longer sees it';
  return 'Open';
}

export const answerWords = (line: CuriosityLine): string =>
  line.status !== 'answered' ? '' : line.answer || 'The answer went with a conversation you deleted.';

/** How many lines the one setting decides: ones from chats that have no switch of their own. */
export const followsSetting = (lines: CuriosityLine[]): number => lines.filter(line => line.origin === 'chat' && !line.chosen).length;

export const fromChats = (lines: CuriosityLine[]): number => lines.filter(line => line.origin === 'chat').length;

// an answer belongs to the words it was given to, so an answered line is not reworded
export const canReword = (line: CuriosityLine): boolean => line.status !== 'answered';

export function settingNote(page: CuriosityPage): string {
  if (!fromChats(page.lines)) return 'No question from your chats yet. This will apply to any Sonic notes.';
  const count = followsSetting(page.lines);
  return `${count} question${count === 1 ? '' : 's'} from your chats follow${count === 1 ? 's' : ''} this; the rest you have switched yourself.`;
}

export function toMarkdown(page: CuriosityPage): string {
  const rows = page.lines.map(line => {
    const head = `- [${line.status === 'open' || line.status === 'stale' ? ' ' : 'x'}] ${line.number}. ${line.text} (noted ${day(line.at)} in ${whereWords(line.origin)}; ${line.status === 'answered' ? `answered ${day(line.answered_at)} in ${whereWords(line.answered_in)}` : stateWords(line)})`;
    const answer = answerWords(line);
    return answer ? `${head}\n      ${answer}` : head;
  });
  return `# Curiosity\n\n${rows.join('\n')}\n`;
}
