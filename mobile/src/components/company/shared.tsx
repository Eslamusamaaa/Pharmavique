// Shared by the company tabs: loading, paging, and how a price and its currency are written.
import { useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { arabicCompanyError, type CompanyProduct, type PriceRange } from '@/api/company';
import { Row, T } from '@/components/ui';
import { radius, useTheme } from '@/theme';

const BASIS_AR: Record<string, string> = {
  source_stated: 'العملة مذكورة في المصدر',
  owner_assumption: 'العملة افتراض منّا',
  unconfirmed: 'العملة غير مؤكدة',
};

/** "15.100000" from the API reads as "15.10". */
export function money(amount: string | number): string {
  const n = Number(amount);
  return Number.isFinite(n) ? n.toFixed(2) : String(amount);
}

export function currencyText(code: string | null, basis: string | null): string {
  if (code !== 'SAR') return code ?? 'العملة غير مذكورة';
  return basis === 'source_stated' ? 'ريال' : 'ريال (افتراضي)';
}

export function priceOf(p: CompanyProduct): string {
  return p.price === null ? 'بدون سعر مسجّل' : `${money(p.price)} ${currencyText(p.currency_code, p.currency_basis)}`;
}

export function rangeText(r: PriceRange): string {
  const range = r.lowest === r.highest ? money(r.lowest) : `من ${money(r.lowest)} إلى ${money(r.highest)}`;
  return `${range} ${currencyText(r.currency_code, r.currency_basis)}`;
}

export function priceText(r: PriceRange): string {
  const range = r.lowest === r.highest ? money(r.lowest) : `${money(r.lowest)} – ${money(r.highest)}`;
  return `${range} ${r.currency_code ?? ''} (${r.count} دواء) · ${BASIS_AR[r.currency_basis] ?? r.currency_basis}`;
}

/** Runs `load` whenever `key` changes; the last answer stays on screen while the next one loads. */
export function useLoad<R>(load: (signal: AbortSignal) => Promise<R>, key: string) {
  const [data, setData] = useState<R | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const latest = useRef(load);
  latest.current = load;
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    latest
      .current(controller.signal)
      .then((found) => !controller.signal.aborted && setData(found))
      .catch((e: unknown) => !controller.signal.aborted && setError(arabicCompanyError(e)))
      .finally(() => !controller.signal.aborted && setLoading(false));
    return () => controller.abort();
  }, [key]);
  return { data, error, loading };
}

export function ErrorLine({ text }: { text: string | null }) {
  const { c } = useTheme();
  if (!text) return null;
  return (
    <T size={14} color={c.rd} align="center">
      {text}
    </T>
  );
}

export function Choice({ label, on, onPress }: { label: string; on: boolean; onPress: () => void }) {
  const { c } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      style={[styles.choice, { borderColor: c.pr, backgroundColor: on ? c.pr : 'transparent' }]}
      accessibilityRole="button"
      aria-selected={on}
    >
      <T size={14} weight={600} color={on ? c.prt : c.pr}>
        {label}
      </T>
    </Pressable>
  );
}

/** One number and what it counts. */
export function Stat({ value, label }: { value: number; label: string }) {
  const { c } = useTheme();
  return (
    <View style={[styles.stat, { backgroundColor: c.prs }]}>
      <T size={22} weight={700} color={c.pr} align="center">
        {value}
      </T>
      <T size={12.5} color={c.ink2} align="center">
        {label}
      </T>
    </View>
  );
}

export function Pager({
  offset,
  size,
  total,
  onMove,
}: {
  offset: number;
  size: number;
  total: number;
  onMove: (offset: number) => void;
}) {
  const { c } = useTheme();
  if (total <= size) return null;
  const last = Math.min(offset + size, total);
  return (
    <Row style={{ justifyContent: 'space-between' }}>
      <Pressable
        disabled={offset === 0}
        onPress={() => onMove(Math.max(0, offset - size))}
        style={[styles.page, { opacity: offset === 0 ? 0.35 : 1 }]}
        accessibilityRole="button"
      >
        <T weight={600} color={c.pr}>
          السابق
        </T>
      </Pressable>
      <T size={13} color={c.ink2}>
        {offset + 1} إلى {last} من {total}
      </T>
      <Pressable
        disabled={last >= total}
        onPress={() => onMove(offset + size)}
        style={[styles.page, { opacity: last >= total ? 0.35 : 1 }]}
        accessibilityRole="button"
      >
        <T weight={600} color={c.pr}>
          التالي
        </T>
      </Pressable>
    </Row>
  );
}

const styles = StyleSheet.create({
  choice: { minHeight: 40, paddingHorizontal: 14, borderRadius: radius.pill, borderWidth: 1.5, justifyContent: 'center' },
  stat: { flexGrow: 1, flexBasis: 78, borderRadius: radius.md, paddingVertical: 10, paddingHorizontal: 8 },
  page: { minHeight: 44, paddingHorizontal: 14, justifyContent: 'center' },
});
