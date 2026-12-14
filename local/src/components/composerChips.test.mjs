// Run with: node --test src/components/composerChips.test.mjs   (from local/; Node 22.18+ runs the TypeScript module directly)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { BASE_MODEL, CHIPS, EXECUTE_MODEL, answersId, answersValue, chipLabel, isChanged, modeId, modeValue, modelChipValue, modelsChanged, modelsLabel, optionOf, resolvedExecute, specOption, thinkingId, thinkingValue } from './composerChipsLogic.ts';

test('each setting is one icon with its states (two, and four for the code model), and the quiet one is the ordinary state', () => {
  for (const spec of Object.values(CHIPS)) {
    assert.equal(spec.options.length, spec.key === 'model' ? 4 : 2, spec.key);          // Gemini, Claude, Claude Sonnet and GPT-5.4 mini (each offered only where the server has what it needs)
    assert.ok(spec.options.some(option => option.id === spec.ordinary), `${spec.key} has its ordinary state among its options`);
    for (const option of spec.options) assert.ok(option.name && option.hint, `${spec.key}/${option.id} says what it is and what it does`);
  }
  assert.deepEqual(Object.values(CHIPS).map(spec => spec.ordinary), ['gemini', 'agent', 'swift', 'grounded']);
});

test('the names the person sees', () => {
  assert.deepEqual(CHIPS.mode.options.map(option => option.name), ['Plan', 'Agent']);
  assert.deepEqual(CHIPS.thinking.options.map(option => option.name), ['Swift', 'Deep']);
  assert.deepEqual(CHIPS.answers.options.map(option => option.name), ['Grounded', 'Open']);
  assert.deepEqual(CHIPS.model.options.map(option => option.name), ['Gemini', 'Claude', 'Claude Sonnet', 'GPT-5.4 mini']);
  assert.equal(chipLabel('thinking', 'swift'), 'Thinking: Swift');
  assert.equal(chipLabel('model', 'claude'), 'Tool / Planner model: Claude');
  assert.equal(chipLabel('model', 'sonnet'), 'Tool / Planner model: Claude Sonnet');
  assert.equal(chipLabel('model', 'gpt'), 'Tool / Planner model: GPT-5.4 mini');
});

test('an unknown value reads as the ordinary state, and only the other state is "changed"', () => {
  assert.equal(optionOf('thinking', 'nonsense').id, 'swift');
  assert.equal(isChanged('thinking', 'swift'), false);
  assert.equal(isChanged('thinking', 'deep'), true);
  assert.equal(isChanged('mode', 'agent'), false);
  assert.equal(isChanged('mode', 'plan'), true);
  assert.equal(isChanged('answers', 'grounded'), false);
  assert.equal(isChanged('answers', 'open'), true);
  assert.equal(isChanged('model', 'gemini'), false);
  assert.equal(isChanged('model', 'claude'), true);
  assert.equal(isChanged('model', 'sonnet'), true);
  assert.equal(isChanged('model', 'gpt'), true);
});

test('Sonnet is left out of the popup unless the server offers it, says what it costs, and draws the Claude mark', () => {
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.match(chips, /spec\.options\.filter\(option => !control\.hide\?\.includes\(option\.id\)\)/);
  assert.match(chips, /id === 'claude' \|\| id === 'haiku'\) return <ClaudeMark \/>/);          // Claude Haiku as the base model draws the Claude mark too
  assert.match(chips, /sonnet: ClaudeSonnetShape/);
  assert.match(chips, /id === 'sonnet'\) return <ClaudeSonnetMark \/>/);                  // Sonnet's own mark wherever it is drawn whole, so the popup list and the split chip agree
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(chat, /hide: \[\.\.\.\(claudeAvailable \? \[\] : \['claude'\]\), \.\.\.\(sonnetAvailable \? \[\] : \['sonnet'\]\), \.\.\.\(gptAvailable \? \[\] : \['gpt'\]\)\]/);
  assert.match(chat, /setSonnetAvailable\(data\.sonnet_available === true\)/);
  assert.match(chat, /setGptAvailable\(data\.gpt_available === true\)/);
  assert.match(optionOf('model', 'sonnet').hint, /about 20 times the cost of Claude/);
});

test('the chips map to the settings the page already keeps, both ways, with the old defaults unchanged', () => {
  assert.equal(modeId(false), 'agent'); assert.equal(modeId(true), 'plan');                    // "Plan first" off is Agent
  assert.equal(modeValue('plan'), true); assert.equal(modeValue('agent'), false);
  assert.equal(thinkingId(false), 'swift'); assert.equal(thinkingId(true), 'deep');            // "Deep Thinking" off is Swift
  assert.equal(thinkingValue('deep'), true); assert.equal(thinkingValue('swift'), false);
  assert.equal(answersId('strict'), 'grounded'); assert.equal(answersId('open'), 'open');       // the server's two modes
  assert.equal(answersId(''), 'grounded');
  assert.equal(answersValue('open'), 'open'); assert.equal(answersValue('grounded'), 'strict');
  for (const id of ['plan', 'agent']) assert.equal(modeId(modeValue(id)), id);
  for (const id of ['swift', 'deep']) assert.equal(thinkingId(thinkingValue(id)), id);
  for (const id of ['grounded', 'open']) assert.equal(answersId(answersValue(id)), id);
});

test('the message box has the four chips with Export and Help at the far right, and no "..." menu outside the embedded widget', () => {
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(chat, /<ComposerChips/);
  assert.doesNotMatch(chat, /composerChips\(/);                                              // no builder with a 'bar' layout any more: nothing is drawn under the message box
  assert.match(chat, /controls=\{settingsPanel\}/);                                           // the column's "Chat settings" card
  assert.match(chat, /const chatSettings: ChatSettings = \{/);                                  // the settings are built once ...
  assert.match(chat, /const settingsPanel = <ComposerChips \{\.\.\.chatSettings\} \/>;/);   // ... for the column's card
  assert.match(chat, /<SessionRail[\s\S]*?settings=\{chatSettings\}/);       // ... and the phone strip
  assert.match(chat, /\{isEmbedded && \(\s*<div style=\{\{ position: "relative" \}\} ref=\{optionsMenuRef\}>/);   // the "..." button and its menu are the embedded widget's only
  assert.match(chat, /onExport: handleExportChat,/);
  assert.doesNotMatch(chat, /Export this conversation/);                                        // no longer a button in the message box row itself
  assert.doesNotMatch(chat, /showScopePicker/);                                                 // the scope lives in the column and the phone strip's lock
  assert.doesNotMatch(chat, /Open Answers:|Deep Thinking:|Plan first:|Tool \/ Planner model:/);            // those toggles are the chips now
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.match(chips, /aria-label="Help"/);                                                      // Help at the far right
  assert.match(chips, /<div className="cc-right">\s*<button[^>]*aria-label="Export this conversation"[\s\S]*?aria-label="Help"/);      // with Export just before it, in the same group
  assert.match(chips, /ClaudeMark/); assert.match(chips, /GeminiMark/); assert.match(chips, /RobotMark/);
});

test('in the session column the chips are a card below "This conversation", their choices open inline (the column scrolls and is narrower than a popup), and there is no floating-popup bar any more', () => {
  const column = readFileSync(new URL('./SessionColumn.tsx', import.meta.url), 'utf8');
  const conversation = column.indexOf('<Card id="conversation"');
  const controls = column.indexOf('<Card id="controls" label="Chat settings" title="Chat settings"');
  assert.ok(conversation > 0 && controls > conversation, 'Chat settings comes after the scope card');
  assert.match(column, /controls\?: React\.ReactNode;/);
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(chips, /layout|inline/);                                                    // the 'bar' layout is gone: nothing is drawn under the message box
  assert.match(chips, /const ComposerChips: React\.FC<ChatSettings> = /);
  assert.match(chips, /\{open && open !== 'help' && open !== 'model' && openControl && choices\(open, openControl\)\}/);  // the open choice is listed under the row
  const css = readFileSync(new URL('./__styles__/ComposerChips.css', import.meta.url), 'utf8');
  assert.match(css, /\.composer-chips-panel \.cc-pop, \.composer-chips-panel \.cc-pop-help \{ position: static; width: auto;/);
});

test('on a phone the settings are buttons one under another down the strip, below the information buttons, and one card is open at a time', () => {
  const rail = readFileSync(new URL('./SessionRail.tsx', import.meta.url), 'utf8');
  assert.match(rail, /settings\?: ChatSettings \| null;/);
  assert.match(rail, /const CHIP_ORDER: ChipKey\[\] = \['model', 'mode', 'thinking', 'answers'\];/);
  assert.ok(rail.indexOf("open === 'scope'") < rail.indexOf('{settings && ('), 'the chat settings come after GitHub, the rings and the lock');
  assert.match(rail, /<ChipChoices chipKey=\{key\} control=\{control\} onDone=\{\(\) => setOpen\(null\)\} className="rail-pop rail-choices" \/>/);
  assert.match(rail, /aria-label="Export this conversation"/);
  assert.match(rail, /className="rail-pop rail-help" role="dialog" aria-label="Help"/);
  assert.match(rail, /if \(!repo && !hasGauges && !scope && !settings && !connection && !tokens && !changes\) return null;/);       // a guest has none of the information buttons but still has the settings
  assert.match(rail, /type Panel = 'connection' \| 'repo' \| 'gauges' \| 'tokens' \| 'scope' \| ChipKey \| 'help';/);        // one state, so one card at a time
  const css = readFileSync(new URL('./__styles__/SessionRail.css', import.meta.url), 'utf8');
  assert.match(css, /\.rail-btn\.is-changed \{[^}]*accent-primary/);
});

test('in the column the settings are three across in two rows, with Export and Help as cells of the same grid', () => {
  const css = readFileSync(new URL('./__styles__/ComposerChips.css', import.meta.url), 'utf8');
  assert.match(css, /\.composer-chips-panel \.cc-row \{ display: grid; grid-template-columns: repeat\(3, minmax\(0, 1fr\)\); gap: 8px; \}/);
  assert.match(css, /\.composer-chips-panel \.cc-right \{ display: contents; \}/);              // the group at the bar's right end steps aside
  assert.match(css, /\.composer-chips-panel \.cc-btn \{ width: 100%; \}/);
});

test('the settings are only in the side panel, on every screen: never under the message box, hidden with the strip on a phone and with the column on a wide screen', () => {
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(chat, /layout="bar"|layout=\{layout\}|composerChips\(/);               // no way to draw them under the box
  assert.equal((chat.match(/<ComposerChips /g) ?? []).length, 1);                              // built once, for the column card ...
  assert.match(chat, /settings=\{chatSettings\}/);                                             // ... and the same object feeds the phone strip
  assert.match(chat, /const railVisible = compactScreen && showSessionColumn;/);              // the strip is what the top-bar button shows and hides on a narrow screen
});

test('the model chip is two settings in one popup: the Base model (who writes the reply) and the Tool model (who does the code steps)', () => {
  assert.equal(BASE_MODEL.title, 'Base model');
  assert.equal(CHIPS.model.title, 'Tool / Planner model');
  assert.deepEqual(BASE_MODEL.options.map(option => option.id), ['gemini', 'auto', 'lite', 'haiku', 'gpt']);
  assert.equal(BASE_MODEL.ordinary, 'gemini');
  for (const option of [...BASE_MODEL.options, ...CHIPS.model.options]) assert.ok(option.short && option.short.length <= 40, `${option.id} has a short line that fits a half-width column`);
  assert.equal(specOption(BASE_MODEL, 'nonsense').id, 'gemini');                                 // an unknown value reads as Gemini
  assert.match(specOption(BASE_MODEL, 'gpt').hint, /Gemini whatever this says/);                  // the safety rule is stated where the choice is made
  assert.match(specOption(BASE_MODEL, 'lite').hint, /safety context where Sonic always uses Gemini/);   // and for Gemini Lite
  assert.match(specOption(BASE_MODEL, 'haiku').hint, /safety context where Sonic uses Gemini \(a server can be set to let Haiku write the mildest of those; serious ones are always Gemini\)/);  // and for Claude Haiku, with its one exception (reply_tier.safety_on_haiku), which also says where the messages go
  assert.match(specOption(BASE_MODEL, 'haiku').hint, /go to Anthropic/);
  assert.match(specOption(BASE_MODEL, 'haiku').hint, /also reads each one first to route it and to notice how you are feeling/);   // the reasoner runs on Haiku for this choice (models.reasoner_llm_for), and the hint says so
  assert.doesNotMatch(specOption(BASE_MODEL, 'auto').hint, /reads each one first/);   // Auto's reasoner stays on Gemini, so the hint must not say otherwise
  assert.match(specOption(BASE_MODEL, 'auto').hint, /safety context/);                                 // and for Auto, which also says what stays on Gemini
  assert.match(specOption(BASE_MODEL, 'auto').hint, /Claude Haiku \(Anthropic\) writes the plain turns/);   // Auto's plain turns are Haiku's, and the hint says where they go
  assert.match(specOption(BASE_MODEL, 'auto').hint, /Plain turns go to Anthropic/);
});

test('the model chip shows the first model that is not the ordinary one, Base first, and is highlighted when either differs', () => {
  assert.equal(modelChipValue('gemini', 'gemini'), 'gemini');
  assert.equal(modelChipValue('gpt', 'claude'), 'gpt');
  assert.equal(modelChipValue('gemini', 'sonnet'), 'sonnet');
  assert.equal(modelChipValue(null, 'claude'), 'claude');                                         // no base choice offered: only the code model counts
  assert.equal(modelChipValue('gpt', null), 'gpt');
  assert.equal(modelChipValue(null, null), 'gemini');
  assert.equal(modelsChanged('gemini', 'gemini'), false);
  assert.equal(modelsChanged(null, null), false);
  assert.equal(modelsChanged('gpt', 'gemini'), true);
  assert.equal(modelsChanged('gemini', 'gpt'), true);
  assert.equal(modelsChanged(null, 'claude'), true);
});

test('the model chip names both settings, and leaves out one that is not offered', () => {
  assert.equal(modelsLabel('gpt', 'claude'), 'Models: Base GPT-5.4 mini, Tool Claude');
  assert.equal(modelsLabel('gemini', 'gemini'), 'Models: Base Gemini, Tool Gemini');
  assert.equal(modelsLabel(null, 'sonnet'), 'Models: Tool Claude Sonnet');
  assert.equal(modelsLabel('gpt', null), 'Models: Base GPT-5.4 mini');
});

test('the two-column popup and its wiring: ModelChoices in the column card and the phone strip, the base model from its own setting, GPT drawn with its own mark', () => {
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.match(chips, /export function ModelChoices\(/);
  assert.match(chips, /\{base && <OptionList spec=\{BASE_MODEL\} control=\{base\} onDone=\{onDone\} compact \/>\}/);   // Base is the first column
  assert.match(chips, /\{showRaw && code && <OptionList spec=\{CHIPS\.model\} control=\{code\} onDone=\{onDone\} compact \/>\}/);           // the Code column is the Custom view of the presets row
  assert.match(chips, /\{open === 'model' && <ModelChoices base=\{baseModel\} code=\{model\}/);
  assert.match(chips, /id === 'gpt'\) return <GptMark \/>/);
  const rail = readFileSync(new URL('./SessionRail.tsx', import.meta.url), 'utf8');
  assert.match(rail, /<ModelChoices base=\{settings\.baseModel\} code=\{settings\.model\}/);
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(chat, /baseModel: replyModelAvailable\s*\? \{ value: replyModel, onChange: id => \{ void handleReplyModelChange\(id as ReplyModel\); \}, hide: \[\.\.\.\(replyGptAvailable \? \[\] : \['gpt'\]\), \.\.\.\(replyLiteAvailable \|\| replyHaikuAvailable \? \[\] : \['auto'\]\), \.\.\.\(replyLiteAvailable \? \[\] : \['lite'\]\), \.\.\.\(replyHaikuAvailable \? \[\] : \['haiku'\]\)\] \}\s*: null,/);      // each choice is left out where the server does not offer it; Auto needs only one of the two cheaper models
  assert.match(chat, /setReplyModelAvailable\(data\.available\)/);
  const css = readFileSync(new URL('./__styles__/ComposerChips.css', import.meta.url), 'utf8');
  assert.match(css, /\.cc-cols \{ display: grid; grid-template-columns: repeat\(auto-fit, minmax\(120px, 1fr\)\)/);
  assert.ok(css.indexOf('.cc-pop.cc-cols') < css.indexOf('.composer-chips-panel .cc-pop,'), 'the column card override (width: auto) comes after the popup width, so it wins');
});

test('the model chip draws ONE svg from the models in play: a slash for two different marks, thirds for three, one whole mark where they share one', () => {
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.match(chips, /export function ModelGlyph\(\{ base, code, execute = null \}: \{ base: string \| null; code: string \| null; execute\?: string \| null \}\)/);
  assert.match(chips, /const SHAPES: Record<string, \(\) => React\.JSX\.Element> = \{ gemini: GeminiShape, claude: ClaudeShape, haiku: ClaudeShape, sonnet: ClaudeSonnetShape, gpt: GptShape \};/);   // Sonnet has its own shape; Haiku shares Claude's
  assert.match(chips, /for \(const role of \[base, code, resolvedExecute\(code, execute\)\]\)/);        // the Execute model is the Tool model unless the person chose another
  assert.match(chips, /if \(!shapes\.includes\(shape\)\) \{ shapes\.push\(shape\); names\.push\(role\); \}/);   // models that share a mark share a part
  assert.match(chips, /if \(shapes\.length <= 1\) return glyph\(names\[0\] \?\? 'gemini'\);/);               // one mark: drawn whole, never split against itself
  assert.match(chips, /<polygon points="0,0 24,0 0,24" \/>/);                                          // two marks: the upper-left half ...
  assert.match(chips, /<polygon points="24,0 24,24 0,24" \/>/);                                        // ... and the lower-right half meet on the 45 degree "/" from (0,24) to (24,0)
  assert.match(chips, /useId\(\)\.replace\(\/:\/g, ''\)/);                                           // each chip's clip paths have their own ids (the column card and the phone strip can both be on the page)
  assert.match(chips, /<ModelGlyph base=\{baseModel \? baseModel\.value : null\} code=\{model \? model\.value : null\} execute=\{executeModel \? executeModel\.value : null\} \/>/);
  const rail = readFileSync(new URL('./SessionRail.tsx', import.meta.url), 'utf8');
  assert.match(rail, /<ModelGlyph base=\{settings\.baseModel \? settings\.baseModel\.value : null\} code=\{settings\.model \? settings\.model\.value : null\} execute=\{settings\.executeModel \? settings\.executeModel\.value : null\} \/>/);
});

// ---- the Execute model: the third setting of the model chip ---------------------------------------------------------------------------

test('the Execute model has its own spec: "same as Code" is the quiet default and every other choice names its provider', () => {
  assert.equal(EXECUTE_MODEL.title, 'Plan executer model');
  assert.equal(EXECUTE_MODEL.ordinary, 'same');
  assert.deepEqual(EXECUTE_MODEL.options.map(option => option.id), ['same', 'gemini', 'claude', 'sonnet', 'gpt']);
  for (const option of EXECUTE_MODEL.options) assert.ok(option.short && option.short.length <= 40, `${option.id} has a short line that fits a column`);
  assert.match(specOption(EXECUTE_MODEL, 'claude').hint, /Anthropic/);                       // choosing a provider sends the code of those steps there: each hint says so
  assert.match(specOption(EXECUTE_MODEL, 'sonnet').hint, /Anthropic/);
  assert.match(specOption(EXECUTE_MODEL, 'gpt').hint, /OpenAI/);
  assert.match(specOption(EXECUTE_MODEL, 'gemini').hint, /Google/);
  assert.equal(specOption(EXECUTE_MODEL, 'nonsense').id, 'same');                            // an unknown value reads as the default
});

test('the Execute model is the Tool model unless the person chose another', () => {
  assert.equal(resolvedExecute('sonnet', null), 'sonnet');
  assert.equal(resolvedExecute('sonnet', 'same'), 'sonnet');
  assert.equal(resolvedExecute('sonnet', 'claude'), 'claude');
  assert.equal(resolvedExecute(null, 'claude'), 'claude');
  assert.equal(resolvedExecute(null, null), null);
});

test('the chip value, highlight and label account for the Execute model without changing what two settings gave', () => {
  assert.equal(modelChipValue('gemini', 'gemini', 'same'), 'gemini');
  assert.equal(modelChipValue('gemini', 'gemini', 'claude'), 'claude');                    // only the Execute model differs
  assert.equal(modelChipValue('gpt', 'sonnet', 'claude'), 'gpt');                          // Base first, then Code, then Execute
  assert.equal(modelChipValue('gemini', 'sonnet', 'claude'), 'sonnet');
  assert.equal(modelsChanged('gemini', 'gemini', 'same'), false);
  assert.equal(modelsChanged('gemini', 'gemini', null), false);
  assert.equal(modelsChanged('gemini', 'gemini', 'claude'), true);
  assert.equal(modelsLabel('gpt', 'sonnet', 'claude'), 'Models: Base GPT-5.4 mini, Tool Claude Sonnet, Execute Claude');
  assert.equal(modelsLabel('gemini', 'sonnet', 'same'), 'Models: Base Gemini, Tool Claude Sonnet, Execute Same as Tool');
  assert.equal(modelsLabel('gemini', 'sonnet'), 'Models: Base Gemini, Tool Claude Sonnet');          // not offered: left out, as before
  assert.equal(modelsLabel(null, 'claude'), 'Models: Tool Claude');
});

test('the popup has a third column for the Execute model and the page offers it only where plans exist and there is a provider to choose', () => {
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.match(chips, /\{showRaw && execute && <OptionList spec=\{EXECUTE_MODEL\} control=\{execute\} onDone=\{onDone\} compact \/>\}/);
  assert.match(chips, /\{open === 'model' && <ModelChoices base=\{baseModel\} code=\{model\} execute=\{executeModel\} onDone/);
  assert.match(chips, /executeModel: ChipControl \| null;/);
  const rail = readFileSync(new URL('./SessionRail.tsx', import.meta.url), 'utf8');
  assert.match(rail, /<ModelChoices base=\{settings\.baseModel\} code=\{settings\.model\} execute=\{settings\.executeModel\} onDone/);
  assert.match(rail, /modelChip\(settings\.baseModel, settings\.model, settings\.executeModel\)/);
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  assert.match(chat, /executeModel: workspace\.canEdit && executeSetting\?\.available/);                       // plans only exist with a folder that can be edited
  assert.match(chat, /hide: \[\.\.\.\(executeSetting\.claude_available \? \[\] : \['claude'\]\), \.\.\.\(executeSetting\.sonnet_available \? \[\] : \['sonnet'\]\), \.\.\.\(executeSetting\.gpt_available \? \[\] : \['gpt'\]\)\]/);
  assert.match(chat, /api\.getExecuteModel\(\)/);
  assert.match(chat, /setExecuteSetting\(await api\.updateExecuteModel\(next\)\)/);
  assert.match(chat, /setExecuteSetting\(before\);/);                                                          // a failed save puts the old value back
  const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
  assert.match(api, /\/api\/settings\/execute-model/);
  assert.match(api, /export type ExecuteModel = 'same' \| ToolModel;/);
});

// A point in a polygon (even-odd rule), for the geometry test below.
function inside(x, y, points) {
  let result = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const [xi, yi] = points[i];
    const [xj, yj] = points[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) result = !result;
  }
  return result;
}

test('the three parts of the icon tile the 24 by 24 box exactly: no gap and no overlap, Base on top, Code lower-left, Execute lower-right', () => {
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  const read = suffix => {
    const match = chips.match(new RegExp('<clipPath id=\\{`\\$\\{id\\}' + suffix + '`\\}><polygon points="([^"]+)" />'));
    assert.ok(match, `clip path ${suffix} not found`);
    return match[1].split(' ').map(pair => pair.split(',').map(Number));
  };
  const parts = { top: read('t'), lowerLeft: read('a'), lowerRight: read('b') };
  const hits = { top: 0, lowerLeft: 0, lowerRight: 0 };
  for (let x = 0; x < 24; x += 1) {
    for (let y = 0; y < 24; y += 1) {
      const inParts = Object.entries(parts).filter(([, points]) => inside(x + 0.5, y + 0.5, points)).map(([name]) => name);
      assert.equal(inParts.length, 1, `the point (${x + 0.5}, ${y + 0.5}) is in ${inParts.length} parts`);
      hits[inParts[0]] += 1;
    }
  }
  for (const [name, count] of Object.entries(hits)) assert.ok(count > 120, `${name} has a real share of the icon (${count} of 576 points)`);      // about a third each
  assert.ok(inside(12, 2, parts.top) && inside(3, 20, parts.lowerLeft) && inside(21, 20, parts.lowerRight), 'Base is on top, Code lower-left, Execute lower-right');
  const first = chips.indexOf('<g clipPath={`url(#${id}t)`}><First />');
  const second = chips.indexOf('<g clipPath={`url(#${id}a)`}><Second />');
  const third = chips.indexOf('<g clipPath={`url(#${id}b)`}><Third />');
  assert.ok(first > 0 && second > first && third > second, 'the marks are drawn in the order Base, Code, Execute');
});

// ---- presets (2026-11-05) -------------------------------------------------------------------------------------------------------------------------

import { PRESETS, presetAvailable, presetOf, presetSettings } from './composerChipsLogic.ts';

test('there are three presets, each naming a Code and an Execute model the pickers offer and each saying Anthropic gets the code', () => {
  assert.deepEqual(PRESETS.map(p => p.name), ['Lite', 'Smart', 'Max']);
  assert.ok(PRESETS.every(p => !('recommended' in p)));                                              // no "(recommended)" label: it wrapped the Lite tile onto two lines
  assert.deepEqual(PRESETS.map(p => [p.code, p.execute]), [['claude', 'claude'], ['sonnet', 'claude'], ['sonnet', 'sonnet']]);
  for (const preset of PRESETS) {
    assert.ok(CHIPS.model.options.some(o => o.id === preset.code), `${preset.id}: its Tool model is a real choice`);
    assert.ok(EXECUTE_MODEL.options.some(o => o.id === preset.execute), `${preset.id}: its Execute model is a real choice`);
    assert.match(preset.hint, /Your code goes to Anthropic/);
    assert.ok(preset.short.length <= 45, `${preset.id}: one short line`);
  }
  assert.match(PRESETS[1].hint, /Best in Plan mode: in Agent mode Sonnet does every step/);      // Smart only splits the work in Plan mode
  assert.match(PRESETS[2].hint, /over a dollar/);                                                    // the one cost figure that was measured, and the daily-limit warning
  assert.ok(!PRESETS.some(p => p.name === 'Deep'));                                                  // "Deep" is the Deep Thinking chip
});

test('the settings a person has add up to a preset, or to custom', () => {
  assert.equal(presetOf('claude', 'claude'), 'lite');
  assert.equal(presetOf('claude', 'same'), 'lite');                       // "Same as Tool" on Haiku is Lite
  assert.equal(presetOf('claude', null), 'lite');                         // no Execute choice offered: the Tool model carries out the plan
  assert.equal(presetOf('sonnet', 'claude'), 'smart');
  assert.equal(presetOf('sonnet', 'sonnet'), 'max');
  assert.equal(presetOf('sonnet', 'same'), 'max');
  assert.equal(presetOf('sonnet', null), 'max');
  for (const [code, execute] of [['gemini', 'same'], ['gemini', 'claude'], ['gpt', 'same'], ['claude', 'sonnet'], ['claude', 'gemini'], [null, null]]) assert.equal(presetOf(code, execute), 'custom', `${code}/${execute}`);
});

test('a preset is offered only where the server can provide the models it names', () => {
  const [lite, smart, max] = PRESETS;
  assert.deepEqual([lite, smart, max].map(p => presetAvailable(p, [], true, [])), [true, true, true]);
  assert.deepEqual([lite, smart, max].map(p => presetAvailable(p, ['sonnet'], true, ['sonnet'])), [true, false, false]);        // no Sonnet price
  assert.deepEqual([lite, smart, max].map(p => presetAvailable(p, ['claude', 'sonnet'], true, ['claude', 'sonnet'])), [false, false, false]);      // no Claude at all
  assert.deepEqual([lite, smart, max].map(p => presetAvailable(p, [], false, [])), [true, false, true]);                         // no Execute choice: only a preset with one model for both
  assert.equal(presetAvailable(smart, [], true, ['claude']), false);                                                             // Sonnet plans but Haiku cannot carry out
});

test('pressing a preset sets the Tool model, and the Execute model only where there is such a choice', () => {
  assert.deepEqual(presetSettings(PRESETS[1], true), { code: 'sonnet', execute: 'claude' });
  assert.deepEqual(presetSettings(PRESETS[1], false), { code: 'sonnet', execute: null });
  assert.deepEqual(presetSettings(PRESETS[0], true), { code: 'claude', execute: 'claude' });          // explicit, not "same": a server default for the Execute model cannot change what Lite means
});

test('the popup shows the presets row, applies a preset to both controls, and keeps the raw columns as Custom', () => {
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.match(chips, /function PresetRow\(/);
  assert.match(chips, /presetAvailable\(preset, code\.hide, execute !== null, execute\?\.hide\)/);
  assert.match(chips, /if \(next\.code !== code\.value\) code\.onChange\(next\.code\);/);
  assert.match(chips, /if \(execute && next\.execute !== null && next\.execute !== execute\.value\) execute\.onChange\(next\.execute\);/);
  assert.match(chips, /const showRaw = true;/);                                                      // every model the person can choose is always listed: a preset is a shortcut, never a way to hide them
  assert.match(chips, /\{showRaw && code && <OptionList spec=\{CHIPS\.model\}/);
  assert.match(chips, /\{showRaw && execute && <OptionList spec=\{EXECUTE_MODEL\}/);
  assert.match(chips, /\{base && <OptionList spec=\{BASE_MODEL\}/);                                  // the Base model is never part of a preset
  const help = readFileSync(new URL('./helpContent.tsx', import.meta.url), 'utf8');
  assert.match(help, /<em>Presets<\/em> set the Tool and Execute models together/);
});

// ---- the banner says a paid option is planned only when chat is paused (2026-11-05) ---------------------------------------------------------------------

test('the blocked banner adds the server\'s planned-paid-option sentence and no other level does', () => {
  const banner = readFileSync(new URL('./BudgetBanner.tsx', import.meta.url), 'utf8');
  assert.match(banner, /budget\.level === 'blocked'\) text = `Paused until[^`]*\$\{budget\.upgrade_note \? ` \$\{budget\.upgrade_note\}` : ''\}`;/);
  assert.equal((banner.match(/upgrade_note/g) ?? []).length, 2);                         // once, in the blocked line
  const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
  assert.match(api, /upgrade_note\?: string;/);
  const help = readFileSync(new URL('./helpContent.tsx', import.meta.url), 'utf8');
  assert.match(help, /A paid option for people who want more is planned, but it isn't available yet\./);
});

test('Lite voice and Auto: a guest keeps the choice in this browser and sends it with each message, a signed-in person saves it, and the popup always lists every model', () => {
  const chat = readFileSync(new URL('../pages/Chat.tsx', import.meta.url), 'utf8');
  const api = readFileSync(new URL('../api.ts', import.meta.url), 'utf8');
  assert.match(api, /export type ReplyModel = 'gemini' \| 'gpt' \| 'lite' \| 'haiku' \| 'auto';/);
  assert.match(api, /haiku_available: boolean;/);
  assert.match(api, /lite_available: boolean;/);
  assert.match(api, /browser_only: boolean;/);
  assert.match(api, /demoProject = false,\s*guestReplyModel: ReplyModel \| null = null/);
  assert.match(api, /reply_model: guestReplyModel,/);
  assert.match(chat, /setReplyModel\(data\.browser_only \? guestReplyModelChoice\(\) : data\.reply_model\);/);       // a guest starts from what this browser remembers
  assert.match(chat, /if \(replyBrowserOnly\) \{[\s\S]*?localStorage\.setItem\(GUEST_REPLY_MODEL_KEY, next\)[\s\S]*?return;\s*\}\s*try \{\s*const result = await api\.updateReplyModel\(next\)/);        // a guest's choice returns before the settings endpoint is called
  assert.match(chat, /return stored === 'lite' \|\| stored === 'haiku' \|\| stored === 'auto' \? stored : 'gemini';/);       // only the cheaper choices are ever remembered
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  assert.match(chips, /const showRaw = true;/);
});

test('the presets row is the last thing in the model popup: the models come first and the one-press shortcuts sit under them', () => {
  const chips = readFileSync(new URL('./ComposerChips.tsx', import.meta.url), 'utf8');
  const popup = chips.slice(chips.indexOf('export function ModelChoices('), chips.indexOf('export function modelChip('));
  const at = (needle) => popup.indexOf(needle);
  assert.ok(at('<OptionList spec={BASE_MODEL}') > 0 && at('<OptionList spec={BASE_MODEL}') < at('<OptionList spec={CHIPS.model}'));
  assert.ok(at('<OptionList spec={CHIPS.model}') < at('<OptionList spec={EXECUTE_MODEL}'));
  assert.ok(at('<OptionList spec={EXECUTE_MODEL}') < at('<PresetRow '), 'the presets come after every model column');
  assert.equal(popup.split('<PresetRow ').length - 1, 1, 'and appear once');
});
