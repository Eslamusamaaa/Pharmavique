// What a barcode on a medicine box says. Saudi boxes carry a GS1 DataMatrix: the product number
// (GTIN), the expiry date, the batch and the serial number of that one box. Only the product number
// and the expiry date are taken from it. The serial number stays here: it is never kept or sent.

export type BoxCode = {
  gtin: string; // 14 digits
  expiry: string | null; // 2027-03-31; the last day of the month when the code names no day
};

const FNC1 = '\u001d'; // ends a field of free length
// The fields whose length GS1 fixes, by the first two digits (GS1 General Specifications, 7.8)
const FIXED: Record<string, number> = {
  '00': 18, '01': 14, '02': 14, '03': 14, '04': 16,
  '11': 6, '12': 6, '13': 6, '14': 6, '15': 6, '16': 6, '17': 6, '18': 6, '19': 6,
  '20': 2, '31': 8, '32': 8, '33': 8, '34': 8, '35': 8, '36': 8, '41': 14,
};

export function normalizeGtin(digits: string): string | null {
  if (!/^(\d{8}|\d{12,14})$/.test(digits) || !Number(digits)) return null;
  const number = digits.padStart(14, '0');
  const total = [...number.slice(0, 13)].reduce((sum, d, i) => sum + Number(d) * (i % 2 ? 1 : 3), 0);
  return (10 - (total % 10)) % 10 === Number(number[13]) ? number : null;
}

function expiryDate(yymmdd: string | undefined): string | null {
  if (!yymmdd || !/^\d{6}$/.test(yymmdd)) return null;
  const year = 2000 + Number(yymmdd.slice(0, 2));
  const month = Number(yymmdd.slice(2, 4));
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const day = Number(yymmdd.slice(4)) || last; // "00" is the whole month
  if (month < 1 || month > 12 || day > last) return null;
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

function fields(text: string): Record<string, string> {
  const found: Record<string, string> = {};
  if (text.startsWith('(')) {
    // some readers write the fields as people read them: (01)06281234567895(17)270331
    for (const [, key, value] of text.matchAll(/\((\d{2,4})\)([^(]*)/g)) found[key] ??= value.trim();
    return found;
  }
  let rest = text;
  while (rest) {
    if (rest.startsWith(FNC1)) {
      rest = rest.slice(1);
      continue;
    }
    const key = rest.slice(0, 2);
    const fixed = FIXED[key];
    const end = rest.indexOf(FNC1);
    const stop = fixed ? 2 + fixed : end < 0 ? rest.length : end;
    if (rest.length < stop) break; // cut short: a misread code
    found[key] ??= rest.slice(2, stop);
    rest = rest.slice(stop);
  }
  return found;
}

/** The product and expiry in a scanned code, or null when it is not a product's code. */
export function readBoxCode(raw: string): BoxCode | null {
  const text = raw
    .trim()
    .replace(/^\](d2|C1|Q3|e0)/, '') // the reader's own mark of a GS1 code
    .replaceAll('<GS>', FNC1); // how the web reader writes the end of a field
  const plain = normalizeGtin(text); // the line barcode: the number alone
  if (plain) return { gtin: plain, expiry: null };
  const found = fields(text);
  const gtin = found['01'] && normalizeGtin(found['01']);
  return gtin ? { gtin, expiry: expiryDate(found['17']) } : null;
}
