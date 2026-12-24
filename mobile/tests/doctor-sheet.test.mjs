// npm test. The page a person prints for their doctor: what it says, and what it must never leave out.
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { doctorSheet } from '../src/lib/doctor-sheet.ts';

const product = (en, ingredients) => ({ trade_name_en: en, trade_name_ar: null, ingredients, dosage_form_en: 'Tablet', dosage_form_ar: 'قرص' });
const medicine = (register, en, ingredients, status = 'current', allergy_matches = []) => ({
  register_number: register, status, allergy_matches, product: en ? product(en, ingredients) : null,
});
const among = (more = {}) => ({ medicines: [], findings: [], unmatched: [], not_compared: [], ...more });
const sheet = (more = {}) =>
  doctorSheet({ person: null, madeOn: new Date(2026, 11, 24), medicines: [], allergies: [], among: among(), ...more });

const WARFARIN = medicine('1', 'WARFARIN 5', ['WARFARIN']);
const ASPIRIN = medicine('2', 'ASPIRIN 100', ['ASPIRIN'], 'current', [{ allergy: 'ASPIRIN', ingredient: 'ASPIRIN' }]);

test('current and past medicines are apart, and the date and whose list it is are on the page', () => {
  const html = sheet({ person: 'أمي', medicines: [WARFARIN, medicine('3', 'METFORMIN 500', ['METFORMIN'], 'past')] });
  assert.ok(html.indexOf('Current medicines') < html.indexOf('WARFARIN 5'));
  assert.ok(html.indexOf('WARFARIN 5') < html.indexOf('Past medicines'));
  assert.ok(html.indexOf('Past medicines') < html.indexOf('METFORMIN 500'));
  assert.ok(html.includes('أمي') && html.includes('24/12/2026'));
});

test('a recorded interaction shows both medicines, the severity as the source rates it, and the source', () => {
  const finding = {
    kind: 'interaction', severity: 'major', source: 'ddinter', ingredients: ['WARFARIN', 'ASPIRIN'],
    about_register_number: '1', with_register_number: '2', with_name: 'ASPIRIN 100',
  };
  const html = sheet({ medicines: [WARFARIN, ASPIRIN], among: among({ findings: [finding] }) });
  const part = html.slice(html.indexOf('Recorded interactions'));
  for (const shown of ['WARFARIN 5', 'ASPIRIN 100', 'major', 'ddinter']) assert.ok(part.includes(shown), shown);
});

test('one pair of ingredients is one row, however many boxes have them, and every box is named', () => {
  const pair = (a, b, ingredients, severity = 'moderate') => ({
    kind: 'interaction', severity, source: 'ddinter', ingredients, about_register_number: a, with_register_number: b, with_name: `box ${b}`,
  });
  const medicines = [WARFARIN, ASPIRIN, medicine('4', 'ASPIRIN 300', ['ASPIRIN'])];
  const findings = [
    pair('1', '2', ['WARFARIN', 'ASPIRIN'], 'major'),
    pair('4', '1', ['ASPIRIN', 'WARFARIN'], 'major'), // the same two, the other way round
    pair('1', '2', ['WARFARIN', 'CAFFEINE']),
  ];
  const html = sheet({ medicines, among: among({ findings }) });
  const rows = html.split('<tr>').slice(2);
  assert.equal(rows.length, 2);
  for (const box of ['WARFARIN 5', 'ASPIRIN 100', 'ASPIRIN 300']) assert.equal(rows[0].split(box).length, 2, box);
  assert.ok(!rows[1].includes('ASPIRIN 300'));
});

test('a name that is the same in both languages is written once', () => {
  const same = medicine('5', 'FUSIX 40MG', ['FUROSEMIDE']);
  same.product.trade_name_ar = 'FUSIX 40MG';
  assert.equal(sheet({ medicines: [same] }).split('FUSIX 40MG').length, 2);
});

test('an allergy that matches a medicine is said beside that medicine', () => {
  const html = sheet({ medicines: [WARFARIN, ASPIRIN], allergies: ['ASPIRIN'] });
  assert.equal(html.split('Recorded allergy').length, 2);
  assert.ok(html.indexOf('Recorded allergy') > html.indexOf('ASPIRIN 100'));
});

test('nothing found, not checked and could not be loaded are three different sentences', () => {
  const two = { medicines: [WARFARIN, ASPIRIN] };
  const none = sheet({ ...two });
  const failed = sheet({ ...two, among: null });
  const one = sheet({ medicines: [WARFARIN] });
  assert.ok(none.includes('does not mean the combination is safe'));
  assert.ok(failed.includes('could not be loaded') && !failed.includes('does not mean the combination is safe'));
  assert.ok(one.includes('fewer than two') && !one.includes('does not mean the combination is safe'));
});

test('what the source cannot judge and what was not compared is named', () => {
  const html = sheet({
    medicines: [WARFARIN, ASPIRIN, medicine('9', null, [])],
    among: among({ unmatched: [{ register_number: '2', ingredient: 'CAFFEINE' }], not_compared: ['9'] }),
  });
  assert.ok(html.includes('CAFFEINE'));
  assert.ok(html.slice(html.indexOf('Not compared:')).includes('>9<'));
});

test('no allergy recorded is never written as no allergy', () => {
  assert.ok(sheet().includes('None recorded in the app'));
});

test('a name cannot put its own markup in the page', () => {
  const html = sheet({ person: '<img src=x onerror=alert(1)>', allergies: ['"><script>x</script>'], medicines: [medicine('<b>', 'A & <i>B</i>', ['<u>'])] });
  assert.ok(!/<img|<script|<i>B|<u>/.test(html));
  assert.ok(html.includes('A &amp; &lt;i&gt;B'));
});
