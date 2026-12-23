// Company screen: the chosen company's products, what changed, and its rivals; then the market map of
// any ingredient and its thin or missing strengths and forms. Registry rows only: there are no sales
// or demand figures.
import { router, useLocalSearchParams } from 'expo-router';
import { ArrowRightIcon } from '@/components/icons';
import { useCallback, useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import {
  arabicCompanyError,
  getGaps,
  getMarketMap,
  type Gaps,
  type MarketMap,
} from '@/api/company';
import { searchIngredients } from '@/api/me';
import { Changes } from '@/components/company/Changes';
import { CompanyPicker } from '@/components/company/CompanyPicker';
import { MyProducts } from '@/components/company/MyProducts';
import { Rivals } from '@/components/company/Rivals';
import { Choice, priceText } from '@/components/company/shared';
import { Card, DisclaimerBar, H2, Loading, Message, Pill, Row, T } from '@/components/ui';
import { useWide } from '@/lib/layout';
import { useAccount } from '@/state/auth';
import { saveCompany, useCompany } from '@/state/company';
import { radius, useTheme } from '@/theme';

type Tab = 'products' | 'changes' | 'rivals' | 'market' | 'gaps';

const TABS: { key: Tab; label: string }[] = [
  { key: 'products', label: 'منتجاتي' },
  { key: 'changes', label: 'وش تغيّر' },
  { key: 'rivals', label: 'منافسيني' },
  { key: 'market', label: 'خريطة السوق' },
  { key: 'gaps', label: 'الفجوات' },
];

// The notes under each tab, in the app's language (the API's own notes are in English).
const NOTE_MARKET =
  'الأرقام من سجل الهيئة (SFDA) حسب آخر تحديث، وما هي مبيعات ولا مخزون ولا طلب. الأسعار أسعار العبوة المسجّلة، والعبوات تختلف.';
const NOTE_GAPS =
  'الخانة الضعيفة فيها شركات مسجّلة قليلة. الخانة الناقصة تركيز وشكل موجودين لهذي المادة لكن ما اجتمعوا أبد، وممكن ما يكون لها معنى طبي أو نظامي. وما تقول شي عن الطلب.';

export default function Company() {
  const { c } = useTheme();
  const { account } = useAccount();
  const params = useLocalSearchParams<{ tab?: Tab }>();
  const { company, ready } = useCompany();
  const [picking, setPicking] = useState(false);
  const wide = useWide();
  const [tab, setTab] = useState<Tab>(TABS.find((t) => t.key === params.tab)?.key ?? 'products');
  const [typed, setTyped] = useState('');
  const [ingredient, setIngredient] = useState('');
  const [options, setOptions] = useState<string[]>([]);
  const [market, setMarket] = useState<MarketMap | null>(null);
  const [gaps, setGaps] = useState<Gaps | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (typed.trim().length < 2) {
      setOptions([]);
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => searchIngredients(typed.trim(), controller.signal).then(setOptions), 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [typed]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (tab === 'market' && ingredient) setMarket(await getMarketMap(ingredient));
      else if (tab === 'gaps' && ingredient) setGaps(await getGaps(ingredient));
    } catch (e) {
      setError(arabicCompanyError(e));
    } finally {
      setLoading(false);
    }
  }, [tab, ingredient]);

  useEffect(() => {
    if (account) load();
  }, [account, load]);

  const header = (
    <View style={styles.topBar}>
      <Pressable
        onPress={() => (router.canGoBack() ? router.back() : router.replace('/account'))}
        style={styles.iconBtn}
        accessibilityLabel="رجوع"
      >
        <ArrowRightIcon size={24} color={c.ink} />
      </Pressable>
      <T size={17} weight={700} style={{ flex: 1 }}>
        شاشة الشركات
      </T>
    </View>
  );

  if (account === null) {
    return (
      <SafeAreaView style={{ flex: 1, backgroundColor: c.bg }}>
        {header}
        <Message
          title="هذي الشاشة لحسابات الشركات"
          detail="سجّل الدخول بحساب شركة أو مخزن أدوية."
          action={
            <Pressable onPress={() => router.push('/sign-in')} style={[styles.main, { backgroundColor: c.pr }]}>
              <T weight={700} color={c.prt}>
                تسجيل الدخول
              </T>
            </Pressable>
          }
        />
      </SafeAreaView>
    );
  }

  const choose = (name: string) => {
    setTyped('');
    setOptions([]);
    setIngredient(name);
  };

  const byIngredient = tab === 'market' || tab === 'gaps';
  // the first three tabs are about one company: without one, choosing it comes first
  const choosing = picking || (ready && company === null && !byIngredient);
  const waiting = account === undefined || !ready;
  const mine = waiting || choosing ? null : company;
  const pick = (name: string) => {
    saveCompany(name);
    setPicking(false);
    if (byIngredient) setTab('products');
  };

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.bg }}>
      {header}
      <DisclaimerBar />
      <ScrollView contentContainerStyle={[styles.content, wide && styles.wide]} keyboardShouldPersistTaps="handled">
        {company && !choosing ? (
          <Card style={styles.mine}>
            <View style={{ flex: 1 }}>
              <T size={12.5} color={c.ink2}>
                شركتك
              </T>
              <T weight={700} latin align="right">
                {company}
              </T>
            </View>
            <Choice label="تغيير" on={false} onPress={() => setPicking(true)} />
          </Card>
        ) : null}
        <Row gap={8} style={{ flexWrap: 'wrap' }}>
          {TABS.map((t) => (
            <Choice
              key={t.key}
              label={t.label}
              on={tab === t.key}
              onPress={() => {
                setPicking(false);
                setTab(t.key);
              }}
            />
          ))}
        </Row>

        {waiting ? <Loading /> : null}
        {!waiting && choosing ? (
          <CompanyPicker onPick={pick} onCancel={company ? () => setPicking(false) : undefined} />
        ) : null}
        {mine && tab === 'products' ? <MyProducts key={mine} company={mine} /> : null}
        {mine && tab === 'changes' ? <Changes key={mine} company={mine} /> : null}
        {mine && tab === 'rivals' ? <Rivals key={mine} company={mine} /> : null}
        {byIngredient && !picking ? (
          <>
            <TextInput
              value={typed}
              onChangeText={setTyped}
              placeholder={ingredient ? `المادة الفعالة: ${ingredient}` : 'اكتب أول حروف المادة الفعالة (بالإنجليزي)'}
              placeholderTextColor={c.ink2}
              autoCapitalize="characters"
              autoCorrect={false}
              style={[styles.input, { borderColor: c.ink2, color: c.ink, backgroundColor: c.sf }]}
            />
            {options.map((name) => (
              <Pressable key={name} onPress={() => choose(name)} style={[styles.option, { borderColor: c.ink2 }]}>
                <T latin align="left">
                  {name}
                </T>
              </Pressable>
            ))}

            {error ? (
              <T size={14} color={c.rd} align="center">
                {error}
              </T>
            ) : null}
            {loading ? <Loading /> : null}
            {!ingredient ? (
              <T size={14} color={c.ink2}>
                اختر مادة فعالة عشان تشوف الأرقام.
              </T>
            ) : null}

            {tab === 'market' && market && ingredient ? <MarketView data={market} /> : null}
            {tab === 'gaps' && gaps && ingredient ? <GapsView data={gaps} /> : null}
          </>
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

function MarketView({ data }: { data: MarketMap }) {
  const { c } = useTheme();
  return (
    <View style={{ gap: 12 }}>
      <Card style={{ gap: 4 }}>
        <T size={13} color={c.ink2} latin align="left">
          {data.ingredient}
        </T>
        <T weight={700}>
          {data.listed} دواء مسجّل · {data.makers} شركة · {data.withdrawn} مسحوب
        </T>
      </Card>
      {data.top_makers.length > 0 ? (
        <View style={{ gap: 6 }}>
          <H2>أكثر الشركات تسجيلًا</H2>
          {data.top_makers.map((m) => (
            <Row key={m.name} style={{ justifyContent: 'space-between' }}>
              <T size={14} latin style={{ flex: 1 }} align="left">
                {m.name}
              </T>
              <T size={14} weight={700}>
                {m.count}
              </T>
            </Row>
          ))}
        </View>
      ) : null}
      {data.groups.map((g) => (
        <Card key={g.ingredients.join('+')} style={{ gap: 6 }}>
          <T weight={700} latin align="left">
            {g.ingredients.join(' + ')}
          </T>
          <T size={14}>
            {g.listed} مسجّل · {g.makers} شركة · {g.withdrawn} مسحوب
          </T>
          {g.price_ranges.map((r) => (
            <T key={`${r.currency_code}-${r.currency_basis}`} size={13} color={c.ink2}>
              السعر المسجّل للعبوة: {priceText(r)}
            </T>
          ))}
          <T size={13} color={c.ink2}>
            الأشكال: {g.forms.map((f) => `${f.name} (${f.count})`).join('، ') || 'غير مذكور'}
          </T>
          <T size={13} color={c.ink2}>
            التركيزات: {g.strengths.map((s) => `${s.name} (${s.count})`).join('، ') || 'غير مذكور'}
          </T>
        </Card>
      ))}
      <T size={12.5} color={c.ink2}>
        {NOTE_MARKET}
      </T>
    </View>
  );
}

function GapsView({ data }: { data: Gaps }) {
  const { c } = useTheme();
  const thin = data.cells.filter((x) => x.thin);
  return (
    <View style={{ gap: 12 }}>
      <H2>تركيزات وأشكال قليلة الشركات</H2>
      {thin.length === 0 ? (
        <T size={14} color={c.ink2}>
          ما فيه تركيز وشكل عدد شركاته {data.thin_at} أو أقل.
        </T>
      ) : (
        thin.slice(0, 40).map((x) => (
          <Card key={`${x.strength}-${x.dosage_form}`} style={{ gap: 4 }}>
            <T weight={700} latin align="left">
              {x.strength}
            </T>
            <T size={14} latin align="left">
              {x.dosage_form}
            </T>
            <Pill tone="wn" label={`${x.makers} شركة · ${x.products} دواء`} />
          </Card>
        ))
      )}
      {data.missing.length > 0 ? (
        <View style={{ gap: 6 }}>
          <H2>تركيز وشكل موجودان لكن ليسا معًا</H2>
          {data.missing.slice(0, 40).map((m) => (
            <T key={`${m.strength}-${m.dosage_form}`} size={13.5} latin align="left">
              {m.strength} · {m.dosage_form}
            </T>
          ))}
        </View>
      ) : null}
      <T size={12.5} color={c.ink2}>
        {NOTE_GAPS}
      </T>
    </View>
  );
}

const styles = StyleSheet.create({
  topBar: { height: 52, flexDirection: 'row-reverse', alignItems: 'center', gap: 8, paddingHorizontal: 8 },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  content: { padding: 16, gap: 14, paddingBottom: 80 },
  main: { minHeight: 48, paddingHorizontal: 24, borderRadius: radius.md, justifyContent: 'center' },
  wide: { maxWidth: 1100, width: '100%', alignSelf: 'center' },
  mine: { flexDirection: 'row-reverse', alignItems: 'center', gap: 10 },
  input: { minHeight: 48, borderWidth: 1, borderRadius: radius.md, paddingHorizontal: 14, fontSize: 15, textAlign: 'left' },
  option: { minHeight: 44, borderWidth: 1, borderRadius: radius.md, paddingHorizontal: 14, justifyContent: 'center' },
});
