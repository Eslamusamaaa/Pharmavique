// npm test. The numbers are made for these tests; only their check digits matter.
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { normalizeGtin, readBoxCode } from '../src/scan/gs1.ts';

const GTIN = '06281234567895';
const GS = '\u001d';
const BOX = { gtin: GTIN, expiry: '2027-03-31' };

test('reads the product and the expiry, whatever order the fields are in', () => {
  assert.deepEqual(readBoxCode(`01${GTIN}17270331` + `10AB12${GS}21SERIAL9`), BOX);
  assert.deepEqual(readBoxCode(`01${GTIN}21SERIAL9${GS}17270331` + '10AB12'), BOX);
  assert.deepEqual(readBoxCode(`${GS}01${GTIN}10AB12${GS}17270331${GS}21SERIAL9`), BOX);
});

test('reads what other readers write', () => {
  assert.deepEqual(readBoxCode(`]d201${GTIN}17270331`), BOX);
  assert.deepEqual(readBoxCode(`(01)${GTIN}(17)270331(10)AB12(21)SERIAL9`), BOX);
  assert.deepEqual(readBoxCode(`01${GTIN}21SERIAL9<GS>17270331` + '10AB12'), BOX);
});

test('never gives back the serial number or the batch', () => {
  const read = JSON.stringify(readBoxCode(`01${GTIN}17270331` + `10BATCH7${GS}21SERIAL9`));
  assert.ok(!read.includes('SERIAL9') && !read.includes('BATCH7'));
});

test('a serial number that looks like an expiry date is not one', () => {
  assert.deepEqual(readBoxCode(`01${GTIN}21` + '17991231'), { gtin: GTIN, expiry: null });
});

test('a month without a day is its last day, and an impossible date is none', () => {
  assert.equal(readBoxCode(`01${GTIN}17280200`)?.expiry, '2028-02-29');
  assert.equal(readBoxCode(`01${GTIN}17271331`)?.expiry, null);
  assert.equal(readBoxCode(`01${GTIN}17270231`)?.expiry, null);
});

test('the line barcode is the number alone', () => {
  assert.deepEqual(readBoxCode('6281234567895'), { gtin: GTIN, expiry: null });
});

test('other codes and misread numbers are nothing', () => {
  for (const raw of ['', 'https://example.com', '01062812345678', `01${GTIN.slice(0, 13)}4`, '6281234567894', '0000000000000'])
    assert.equal(readBoxCode(raw), null, raw);
  assert.equal(normalizeGtin('123'), null);
});
