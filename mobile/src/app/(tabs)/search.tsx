// B3 · Search results and B4 · Search while typing (pharmavique-wireframes/PvB1.dc.html, PvB3.dc.html)
import { router, useLocalSearchParams } from 'expo-router';
import {
  ArrowRightIcon,
  CameraIcon,
  CaretDownIcon,
  ClockCounterClockwiseIcon,
  MagnifyingGlassIcon,
  MicrophoneIcon,
  SortDescendingIcon,
  WarningIcon,
  XCircleIcon,
  XIcon,
} from '@/components/icons';
import { useEffect, useMemo, useRef, useState, type ComponentRef } from 'react';
import { FlatList, Linking, Modal, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import {
  displayName,
  fold,
  getNameWarnings,
  friendlyError,
  isWeak,
  searchDrugs,
  smartSearch,
  type Product,
  type SearchHit,
  type SmartHit,
  type SmartSearchResult,
} from '@/api/client';
import { DrugPicture } from '@/components/DrugPicture';
import { Card, DisclaimerBar, Loading, Message, Pill, Row, T } from '@/components/ui';
import { useAccount } from '@/state/auth';
import { useRecentActions, useRecents } from '@/state/recents';
import { useRole } from '@/state/role';
import { cardShadow, fonts, radius, useTheme } from '@/theme';

type Results = { kind: 'idle' } | { kind: 'loading' } | { kind: 'done'; hits: SearchHit[] } | { kind: 'error'; detail: string };
type FilterKey = 'form' | 'company' | 'legal';
// A result of either search: the smart one adds why it was found
type Hit = Product & Partial<Pick<SmartHit, 'why' | 'ingredient' | 'source'>>;
type Smart = 'idle' | 'loading' | SmartSearchResult;

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: 'form', label: 'الشكل الدوائي' },
  { key: 'company', label: 'الشركة' },
  { key: 'legal', label: 'الحالة النظامية' },
];

const LEGAL_AR: Record<string, string> = { OTC: 'بدون روشتة طبية', Prescription: 'بروشتة طبية' };

function valueOf(hit: Product, key: FilterKey): string | null {
  if (key === 'form') return hit.dosage_form_ar ?? hit.dosage_form_en;
  if (key === 'company') return hit.marketing_company;
  return hit.legal_status ? LEGAL_AR[hit.legal_status] ?? hit.legal_status : null;
}

/** "Did you mean": shown only when no result name contains what was typed (a misspelling). */
function didYouMean(hits: SearchHit[], query: string): string | null {
  const q = fold(query);
  if (!hits.length || q.length < 3) return null;
  const contains = hits.some((h) =>
    [h.trade_name_ar, h.trade_name_en, ...h.ingredients].some((n) => n && fold(n).includes(q)),
  );
  if (contains) return null;
  const top = hits[0];
  const name = top.trade_name_ar ?? top.trade_name_en;
  return name ? name.split(/\s+/)[0] : null;
}

export default function Search() {
  const { c } = useTheme();
  // `compare` asks for the first drug of a comparison, `compareWith` holds it and asks for the second
  const params = useLocalSearchParams<{
    q?: string;
    focus?: string;
    voice?: string;
    compare?: string;
    compareWith?: string;
  }>();
  const [text, setText] = useState(params.q ?? '');
  const [submitted, setSubmitted] = useState(params.q ?? '');
  const [focused, setFocused] = useState(!params.q);
  const [suggestions, setSuggestions] = useState<SearchHit[]>([]);
  const [results, setResults] = useState<Results>({ kind: 'idle' });
  const [filters, setFilters] = useState<Partial<Record<FilterKey, string>>>({});
  const [openFilter, setOpenFilter] = useState<FilterKey | null>(null);
  const input = useRef<ComponentRef<typeof TextInput>>(null);
  const recents = useRecents();
  const { add, remove } = useRecentActions();
  const { account } = useAccount();
  const [smart, setSmart] = useState<Smart>('idle');
  const { role } = useRole();
  const [warnings, setWarnings] = useState<Record<string, string>>({}); // register number -> names

  useEffect(() => {
    if (params.q) {
      setText(params.q);
      setSubmitted(params.q);
      setFocused(false);
    }
  }, [params.q]);

  // B4: suggestions while typing
  useEffect(() => {
    const q = text.trim();
    if (!focused || !q) {
      setSuggestions([]);
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      searchDrugs(q, controller.signal, 4)
        .then((r) => setSuggestions(r.results))
        .catch(() => setSuggestions([]));
    }, 200);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [text, focused]);

  // B3: results of the submitted query
  useEffect(() => {
    const q = submitted.trim();
    if (!q) {
      setResults({ kind: 'idle' });
      return;
    }
    const controller = new AbortController();
    setResults({ kind: 'loading' });
    setFilters({});
    searchDrugs(q, controller.signal, 30)
      .then((r) => setResults({ kind: 'done', hits: r.results }))
      .catch((e: unknown) => {
        if ((e as Error).name !== 'AbortError') setResults({ kind: 'error', detail: friendlyError(e) });
      });
    return () => controller.abort();
  }, [submitted]);

  // When the name search finds nothing good, a signed-in person gets the smart search: health
  // sites name the active ingredients for a need or a foreign brand, then the registry is searched
  // by them. A failure keeps the quick results.
  useEffect(() => {
    setSmart('idle');
    if (results.kind !== 'done' || !account || !isWeak(results.hits)) return;
    const controller = new AbortController();
    setSmart('loading');
    smartSearch(submitted.trim(), controller.signal, 20)
      .then((r) => !controller.signal.aborted && setSmart(r))
      .catch(() => !controller.signal.aborted && setSmart('idle'));
    return () => controller.abort();
  }, [results, account, submitted]);

  const submit = (q: string) => {
    const query = q.trim();
    if (!query) return;
    setText(query);
    setSubmitted(query);
    setFocused(false);
    input.current?.blur();
    add({ ar: query, en: null, register: null, query });
  };

  const comparing = Boolean(params.compare || params.compareWith);
  const endCompare = () => router.setParams({ compare: undefined, compareWith: undefined });

  /** Takes the drug into the comparison being made; false when there is none. */
  const pickForCompare = (register: string): boolean => {
    if (params.compareWith) {
      if (params.compareWith === register) return true; // a drug is not compared with itself
      endCompare(); // this tab stays mounted: the next search opens drugs again
      router.push({ pathname: '/compare', params: { a: params.compareWith, b: register } });
      return true;
    }
    if (!params.compare) return false;
    router.setParams({ compare: undefined, compareWith: register });
    setText('');
    setSubmitted('');
    input.current?.focus();
    setFocused(true);
    return true;
  };

  const openDrug = (hit: Product) => {
    if (pickForCompare(hit.register_number)) return;
    add({ ar: displayName(hit), en: hit.trade_name_en, register: hit.register_number, query: text });
    router.push({ pathname: '/drug/[register]', params: { register: hit.register_number } });
  };

  const quickHits = results.kind === 'done' ? results.hits : [];
  const smartAnswer = typeof smart === 'object' ? smart : null;
  const smartShown = smartAnswer?.mode === 'smart' ? smartAnswer : null;
  const hits: Hit[] = smartShown ? smartShown.results : quickHits;
  // A pharmacist sees which results have a name easily mixed up with another medicine's
  const listed = role === 'pharmacist' ? hits.map((h) => h.register_number).join(',') : '';
  useEffect(() => {
    setWarnings({});
    if (!listed) return;
    const controller = new AbortController();
    getNameWarnings(listed.split(','), controller.signal)
      .then((r) => {
        if (controller.signal.aborted) return;
        const names = r.items.map((i) => [
          i.register_number,
          [...new Set(i.look_alikes.map((x) => x.trade_name_en ?? x.trade_name_ar))].join('، '), // pack sizes repeat a name
        ]);
        setWarnings(Object.fromEntries(names));
      })
      .catch(() => {}); // the drug page has the same warning: the results stay as they are
    return () => controller.abort();
  }, [listed]);
  const weakAsGuest = results.kind === 'done' && account === null && isWeak(quickHits);
  const shown = useMemo(
    () => hits.filter((h) => (Object.keys(filters) as FilterKey[]).every((k) => valueOf(h, k) === filters[k])),
    [hits, filters],
  );
  const suggestion = results.kind === 'done' && !smartShown ? didYouMean(quickHits, submitted) : null;
  const typing = focused && text.trim().length > 0;
  const showRecents = focused && !text.trim();

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.bg }}>
      {/* search bar: back arrow on the right, field, clear, mic and camera on the left */}
      <View style={styles.bar}>
        <Pressable
          onPress={() => (router.canGoBack() ? router.back() : router.navigate('/'))}
          style={styles.iconBtn}
          accessibilityLabel="رجوع"
        >
          <ArrowRightIcon size={24} color={c.ink} />
        </Pressable>
        <View
          style={[
            styles.field,
            { backgroundColor: c.sf },
            focused ? { borderWidth: 1.5, borderColor: c.pr } : cardShadow,
          ]}
        >
          <TextInput
            ref={input}
            value={text}
            onChangeText={setText}
            onFocus={() => setFocused(true)}
            onSubmitEditing={() => submit(text)}
            autoFocus={params.focus === '1' || !params.q}
            placeholder="ابحث بالاسم أو المادة الفعالة"
            placeholderTextColor={c.ink2}
            returnKeyType="search"
            autoCorrect={false}
            autoCapitalize="none"
            style={[styles.input, { color: c.ink, fontFamily: fonts.ar[400] }]}
          />
          {text ? (
            <Pressable onPress={() => { setText(''); input.current?.focus(); }} style={styles.smallBtn} accessibilityLabel="مسح">
              <XCircleIcon size={20} color={c.ink2} />
            </Pressable>
          ) : null}
          <Pressable onPress={() => router.push('/voice')} style={styles.smallBtn} accessibilityLabel="بحث صوتي">
            <MicrophoneIcon size={22} color={c.ink} />
          </Pressable>
          <Pressable onPress={() => router.push('/scan')} style={styles.smallBtn} accessibilityLabel="مسح علبة الدواء">
            <CameraIcon size={22} color={c.ink} />
          </Pressable>
        </View>
      </View>
      <DisclaimerBar />
      {comparing ? (
        <Row style={{ paddingHorizontal: 16, justifyContent: 'space-between' }}>
          <T size={13.5} weight={600} color={c.pr}>
            {params.compareWith ? 'اختر الدواء الثاني للمقارنة' : 'اختر الدواء الأول للمقارنة'}
          </T>
          <Pressable onPress={endCompare} style={styles.cancel} accessibilityRole="button">
            <T size={13.5} weight={600} color={c.ink2}>
              إلغاء المقارنة
            </T>
          </Pressable>
        </Row>
      ) : null}

      {typing ? (
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.suggest}>
          {suggestions.length ? (
            <T size={12.5} color={c.ink2}>
              اقتراحات
            </T>
          ) : null}
          {suggestions.map((s) => (
            <Pressable key={s.register_number} onPress={() => openDrug(s)} style={styles.suggestRow}>
              <MagnifyingGlassIcon size={18} color={c.ink2} />
              <T style={{ flex: 1 }} numberOfLines={1}>
                {displayName(s)}
              </T>
              <T size={13} color={c.ink2} latin numberOfLines={1} style={{ maxWidth: '45%' }}>
                {s.ingredients.length === 1 ? s.ingredients[0] : s.trade_name_en ?? ''}
              </T>
            </Pressable>
          ))}
          <RecentList onPick={(q) => submit(q)} />
        </ScrollView>
      ) : showRecents ? (
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.suggest}>
          <RecentList onPick={(q) => submit(q)} />
          {!recents.length ? (
            <T size={14} color={c.ink2}>
              اكتب اسم الدواء بالعربي أو الإنجليزي، حتى لو فيه خطأ إملائي.
            </T>
          ) : null}
        </ScrollView>
      ) : (
        <>
          {suggestion ? (
            <Row gap={4} style={{ paddingHorizontal: 16, paddingTop: 12 }}>
              <T size={15}>هل تقصد:</T>
              <Pressable onPress={() => submit(suggestion)}>
                <T size={15} weight={700} color={c.pr} style={{ textDecorationLine: 'underline' }}>
                  {suggestion}
                </T>
              </Pressable>
              <T size={15}>؟</T>
            </Row>
          ) : null}
          {results.kind === 'done' && hits.length > 0 ? (
            <View style={styles.chips}>
              {FILTERS.map((f) => {
                const selected = filters[f.key];
                return (
                  <Pressable
                    key={f.key}
                    onPress={() => setOpenFilter(f.key)}
                    style={[
                      styles.chip,
                      { backgroundColor: selected ? c.prs : c.sf, borderColor: selected ? c.pr : c.ln },
                    ]}
                  >
                    <T size={14} color={selected ? c.pr : c.ink} numberOfLines={1}>
                      {selected ?? f.label}
                    </T>
                    <CaretDownIcon size={14} color={c.ink} />
                  </Pressable>
                );
              })}
            </View>
          ) : null}
          {smart === 'loading' ? (
            <View style={styles.notice}>
              <T size={14} color={c.ink2}>
                نبحث لك بطريقة أذكى في المصادر الصحية وسجل الهيئة…
              </T>
            </View>
          ) : null}
          {weakAsGuest ? (
            <Pressable onPress={() => router.push('/sign-in')} style={styles.notice}>
              <T size={14} color={c.pr} weight={600}>
                ما لقيت اللي تبيه؟ سجّل دخولك ونبحث لك حسب الاستخدام أو باسم دواء من برّا.
              </T>
            </Pressable>
          ) : null}
          {smartAnswer?.not_in_registry.length ? (
            <View style={styles.notice}>
              <T size={14} color={c.ink2}>
                {`ما لقينا ${smartAnswer.not_in_registry.map((n) => `«${n}»`).join('، ')} في سجل هيئة الغذاء والدواء.`}
              </T>
            </View>
          ) : null}
          {smartAnswer?.busy ? (
            <View style={styles.notice}>
              <T size={14} color={c.ink2}>
                البحث الذكي مشغول الحين، وهذي بس أقرب الأسماء للي كتبته. جرّب مرة ثانية بعد شوي.
              </T>
            </View>
          ) : null}
          {smartShown?.note ? (
            <View style={[styles.notice, styles.noteBox, { backgroundColor: c.prs }]}>
              <T size={14}>{smartShown.note}</T>
            </View>
          ) : null}
          {results.kind === 'loading' && <Loading />}
          {results.kind === 'error' && <Message title="حصلت مشكلة" detail={results.detail} />}
          {results.kind === 'idle' && <Message title="اكتب اسم الدواء" />}
          {results.kind === 'done' && hits.length === 0 && smart !== 'loading' && (
            <Message title="ما فيه نتائج" detail="جرّب الاسم العلمي أو اكتبه بطريقة ثانية." />
          )}
          {results.kind === 'done' && hits.length > 0 && (
            <FlatList
              data={shown}
              keyExtractor={(h) => h.register_number}
              keyboardShouldPersistTaps="handled"
              contentContainerStyle={styles.list}
              ListHeaderComponent={
                <Row style={{ justifyContent: 'space-between', paddingBottom: 4 }}>
                  <T size={14} color={c.ink2}>
                    {shown.length} نتيجة
                  </T>
                  <Row gap={4}>
                    <T size={14} color={c.ink2}>
                      الترتيب: الصلة
                    </T>
                    <SortDescendingIcon size={16} color={c.ink2} />
                  </Row>
                </Row>
              }
              renderItem={({ item }) => (
                <ResultCard hit={item} similar={warnings[item.register_number]} onPress={() => openDrug(item)} />
              )}
              ListFooterComponent={
                smartShown?.sources.length ? (
                  <View style={{ gap: 6, paddingTop: 8 }}>
                    <T size={13} color={c.ink2}>
                      المصادر
                    </T>
                    {smartShown.sources.map((s) => (
                      <Pressable key={s.number} onPress={() => Linking.openURL(s.url)}>
                        <T size={13} color={c.pr} numberOfLines={2}>
                          {`[${s.number}] ${s.title || s.url}`}
                        </T>
                      </Pressable>
                    ))}
                  </View>
                ) : undefined
              }
            />
          )}
        </>
      )}

      <Modal visible={openFilter !== null} transparent animationType="slide" onRequestClose={() => setOpenFilter(null)}>
        <Pressable style={styles.backdrop} onPress={() => setOpenFilter(null)} />
        <View style={[styles.sheet, { backgroundColor: c.sf }]}>
          <T size={18} weight={700}>
            {FILTERS.find((f) => f.key === openFilter)?.label}
          </T>
          <ScrollView style={{ maxHeight: 360 }}>
            {openFilter
              ? [null, ...Array.from(new Set(hits.map((h) => valueOf(h, openFilter)).filter((v): v is string => !!v)))].map(
                  (value) => (
                    <Pressable
                      key={value ?? 'all'}
                      onPress={() => {
                        setFilters((f) => {
                          const next = { ...f };
                          if (value === null) delete next[openFilter];
                          else next[openFilter] = value;
                          return next;
                        });
                        setOpenFilter(null);
                      }}
                      style={styles.sheetRow}
                    >
                      <T weight={filters[openFilter] === value || (!filters[openFilter] && value === null) ? 700 : 400}>
                        {value ?? 'الكل'}
                      </T>
                    </Pressable>
                  ),
                )
              : null}
          </ScrollView>
        </View>
      </Modal>
    </SafeAreaView>
  );

  function RecentList({ onPick }: { onPick: (q: string) => void }) {
    if (!recents.length) return null;
    return (
      <>
        <T size={12.5} color={c.ink2} style={{ marginTop: 8 }}>
          عمليات بحث سابقة
        </T>
        {recents.map((r) => (
          <View key={r.register ?? r.query} style={styles.suggestRow}>
            <Pressable
              onPress={() => {
                if (!r.register) onPick(r.query);
                else if (!pickForCompare(r.register))
                  router.push({ pathname: '/drug/[register]', params: { register: r.register } });
              }}
              style={{ flex: 1, flexDirection: 'row-reverse', alignItems: 'center', gap: 12 }}
            >
              <ClockCounterClockwiseIcon size={18} color={c.ink2} />
              <T style={{ flex: 1 }} numberOfLines={1}>
                {r.ar}
              </T>
            </Pressable>
            <Pressable onPress={() => remove(r)} style={styles.smallBtn} accessibilityLabel="حذف من السجل">
              <XIcon size={16} color={c.ink2} />
            </Pressable>
          </View>
        ))}
      </>
    );
  }
}

function ResultCard({ hit, similar, onPress }: { hit: Hit; similar?: string; onPress: () => void }) {
  const { c } = useTheme();
  const meta = [hit.dosage_form_ar ?? hit.dosage_form_en, hit.marketing_company].filter(Boolean).join(' · ');
  return (
    <Pressable onPress={onPress} style={({ pressed }) => pressed && { opacity: 0.75 }}>
      <Card>
        <Row gap={12} style={{ alignItems: 'flex-start' }}>
          <DrugPicture register={hit.register_number} />
          <View style={{ flex: 1, gap: 4 }}>
            <T size={18} weight={700}>
              {displayName(hit)}
            </T>
            {hit.trade_name_en && hit.trade_name_ar ? (
              <T size={14} color={c.ink2} latin align="right">
                {hit.trade_name_en}
              </T>
            ) : null}
            <T size={15} weight={700} latin align="right">
              {hit.ingredients.join(' + ')}
            </T>
            <T size={14} color={c.ink2}>
              {meta}
            </T>
            {hit.why === 'web' && hit.ingredient ? (
              <T size={13} color={c.ink2}>
                {`مادته الفعالة (${hit.ingredient}) مذكورة في المصدر [${hit.source}]`}
              </T>
            ) : null}
            {hit.listing_status !== 'listed' ? <Pill label="غير مدرج حاليًا" tone="rd" /> : null}
            {similar ? (
              <Row gap={6} style={{ alignItems: 'flex-start' }}>
                <WarningIcon size={16} color={c.wn} weight="fill" style={{ marginTop: 3 }} />
                <T size={13} weight={600} color={c.wn} style={{ flex: 1 }}>
                  انتبه، اسمه قريب من دواء بمادة ثانية: {similar}
                </T>
              </Row>
            ) : null}
          </View>
        </Row>
      </Card>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bar: { flexDirection: 'row-reverse', alignItems: 'center', gap: 4, paddingHorizontal: 8, paddingVertical: 8 },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  field: {
    flex: 1,
    minHeight: 52,
    borderRadius: radius.lg,
    flexDirection: 'row-reverse',
    alignItems: 'center',
    paddingHorizontal: 6,
  },
  input: { flex: 1, minWidth: 0, width: 0, fontSize: 17, textAlign: 'right', writingDirection: 'rtl', paddingHorizontal: 10, minHeight: 48 },
  smallBtn: { width: 40, height: 44, alignItems: 'center', justifyContent: 'center' },
  suggest: { paddingHorizontal: 16, paddingVertical: 10 },
  suggestRow: { minHeight: 50, flexDirection: 'row-reverse', alignItems: 'center', gap: 12 },
  chips: { flexDirection: 'row-reverse', flexWrap: 'wrap', gap: 8, paddingHorizontal: 16, paddingVertical: 12 },
  chip: {
    minHeight: 44,
    flexDirection: 'row-reverse',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    borderWidth: 1,
  },
  list: { paddingHorizontal: 16, paddingBottom: 24, gap: 12 },
  notice: { paddingHorizontal: 16, paddingTop: 10 },
  noteBox: { marginHorizontal: 16, padding: 12, borderRadius: radius.md },
  cancel: { minHeight: 44, justifyContent: 'center' },
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { borderTopLeftRadius: radius.sheet, borderTopRightRadius: radius.sheet, padding: 20, gap: 8, paddingBottom: 34 },
  sheetRow: { minHeight: 48, justifyContent: 'center' },
});
