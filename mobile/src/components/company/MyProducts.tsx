// منتجاتي: what the registry holds for one company: how many, their status and their prices.
import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import { getOverview } from '@/api/company';
import { ErrorLine, Pager, priceOf, priceText, Stat, useLoad } from '@/components/company/shared';
import { Card, Loading, Pill, Row, T } from '@/components/ui';
import { radius, useTheme } from '@/theme';

const PAGE = 50;
const NOTE =
  'الأرقام من سجل الهيئة (SFDA) حسب آخر تحديث، وما هي مبيعات ولا مخزون ولا طلب. الأسعار أسعار العبوة المسجّلة.';

export function MyProducts({ company }: { company: string }) {
  const { c } = useTheme();
  const [typed, setTyped] = useState('');
  const [query, setQuery] = useState('');
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(typed.trim());
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [typed]);
  const { data, error, loading } = useLoad(
    (signal) => getOverview(company, { q: query, offset, limit: PAGE }, signal),
    `${query}|${offset}`,
  );

  if (!data) return loading ? <Loading /> : <ErrorLine text={error} />;
  return (
    <View style={{ gap: 12 }}>
      <Row style={{ flexWrap: 'wrap', alignItems: 'stretch' }}>
        <Stat value={data.listed} label="دواء مسجّل" />
        <Stat value={data.ingredient_sets} label="مادة أو تركيبة" />
        <Stat value={data.withdrawn} label="مسحوب من السجل" />
        <Stat value={data.without_price} label="بدون سعر" />
      </Row>
      {data.price_ranges.map((r) => (
        <T key={`${r.currency_code}-${r.currency_basis}`} size={13.5} color={c.ink2}>
          السعر المسجّل للعبوة: {priceText(r)}
        </T>
      ))}
      <TextInput
        value={typed}
        onChangeText={setTyped}
        placeholder="ابحث في منتجاتك بالاسم أو المادة"
        placeholderTextColor={c.ink2}
        autoCorrect={false}
        autoCapitalize="none"
        style={[styles.input, { borderColor: c.ink2, color: c.ink, backgroundColor: c.sf }]}
      />
      <ErrorLine text={error} />
      {data.items.length === 0 ? (
        <T size={14} color={c.ink2}>
          ما فيه منتج بهذا الاسم.
        </T>
      ) : null}
      {data.items.map((p) => (
        <Pressable
          key={p.register_number}
          onPress={() => router.push({ pathname: '/drug/[register]', params: { register: p.register_number } })}
          accessibilityRole="button"
        >
          <Card style={{ gap: 4 }}>
            <T weight={700} latin align="left">
              {p.trade_name_en ?? p.trade_name_ar ?? p.register_number}
            </T>
            <T size={13} color={c.ink2} latin align="left">
              {p.strength} · {p.dosage_form}
            </T>
            <Row style={{ justifyContent: 'space-between' }}>
              <T size={14} weight={600}>
                {priceOf(p)}
              </T>
              {p.listing_status === 'listed' ? <Pill tone="ok" label="مسجّل" /> : <Pill tone="rd" label="مسحوب من السجل" />}
            </Row>
          </Card>
        </Pressable>
      ))}
      <Pager offset={offset} size={PAGE} total={data.matching} onMove={setOffset} />
      <T size={12.5} color={c.ink2}>
        {NOTE}
      </T>
    </View>
  );
}

const styles = StyleSheet.create({
  input: { minHeight: 48, borderWidth: 1, borderRadius: radius.md, paddingHorizontal: 14, fontSize: 15, textAlign: 'right' },
});
