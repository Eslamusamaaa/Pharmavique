// The page a person prints for their doctor or pharmacist: a list of what they recorded and what the
// sources record about it. It is made here, on their own device, and is kept nowhere. Every value is
// escaped, because names are text that people and registries wrote.
import type { CurrentInteractions, HistoryFinding, SavedMedicine } from '@/api/me';

export const SEVERITY_AR: Record<string, string> = {
  major: 'شديد',
  moderate: 'متوسط',
  minor: 'بسيط',
  unknown: 'غير محدد',
};

type Sheet = {
  person: string | null; // a family member's name in the account; null: the account holder
  madeOn: Date;
  medicines: SavedMedicine[];
  allergies: string[];
  among: CurrentInteractions | null; // null: they could not be loaded, which is not "none"
};

const ESCAPES: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const text = (value: string) => value.replace(/[&<>"']/g, (ch) => ESCAPES[ch]);
const latin = (value: string) => `<bdi dir="ltr">${text(value)}</bdi>`;

function heading(ar: string, en: string): string {
  return `<h2>${ar} <span dir="ltr">${en}</span></h2>`;
}

function nameOf(m: SavedMedicine): string {
  return m.product?.trade_name_en || m.product?.trade_name_ar || m.register_number;
}

function medicineRow(m: SavedMedicine): string {
  const p = m.product;
  const about = p
    ? [p.ingredients.join(' + '), p.dosage_form_en].filter((v): v is string => !!v).map(latin).join(' · ')
    : 'ما عاد موجود في سجل الهيئة / <span dir="ltr">No longer in the registry</span>';
  const both = p?.trade_name_ar && p.trade_name_en && p.trade_name_ar !== p.trade_name_en;
  const arabic = both ? ` ${text(p.trade_name_ar ?? '')}` : '';
  const allergies = m.allergy_matches.map(
    (a) =>
      `<p class="flag">حساسية مسجّلة من ${latin(a.allergy)} / <span dir="ltr">Recorded allergy, matches ${text(a.ingredient)}</span></p>`,
  );
  return (
    `<li><strong>${latin(nameOf(m))}</strong>${arabic}<br><span class="small">${about} · ` +
    `رقم التسجيل ${latin(m.register_number)}</span>${allergies.join('')}</li>`
  );
}

function medicineList(items: SavedMedicine[]): string {
  return items.length ? `<ol>${items.map(medicineRow).join('')}</ol>` : '<p>ما فيه شي مسجّل / <span dir="ltr">None recorded in the app</span></p>';
}

function interactions(current: SavedMedicine[], among: CurrentInteractions | null): string {
  if (!among) return '<p class="flag">ما قدرنا نجيب التداخلات الحين / <span dir="ltr">Interactions could not be loaded</span></p>';
  if (current.length < 2) return '<p>ما فيه دوائين نقارن بينهم / <span dir="ltr">Not checked: fewer than two current medicines</span></p>';
  const names = new Map(current.map((m) => [m.register_number, nameOf(m)]));
  const name = (register: string) => names.get(register) ?? register;
  // one row for two ingredients: ten boxes of the same few would fill page after page
  const pairs = new Map<string, { finding: HistoryFinding; boxes: Set<string> }>();
  for (const f of among.findings) {
    const key = JSON.stringify([f.kind, [...f.ingredients].sort(), f.severity, f.source]);
    const pair = pairs.get(key) ?? { finding: f, boxes: new Set<string>() };
    pair.boxes.add(names.get(f.about_register_number ?? '') ?? f.about_register_number ?? '');
    pair.boxes.add(names.get(f.with_register_number) ?? f.with_name);
    pairs.set(key, pair);
  }
  const rows = [...pairs.values()].map(({ finding: f, boxes }) => {
    const kind =
      f.kind === 'duplicate_ingredient' ? 'نفس المادة الفعالة / <span dir="ltr">Same ingredient</span>' : 'تداخل مسجّل / <span dir="ltr">Interaction</span>';
    const severity = f.severity ? `${SEVERITY_AR[f.severity] ?? ''} ${latin(f.severity)}` : '-';
    return (
      `<tr><td>${[...boxes].filter(Boolean).map(latin).join('<br>')}</td><td>${kind}<br>` +
      `${latin(f.ingredients.join(' + '))}</td><td>${severity}</td><td>${f.source ? latin(f.source) : '-'}</td></tr>`
    );
  });
  const table = rows.length
    ? '<table><thead><tr><th>الأدوية</th><th>المسجّل</th><th>تصنيف المصدر</th><th>المصدر</th></tr></thead>' +
      `<tbody>${rows.join('')}</tbody></table>`
    : '<p>ما لقينا تداخل مسجّل / <span dir="ltr">No recorded interaction found</span></p>';
  const unjudged = among.unmatched.map((u) => `${u.ingredient} (${name(u.register_number)})`).join(', ');
  const skipped = among.not_compared.map(name).join(', ');
  return (
    table +
    (unjudged ? `<p>المصدر ما يقدر يحكم على / <span dir="ltr">The source cannot judge:</span> ${latin(unjudged)}</p>` : '') +
    (skipped ? `<p>ما دخلت في المقارنة / <span dir="ltr">Not compared:</span> ${latin(skipped)}</p>` : '') +
    '<p class="small">عدم ظهور تداخل ما يعني إن الجمع آمن. <span dir="ltr">No finding does not mean the combination is safe.</span></p>'
  );
}

function day(date: Date): string {
  const two = (n: number) => String(n).padStart(2, '0');
  return `${two(date.getDate())}/${two(date.getMonth() + 1)}/${date.getFullYear()}`;
}

export function doctorSheet({ person, madeOn, medicines, allergies, among }: Sheet): string {
  const current = medicines.filter((m) => m.status === 'current');
  const past = medicines.filter((m) => m.status === 'past');
  return (
    '<h1>ملخص الأدوية <span dir="ltr">Medicines summary</span></h1>' +
    '<p>الاسم / <span dir="ltr">Name:</span> <span class="line"></span></p>' +
    `<p>${person ? `القائمة باسم: ${text(person)} · ` : ''}التاريخ / <span dir="ltr">Date:</span> ${latin(day(madeOn))}</p>` +
    '<p class="small">سجّلها صاحب الحساب بنفسه، وما راجعها طبيب. الجرعات ما تنحفظ في التطبيق. ' +
    '<span dir="ltr">Entered by the account holder, not reviewed by a clinician. Doses are not kept in the app.</span></p>' +
    heading('الأدوية الحالية', 'Current medicines') +
    medicineList(current) +
    heading('أدوية سابقة', 'Past medicines') +
    medicineList(past) +
    heading('الحساسية', 'Allergies') +
    (allergies.length
      ? `<ul>${allergies.map((a) => `<li>${latin(a)}</li>`).join('')}</ul>`
      : '<p>ما فيه حساسية مسجّلة في التطبيق / <span dir="ltr">None recorded in the app</span></p>') +
    '<p class="small">المطابقة باسم المادة الفعالة بس، وحساسية الفصيلة ما تنحسب. ' +
    '<span dir="ltr">Matched by ingredient name only; class allergies are not covered.</span></p>' +
    heading('تداخلات مسجّلة بين الأدوية الحالية', 'Recorded interactions') +
    interactions(current, among) +
    '<p class="foot">معلومات للاطلاع فقط وليست نصيحة طبية، والقرار للطبيب أو الصيدلي. ' +
    '<span dir="ltr">For information only, not medical advice. The doctor or pharmacist decides. Pharmavique</span></p>'
  );
}
