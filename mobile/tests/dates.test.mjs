import assert from 'node:assert/strict';
import { test } from 'node:test';

import { parseDay, showDay } from '../src/scan/dates.ts';

test('a date is read the ways people and boxes write it', () => {
  for (const typed of ['31/3/2027', '31-03-2027', '31.03.27', ' 31 3 2027 ', '2027-03-31', '٣١/٣/٢٠٢٧', '03/2027', '3/27', '2027/03'])
    assert.equal(parseDay(typed), '2027-03-31', typed);
  assert.equal(parseDay('02/2028'), '2028-02-29');
});

test('what is not a date is refused, never guessed', () => {
  for (const typed of ['', '2027', '31/2/2027', '13/2027', '0/2027', '1/1/1999', '31/3/207', 'مارس 2027', '1/2/3/2027', '31/3/2027x'])
    assert.equal(parseDay(typed), null, typed);
});

test('a day is over only after it', () => {
  assert.deepEqual(showDay('2027-03-31', new Date(2027, 2, 31, 23)), { text: '31/03/2027', passed: false });
  assert.equal(showDay('2027-03-31', new Date(2027, 3, 1)).passed, true);
});
