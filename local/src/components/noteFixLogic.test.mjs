import test from 'node:test';
import assert from 'node:assert/strict';
import { parseNoteFix, sourceLabel } from './noteFixLogic.ts';

// The shape the server streams (backend/utils/note_fix.py event_payload of pick()'s entries).
const payload = {
  event: 'note_fix',
  items: [
    { kind: 'note', id: '65f0c0ffee0000000000000a', text: 'They are writing a story about a lighthouse.', when: 'about 4 days ago' },
    { kind: 'fact', id: 'f-1', text: 'Writes stories at night.', when: null },
  ],
};

test('the server event becomes the items to draw', () => {
  assert.deepEqual(parseNoteFix(payload), [
    { kind: 'note', id: '65f0c0ffee0000000000000a', text: 'They are writing a story about a lighthouse.', when: 'about 4 days ago' },
    { kind: 'fact', id: 'f-1', text: 'Writes stories at night.', when: '' },
  ]);
});

test('an item that could not be deleted or read is left out, and nothing left means no card', () => {
  const broken = [null, 'x', { kind: 'chat', id: '1', text: 'a' }, { kind: 'note', id: '', text: 'a' }, { kind: 'note', text: 'a' }, { kind: 'note', id: '1', text: '   ' }];
  assert.equal(parseNoteFix({ items: broken }), null);
  assert.equal(parseNoteFix({ items: [...broken, payload.items[0]] }).length, 1);
  assert.equal(parseNoteFix({ items: [] }), null);
  assert.equal(parseNoteFix({}), null);
  assert.equal(parseNoteFix(null), null);
});

test('each item says where it is saved', () => {
  const [note, fact] = parseNoteFix(payload);
  assert.equal(sourceLabel(note), 'Conversation note, about 4 days ago');
  assert.equal(sourceLabel(fact), 'Saved memory');
});
