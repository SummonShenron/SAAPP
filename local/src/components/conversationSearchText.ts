/** The pieces of a search-result line, split so the first place the query appears (any case) can be marked. Pure; the line is shown as text, never as HTML. */
export interface SnippetPart {
  text: string;
  hit: boolean;
}

export function highlightParts(snippet: string, query: string): SnippetPart[] {
  const line = snippet || "";
  const needle = (query || "").trim().toLowerCase();
  if (!needle) return line ? [{ text: line, hit: false }] : [];
  const at = line.toLowerCase().indexOf(needle);
  if (at < 0) return line ? [{ text: line, hit: false }] : [];
  const parts: SnippetPart[] = [];
  if (at > 0) parts.push({ text: line.slice(0, at), hit: false });
  parts.push({ text: line.slice(at, at + needle.length), hit: true });
  if (at + needle.length < line.length) parts.push({ text: line.slice(at + needle.length), hit: false });
  return parts;
}

/** The shortest query worth sending (the server refuses shorter ones too: backend/utils/conversation_search.py MIN_QUERY). */
export const MIN_SEARCH_CHARS = 2;

export function searchable(query: string): string {
  const text = (query || "").replace(/\s+/g, " ").trim();
  return text.length >= MIN_SEARCH_CHARS ? text : "";
}
