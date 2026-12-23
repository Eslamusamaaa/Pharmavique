// وش تغيّر: what changed in the registry, for the chosen company or for the whole market.
import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, View } from 'react-native';

import { getRadar, type RadarItem } from '@/api/company';
import { Choice, currencyText, ErrorLine, money, useLoad } from '@/components/company/shared';
import { Card, H2, Loading, Row, T } from '@/components/ui';
import { useTheme } from '@/theme';

const DAYS = 90;
const LIMIT = 200;
const NOTE = 'التغييرات اللي انرصدت في السجل من أول تحديث للبيانات. تبيّن وش تغيّر، مو ليش.';

const KIND_AR: Record<RadarItem['kind'], string> = {
  added: 'دواء جديد في السجل',
  relisted: 'رجع للسجل',
  withdrawn: 'انسحب من السجل',
  price_changed: 'تغيّر السعر',
};
const KINDS = Object.keys(KIND_AR) as RadarItem['kind'][];

/** " · من 10.00 إلى 12.00 ريال (زيادة 20٪)" */
function change(i: RadarItem): string {
  if (i.kind !== 'price_changed' || !i.old_price || !i.new_price) return '';
  const [from, to] = [Number(i.old_price), Number(i.new_price)];
  const percent = from > 0 ? Math.round(((to - from) / from) * 100) : 0;
  const sign = percent ? ` (${percent > 0 ? 'زيادة' : 'نقص'} ${Math.abs(percent)}٪)` : '';
  return ` · من ${money(from)} إلى ${money(to)} ${currencyText(i.currency_code, i.currency_basis)}${sign}`;
}

export function Changes({ company }: { company: string }) {
  const { c } = useTheme();
  const [whole, setWhole] = useState(false);
  const [kind, setKind] = useState<RadarItem['kind'] | null>(null);
  const scope = whole ? null : company;
  const { data, error, loading } = useLoad(
    (signal) => getRadar(null, DAYS, signal, scope, LIMIT),
    `${scope ?? ''}`,
  );
  const count = (k: RadarItem['kind']) => data?.items.filter((i) => i.kind === k).length ?? 0;
  const shown = data?.items.filter((i) => kind === null || i.kind === kind) ?? [];
  const pickScope = (all: boolean) => {
    setWhole(all);
    setKind(null);
  };

  return (
    <View style={{ gap: 10 }}>
      <Row style={{ flexWrap: 'wrap' }}>
        <Choice label="شركتي" on={!whole} onPress={() => pickScope(false)} />
        <Choice label="السوق كله" on={whole} onPress={() => pickScope(true)} />
      </Row>
      <H2>آخر {DAYS} يوم</H2>
      <ErrorLine text={error} />
      {loading ? (
        <Loading />
      ) : data ? (
        <>
          {data.items.length === 0 ? (
            <T size={14} color={c.ink2}>
              {whole
                ? 'ما فيه تغييرات مسجّلة للحين. العدّ يبدأ من أول مرة انبنت فيها البيانات.'
                : 'ما تغيّر شي في منتجات شركتك خلال هذي المدة. شوف «السوق كله» عشان تعرف وش صار عند غيرك.'}
            </T>
          ) : (
            <Row style={{ flexWrap: 'wrap' }}>
              <Choice label={`الكل (${data.items.length})`} on={kind === null} onPress={() => setKind(null)} />
              {KINDS.filter((k) => count(k) > 0).map((k) => (
                <Choice key={k} label={`${KIND_AR[k]} (${count(k)})`} on={kind === k} onPress={() => setKind(k)} />
              ))}
            </Row>
          )}
          {data.items.length >= LIMIT ? (
            <T size={13} color={c.ink2}>
              هذي آخر {LIMIT} تغيير، وفيه أقدم منها.
            </T>
          ) : null}
          {shown.map((i) => (
            <Pressable
              key={`${i.register_number}-${i.occurred_at}-${i.kind}`}
              onPress={() => router.push({ pathname: '/drug/[register]', params: { register: i.register_number } })}
              accessibilityRole="button"
            >
              <Card style={{ gap: 4 }}>
                <T weight={700} latin align="left">
                  {i.trade_name_en ?? i.trade_name_ar ?? i.register_number}
                </T>
                <T size={14}>
                  {KIND_AR[i.kind]}
                  {change(i)}
                </T>
                {i.marketing_company && whole ? (
                  <T size={13} color={c.ink2} latin align="left">
                    {i.marketing_company}
                  </T>
                ) : null}
                <T size={12} color={c.ink2}>
                  {new Date(i.occurred_at).toLocaleDateString('ar-EG')}
                </T>
              </Card>
            </Pressable>
          ))}
        </>
      ) : null}
      <T size={12.5} color={c.ink2}>
        {NOTE}
      </T>
    </View>
  );
}
