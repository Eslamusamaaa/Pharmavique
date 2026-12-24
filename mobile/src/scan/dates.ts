// Dates people type from a box or read from its code. Kept as "2027-03-31", shown as "31/03/2027".

const two = (n: number) => String(n).padStart(2, '0');

/** "31/3/2027", "2027-03-31", or "03/2027" as boxes print it (the last day of that month). */
export function parseDay(typed: string): string | null {
  const latin = typed.replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x660));
  if (!/^\s*\d{1,4}(\s*[/\-.\s]\s*\d{1,4}){1,2}\s*$/.test(latin)) return null;
  let parts: string[] = latin.match(/\d+/g) ?? [];
  if (parts[0].length === 4) parts = parts.reverse();
  const [y, m, d] = [...parts].reverse();
  if ((y.length !== 2 && y.length !== 4) || m.length > 2 || (d?.length ?? 0) > 2) return null;
  const year = y.length === 2 ? 2000 + Number(y) : Number(y);
  const month = Number(m);
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const day = d === undefined ? last : Number(d);
  if (year < 2000 || year > 2099 || month < 1 || month > 12 || day < 1 || day > last) return null;
  return `${year}-${two(month)}-${two(day)}`;
}

/** "31/03/2027", and whether that day has passed. */
export function showDay(day: string, today = new Date()): { text: string; passed: boolean } {
  const [y, m, d] = day.split('-');
  const now = `${today.getFullYear()}-${two(today.getMonth() + 1)}-${two(today.getDate())}`;
  return { text: `${d}/${m}/${y}`, passed: day < now };
}
