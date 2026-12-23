// منافسيني: who else sells the same ingredients, strength and form, and at what registered price.
// Packs differ and their size is not compared, so no product is called cheaper than another.
import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { getRivals, type CompanyProduct, type RivalCell } from '@/api/company';
import { ErrorLine, Pager, priceOf, rangeText, Stat, useLoad } from '@/components/company/shared';
import { Card, H2, Loading, Pill, Row, T } from '@/components/ui';
import { useTheme } from '@/theme';

const PAGE = 20;
const FIRST = 3; // rivals shown before "أظهر الباقي"
const NOTE =
  'المنافس هنا دواء مسجّل بنفس المواد الفعالة ونفس التركيز ونفس الشكل مثل ما هي مكتوبة في السجل. هذا ما يعني إن واحد يغني عن الثاني. الأسعار أسعار العبوة المسجّلة، وأحجام العبوات تختلف.';

export function Rivals({ company }: { company: string }) {
  const { c } = useTheme();
  const [offset, setOffset] = useState(0);
  const { data, error, loading } = useLoad(
    (signal) => getRivals(company, { offset, limit: PAGE }, signal),
    `${offset}`,
  );
  if (!data) return loading ? <Loading /> : <ErrorLine text={error} />;
  return (
    <View style={{ gap: 12 }}>
      <Row style={{ flexWrap: 'wrap', alignItems: 'stretch' }}>
        <Stat value={data.count - data.alone} label="تركيز وشكل لك فيه منافس" />
        <Stat value={data.alone} label="ما يسجّله غيرك" />
        <Stat value={data.not_compared} label="ما انقارن: السجل ما يذكر تركيزه أو شكله" />
      </Row>
      {data.top_rivals.length > 0 && offset === 0 ? (
        <Card style={{ gap: 6 }}>
          <H2>أكثر الشركات اللي تقابلها</H2>
          {data.top_rivals.map((r) => (
            <Row key={r.name} style={{ justifyContent: 'space-between' }}>
              <T size={14} latin style={{ flex: 1 }} align="left">
                {r.name}
              </T>
              <T size={13} color={c.ink2}>
                في {r.count} صنف
              </T>
            </Row>
          ))}
        </Card>
      ) : null}
      <ErrorLine text={error} />
      {data.items.map((cell) => (
        <Cell key={`${cell.strength}|${cell.dosage_form}`} cell={cell} />
      ))}
      <Pager offset={offset} size={PAGE} total={data.count} onMove={setOffset} />
      <T size={12.5} color={c.ink2}>
        {NOTE}
      </T>
    </View>
  );
}

function Cell({ cell }: { cell: RivalCell }) {
  const { c } = useTheme();
  const [open, setOpen] = useState(false);
  const rivals = open ? cell.rivals : cell.rivals.slice(0, FIRST);
  const hidden = cell.rivals_total - cell.rivals.length;
  return (
    <Card style={{ gap: 6 }}>
      <T weight={700} latin align="left">
        {cell.strength}
      </T>
      <T size={13} color={c.ink2} latin align="left">
        {cell.dosage_form}
      </T>
      <T size={13} weight={700} color={c.pr}>
        منتجك
      </T>
      {cell.my_products.map((p) => (
        <Line key={p.register_number} product={p} />
      ))}
      {cell.companies === 0 ? (
        <Pill tone="ok" label="ما فيه شركة ثانية مسجّلة نفس التركيز والشكل" />
      ) : (
        <>
          <T size={13} weight={700} color={c.pr}>
            المنافسين: {cell.companies} شركة
            {cell.rival_prices.map((r) => ` · ${rangeText(r)}`).join('')}
          </T>
          {rivals.map((p) => (
            <Line key={p.register_number} product={p} withCompany />
          ))}
          {cell.rivals.length > FIRST ? (
            <Pressable onPress={() => setOpen(!open)} style={styles.more} accessibilityRole="button">
              <T weight={600} color={c.pr}>
                {open ? 'أخفِ الباقي' : `أظهر الباقي (${cell.rivals.length - FIRST})`}
              </T>
            </Pressable>
          ) : null}
          {open && hidden > 0 ? (
            <T size={13} color={c.ink2}>
              وفيه {hidden} دواء غيرها. تلقاها كلها في البحث باسم المادة.
            </T>
          ) : null}
        </>
      )}
    </Card>
  );
}

function Line({ product, withCompany }: { product: CompanyProduct; withCompany?: boolean }) {
  const { c } = useTheme();
  return (
    <Pressable
      onPress={() => router.push({ pathname: '/drug/[register]', params: { register: product.register_number } })}
      style={styles.line}
      accessibilityRole="button"
    >
      <View style={{ flex: 1 }}>
        <T size={14} latin align="left">
          {product.trade_name_en ?? product.trade_name_ar ?? product.register_number}
        </T>
        {withCompany && product.marketing_company ? (
          <T size={12.5} color={c.ink2} latin align="left">
            {product.marketing_company}
          </T>
        ) : null}
      </View>
      <T size={13.5} weight={600}>
        {priceOf(product)}
      </T>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  line: { minHeight: 44, flexDirection: 'row-reverse', alignItems: 'center', gap: 10 },
  more: { minHeight: 44, justifyContent: 'center' },
});
