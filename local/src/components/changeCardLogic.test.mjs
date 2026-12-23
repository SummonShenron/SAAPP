// Run with: node --test src/components/changeCardLogic.test.mjs   (from local/; Node 22.18+ runs the TypeScript module directly)
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { test } from 'node:test';
import { outcomeLine, parseChangeCard } from './changeCardLogic.ts';

// The shape the server streams (backend/services/change_cards.py card_payload).
const good = {
  proposal_id: 'abc123',
  action: 'update',
  heading: 'Change an event',
  apply_label: 'Save changes',
  title: 'Dentist',
  rows: [
    { label: 'Now', value: 'Tue Nov 24, 2:00 PM - 3:00 PM' },
    { label: 'New time', value: 'Wed Nov 25, 10:00 AM - 11:00 AM (America/Chicago)' },
  ],
  notice: 'Nobody else is emailed.',
  destructive: false,
};

test('a card from the server is read as it is, with the text trimmed', () => {
  const card = parseChangeCard({ ...good, title: '  Dentist  ', notice: ' Nobody else is emailed. ' });
  assert.equal(card.proposal_id, 'abc123');
  assert.equal(card.action, 'update');
  assert.equal(card.title, 'Dentist');
  assert.equal(card.notice, 'Nobody else is emailed.');
  assert.deepEqual(card.rows[0], { label: 'Now', value: 'Tue Nov 24, 2:00 PM - 3:00 PM' });
  assert.equal(card.destructive, false);
});

test('what cannot be drawn is refused rather than half drawn', () => {
  assert.equal(parseChangeCard(null), null);
  assert.equal(parseChangeCard('x'), null);
  assert.equal(parseChangeCard({ ...good, proposal_id: '' }), null);
  assert.equal(parseChangeCard({ ...good, title: '   ' }), null);
  assert.equal(parseChangeCard({ ...good, action: '' }), null);
  assert.equal(parseChangeCard({ ...good, action: undefined }), null);
  assert.equal(parseChangeCard({ ...good, action: 'Drop Table;' }), null);
});

test('the heading and the button say what the server wrote, for any kind of change', () => {
  const card = parseChangeCard({ ...good, action: 'append', heading: '  Add to a document ', apply_label: ' Add text ' });
  assert.equal(card.action, 'append');
  assert.equal(card.heading, 'Add to a document');
  assert.equal(card.applyLabel, 'Add text');
  assert.equal(parseChangeCard({ ...good, action: 'insert_after_heading' }).action, 'insert_after_heading');
});

test('a card from a server that sent no words still has a heading and a button', () => {
  const card = parseChangeCard({ ...good, heading: undefined, apply_label: '  ' });
  assert.equal(card.heading, 'Change');
  assert.equal(card.applyLabel, 'Apply');
});

test('rows without a label or a value are dropped, and a card with no rows is still a card', () => {
  const card = parseChangeCard({ ...good, rows: [{ label: 'When', value: '' }, { label: '', value: 'x' }, 'nope', null, { label: 'Where', value: 'Room 4' }] });
  assert.deepEqual(card.rows, [{ label: 'Where', value: 'Room 4' }]);
  assert.deepEqual(parseChangeCard({ ...good, rows: undefined }).rows, []);
  assert.deepEqual(parseChangeCard({ ...good, rows: 'many' }).rows, []);
});

test('a delete is always drawn as the careful one, even if the server forgot to say so', () => {
  assert.equal(parseChangeCard({ ...good, action: 'delete', destructive: undefined }).destructive, true);
  assert.equal(parseChangeCard({ ...good, action: 'replace', destructive: true }).destructive, true);
  assert.equal(parseChangeCard({ ...good, action: 'create', destructive: true }).destructive, true);
  assert.equal(parseChangeCard({ ...good, action: 'create', destructive: 'yes' }).destructive, false);
});

test('every answer to a press has a sentence, and a failure says nothing was changed', () => {
  assert.equal(outcomeLine('applied', 'Deleted "Dentist" from your calendar.'), 'Done. Deleted "Dentist" from your calendar.');
  assert.equal(outcomeLine('applied', ''), 'Done.');
  assert.equal(outcomeLine('declined', ''), 'Declined. Nothing was changed.');
  assert.equal(outcomeLine('failed', 'That event is no longer on your calendar.'), 'Nothing was changed. That event is no longer on your calendar.');
  assert.equal(outcomeLine('failed', ''), 'Nothing was changed.');
  for (const action of [undefined, 'create', 'delete', 'watch_pr', 'send_request']) {      // a second press after a lost reply: the first may have gone through
    const gone = outcomeLine('expired', '', action);
    assert.ok(/no longer waiting/.test(gone) && /may have been (made|sent): check/.test(gone) && !/nothing was/i.test(gone), gone);
  }
  assert.equal(outcomeLine('invalid', ''), 'That could not be sent.');
});

test('an API request card words the answer without claiming nothing happened when it failed', () => {
  assert.equal(outcomeLine('applied', '201 Created in 312 ms. 3 of 3 checks passed.', 'send_request'), 'Sent. 201 Created in 312 ms. 3 of 3 checks passed.');
  assert.equal(outcomeLine('applied', '', 'send_request'), 'Sent.');
  assert.equal(outcomeLine('declined', '', 'send_request'), 'Declined. Nothing was sent.');
  const timedOut = 'The request timed out after 15 seconds. It may or may not have reached the server, so check before sending it again.';
  assert.equal(outcomeLine('failed', timedOut, 'send_request'), timedOut);
  assert.ok(!/Nothing was changed/.test(outcomeLine('failed', timedOut, 'send_request')));
  assert.equal(outcomeLine('failed', '', 'send_request'), 'The request could not be sent.');
  assert.match(outcomeLine('expired', '', 'send_request'), /the request may have been sent/);
  assert.equal(outcomeLine('failed', 'x', 'delete'), 'Nothing was changed. x');          // every other card keeps its words
});

test('a question with a plain Yes and No names its second button, and any other card keeps Decline', () => {
  assert.equal(parseChangeCard({ ...good, action: 'watch_pr', decline_label: ' No ' }).declineLabel, 'No');
  for (const value of [undefined, '', '   ', 7, null]) assert.equal(parseChangeCard({ ...good, decline_label: value }).declineLabel, 'Decline');
  assert.equal(parseChangeCard({ ...good, decline_label: 'x'.repeat(60) }).declineLabel.length, 20, 'a long label is cut');
  assert.equal(outcomeLine('declined', '', 'watch_pr'), "Okay, I won't watch it.");
  assert.equal(outcomeLine('declined', '', 'delete'), 'Declined. Nothing was changed.');
  assert.ok(fs.readFileSync(new URL('./ChangeCard.tsx', import.meta.url), 'utf8').includes('>{card.declineLabel}</button>'));
});

test('a cloud task card is drawn, and a failed start never claims nothing happened', () => {
  const card = parseChangeCard({ ...good, action: 'start_cloud_task', apply_label: 'Start', rows: [{ label: 'Task', value: 'Do step 1.\n  Then test it.' }] });
  assert.equal(card?.rows[0].value, 'Do step 1.\n  Then test it.');
  const unsure = 'I could not tell whether it started.';
  assert.equal(outcomeLine('failed', unsure, 'start_cloud_task'), unsure);
  assert.match(outcomeLine('failed', '', 'start_cloud_task'), /could not tell whether it started/);
  assert.equal(outcomeLine('applied', 'The cloud task has started.', 'start_cloud_task'), 'The cloud task has started.');
  assert.match(outcomeLine('declined', '', 'start_cloud_task'), /No task was started/);
  const gone = outcomeLine('expired', '', 'start_cloud_task');      // a second press after a lost reply lands here, and the first may have started it
  assert.ok(/may be running/.test(gone) && !/no task was started/i.test(gone), gone);
});
