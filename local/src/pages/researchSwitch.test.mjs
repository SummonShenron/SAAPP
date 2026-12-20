// Run with: node --test src/pages/researchSwitch.test.mjs   (from local/)
// The Research switch beside Send: one message at a time, never for a guest, and sent to the server as `research` (backend/utils/research.py).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const chat = readFileSync(new URL('./Chat.tsx', import.meta.url), 'utf8');
const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
const tips = readFileSync(new URL('../components/helpTips.ts', import.meta.url), 'utf8');

test('the send handler reads the live switch, then turns it off before sending, so it is one message only', () => {
  const read = chat.indexOf('const research = researchRef.current && !isEmbedded && !isGuestPrincipal(principal);');
  const reset = chat.indexOf('researchRef.current = false;', read);
  const send = chat.indexOf('await api.sendChatMessage(', read);
  assert.ok(read > 0 && reset > read && send > reset, 'read, reset, then send');
  assert.match(chat, /runnerPick,\r?\n\s+research,\r?\n\s+sharedPage\?\.id \?\? null,\r?\n\s+extension\.tab\?\.url \?\? null,\r?\n\s+!isEmbedded\r?\n\s+\);/);        // the value is passed as sendChatMessage's last argument
});

test('the switch is shown only to a signed-in person outside the embedded view, and pressing it flips the state', () => {
  assert.match(chat, /\{!isEmbedded && !isGuestPrincipal\(principal\) && \(\s+<button\s+type="button" className=\{`circle-icon-button research-switch/);
  assert.match(chat, /const toggleResearch = \(\) => \{ researchRef\.current = !researchRef\.current; setResearchOn\(researchRef\.current\); \};/);
});

test('the request body carries it, defaulting to off, and the help tip exists', () => {
  assert.match(api, /runnerId: string \| null = null,\r?\n\s+research = false,\r?\n\s+sharedPage: string \| null = null,\r?\n\s+openTab: string \| null = null,\r?\n\s+filePane = false\r?\n\): Promise<void>/);
  assert.match(api, /runner_id: runnerId,[\s\S]{0,300}\r?\n\s+research,\r?\n[\s\S]{0,300}shared_page: sharedPage,\r?\n[\s\S]{0,300}open_tab: openTab,\r?\n\s+(?:\/\/[^\n]*\r?\n\s+)?file_pane: filePane,\r?\n\s+\}\),/);
  assert.match(tips, /'composer\.research': \{ title: 'Research'/);
});
