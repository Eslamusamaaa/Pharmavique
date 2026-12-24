// B6 · Box scan camera, B7 · confirm what was read, C1/C2 · prescription capture and review.
// The photo is sent once, read in memory and dropped by the server; nothing is looked up in the
// registry until the person confirms what was read.
import { CameraView, useCameraPermissions } from 'expo-camera';
import { Image } from 'expo-image';
import * as ImagePicker from 'expo-image-picker';
import { router, useFocusEffect } from 'expo-router';
import {
  ArrowRightIcon,
  CameraIcon,
  CheckIcon,
  ImageIcon,
  MagnifyingGlassIcon,
  PencilSimpleIcon,
  QuestionIcon,
  WarningIcon,
  ShieldCheckIcon,
} from '@/components/icons';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import {
  ApiError,
  candidateDetails,
  confirmBarcode,
  displayName,
  friendlyError,
  isUncertain,
  lookUpBarcode,
  scanImage,
  searchDrugs,
  type ScanCandidate,
  type ScanLine,
  type ScanResult,
} from '@/api/client';
import { AskCorrections } from '@/components/AskCorrections';
import { BoxCodeCard, ExpiryLine, type Scanned } from '@/components/BoxCodeCard';
import { DisclaimerBar, Pill, Row, T } from '@/components/ui';
import { isCorrection, useCorrections } from '@/scan/corrections';
import { readBoxCode, type BoxCode } from '@/scan/gs1';
import { prepareCodeReader } from '@/scan/reader';
import { useSavedBasket, type BasketItem } from '@/state/basket';
import { useRole } from '@/state/role';
import { cardShadow, fonts, radius, useTheme } from '@/theme';
import { SignInGate } from '@/components/SignInGate';

type Kind = 'box' | 'prescription';

// the square code on Saudi boxes, and the line barcode of older ones
const CODES = { barcodeTypes: ['datamatrix' as const, 'ean13' as const] };
const openDrug = (register: string, expiry: string | null) =>
  router.push({ pathname: '/drug/[register]', params: { register, ...(expiry ? { expiry } : {}) } });
type Stage =
  | { kind: 'camera' }
  | { kind: 'reading'; photo: string }
  | { kind: 'review'; photo: string; result: ScanResult }
  | { kind: 'error'; photo: string | null; detail: string };

export default function Scan() {
  return (
    <SignInGate what="تصوير الدواء">
      <ScanScreen />
    </SignInGate>
  );
}

function ScanScreen() {
  const { c } = useTheme();
  const [permission, requestPermission] = useCameraPermissions();
  const camera = useRef<CameraView>(null);
  const [kind, setKind] = useState<Kind>('box');
  const [stage, setStage] = useState<Stage>({ kind: 'camera' });
  const [focused, setFocused] = useState(true);
  const [scanned, setScanned] = useState<Scanned | null>(null);
  const [codesOn, setCodesOn] = useState(false); // the reader is ready, and the server knows barcodes
  const looking = useRef<string | null>(null); // the camera reports the same code many times a second

  useEffect(() => {
    prepareCodeReader().then(
      () => setCodesOn(true),
      () => {}, // no reader: the photo still works
    );
  }, []);

  const lookUp = async (box: BoxCode) => {
    looking.current = box.gtin;
    setScanned({ box, match: null, failed: false });
    try {
      const match = await lookUpBarcode(box.gtin);
      if (looking.current === box.gtin) setScanned({ box, match, failed: false });
    } catch (e) {
      const off = e instanceof ApiError && (e.status === 404 || e.status === 503);
      if (off) setCodesOn(false);
      if (looking.current === box.gtin) setScanned(off ? null : { box, match: null, failed: true });
    }
  };

  const onCode = (raw: string) => {
    const box = looking.current ? null : readBoxCode(raw);
    if (box) lookUp(box);
  };

  const forgetCode = () => {
    looking.current = null;
    setScanned(null);
  };

  // The person says the box is this product: kept with their account, then the product opens.
  const link = async (box: BoxCode, register: string) => {
    try {
      await confirmBarcode(box.gtin, register);
    } catch {
      // the product still opens; the next scan of this box asks again
    }
    forgetCode();
    openDrug(register, box.expiry);
  };

  // The camera runs only while this tab is on screen.
  useFocusEffect(
    useCallback(() => {
      setFocused(true);
      return () => setFocused(false);
    }, []),
  );

  const read = async (uri: string, mimeType: string) => {
    setStage({ kind: 'reading', photo: uri });
    try {
      const result = await scanImage(uri, mimeType, kind);
      setStage({ kind: 'review', photo: uri, result });
    } catch (e) {
      setStage({ kind: 'error', photo: uri, detail: friendlyError(e) });
    }
  };

  const shoot = async () => {
    const picture = await camera.current?.takePictureAsync({ quality: 0.7 });
    if (picture?.uri) read(picture.uri, 'image/jpeg');
  };

  const pick = async () => {
    const picked = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.7 });
    const asset = picked.assets?.[0];
    if (!picked.canceled && asset) read(asset.uri, asset.mimeType ?? 'image/jpeg');
  };

  const reset = () => {
    forgetCode();
    setStage({ kind: 'camera' });
  };

  if (stage.kind === 'review')
    return stage.result.kind === 'prescription' ? (
      <PrescriptionReview photo={stage.photo} result={stage.result} onBack={reset} />
    ) : (
      <BoxReview
        photo={stage.photo}
        result={stage.result}
        code={scanned?.box ?? null}
        onLink={(register) => scanned && link(scanned.box, register)}
        onBack={reset}
      />
    );

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: '#0B1A1C' }}>
      <View style={styles.cameraArea}>
        {stage.kind === 'camera' && permission?.granted && focused ? (
          <CameraView
            ref={camera}
            style={StyleSheet.absoluteFill}
            facing="back"
            barcodeScannerSettings={CODES}
            onBarcodeScanned={kind === 'box' && !scanned && codesOn ? ({ data }) => onCode(data) : undefined}
          />
        ) : stage.kind !== 'camera' && stage.photo ? (
          <Image source={{ uri: stage.photo }} style={StyleSheet.absoluteFill} contentFit="cover" />
        ) : null}

        {stage.kind === 'camera' && !permission?.granted ? (
          <View style={styles.center}>
            <CameraIcon size={56} color="#FFFFFF" />
            <T color="#FFFFFF" align="center">
              نحتاج إذن الكاميرا عشان نقرأ اسم الدواء
            </T>
            <Pressable onPress={requestPermission} style={[styles.permission, { backgroundColor: c.pr }]}>
              <T weight={700} color={c.prt}>
                اسمح بالكاميرا
              </T>
            </Pressable>
          </View>
        ) : null}

        {stage.kind === 'camera' && permission?.granted ? (
          <View pointerEvents="none" style={styles.guideWrap}>
            <View style={[styles.guide, kind === 'prescription' && styles.guidePage]} />
            <View style={styles.hint}>
              <T size={14} color="#FFFFFF" align="center">
                {kind === 'box' ? 'وجّه الكاميرا للباركود المربع، أو صوّر الاسم والتركيز' : 'ضع الروشتة داخل الإطار وتأكد من وضوح الأسماء'}
              </T>
            </View>
          </View>
        ) : null}

        {stage.kind === 'camera' && kind === 'box' && scanned ? (
          <BoxCodeCard
            scanned={scanned}
            onOpen={(register) => openDrug(register, scanned.box.expiry)}
            onConfirm={(register) => link(scanned.box, register)}
            onReject={() =>
              setScanned({ ...scanned, match: { gtin: scanned.box.gtin, status: 'unknown', product: null } })
            }
            onRetry={() => lookUp(scanned.box)}
            onClose={forgetCode}
          />
        ) : null}

        {stage.kind === 'reading' ? (
          <View style={[styles.center, styles.overlay]}>
            <ActivityIndicator size="large" color="#FFFFFF" />
            <T color="#FFFFFF" weight={600}>
              نقرأ الصورة…
            </T>
          </View>
        ) : null}

        {stage.kind === 'error' ? (
          <View style={[styles.center, styles.overlay]}>
            <T color="#FFFFFF" weight={700} align="center">
              ما قدرنا نقرأ الصورة
            </T>
            <T size={14} color="#FFFFFF" align="center">
              {stage.detail}
            </T>
            <Pressable onPress={reset} style={[styles.permission, { backgroundColor: c.pr }]}>
              <T weight={700} color={c.prt}>
                جرّب مرة ثانية
              </T>
            </Pressable>
          </View>
        ) : null}
      </View>

      <View style={styles.controls}>
        <View style={styles.toggle}>
          {(['box', 'prescription'] as const).map((k) => (
            <Pressable
              key={k}
              onPress={() => {
                forgetCode();
                setKind(k);
              }}
              style={[styles.toggleItem, kind === k && { backgroundColor: '#FFFFFF' }]}
            >
              <T size={14} weight={kind === k ? 700 : 400} color={kind === k ? c.pr : '#FFFFFF'} align="center">
                {k === 'box' ? 'علبة' : 'روشتة'}
              </T>
            </Pressable>
          ))}
        </View>
        <Row style={{ justifyContent: 'space-between', alignSelf: 'stretch', paddingHorizontal: 32 }}>
          <View style={{ width: 52 }} />
          <Pressable
            onPress={shoot}
            disabled={stage.kind !== 'camera' || !permission?.granted}
            style={styles.shutter}
            accessibilityLabel="صوّر"
          >
            <View style={styles.shutterInner} />
          </Pressable>
          <Pressable onPress={pick} disabled={stage.kind === 'reading'} style={styles.gallery} accessibilityLabel="اختر صورة من المعرض">
            <ImageIcon size={26} color="#FFFFFF" />
          </Pressable>
        </Row>
        <Row gap={6}>
          <ShieldCheckIcon size={16} color="#9FB7B8" />
          <T size={13} color="#9FB7B8">
            لا نحتفظ بصورتك بعد المعالجة
          </T>
        </Row>
      </View>
    </SafeAreaView>
  );
}

function ReviewHeader({ title, onBack }: { title: string; onBack: () => void }) {
  const { c } = useTheme();
  return (
    <View style={styles.header}>
      <Pressable onPress={onBack} style={styles.iconBtn} accessibilityLabel="رجوع">
        <ArrowRightIcon size={24} color={c.ink} />
      </Pressable>
      <T size={17} weight={700} style={{ flex: 1 }}>
        {title}
      </T>
    </View>
  );
}

// A name that was not matched with confidence is never taken for granted: the person picks one of the
// closest names, edits the name and searches, or takes the photo again.
function UncertainNotice({ onRetake }: { onRetake?: () => void }) {
  const { c } = useTheme();
  return (
    <View style={[styles.card, { backgroundColor: c.wns, gap: 8 }]}>
      <Row gap={6}>
        <WarningIcon size={18} color={c.wn} weight="fill" />
        <T weight={700} color={c.wn}>
          ما تأكدنا من اسم الدواء
        </T>
      </Row>
      <T size={13.5} color={c.ink2}>
        اختر أقرب اسم من القائمة، أو عدّل الاسم وابحث، أو صوّر مرة ثانية بإضاءة أوضح.
      </T>
      {onRetake ? (
        <Pressable
          onPress={onRetake}
          accessibilityRole="button"
          style={{ minHeight: 44, borderWidth: 1.5, borderColor: c.pr, borderRadius: radius.md, alignItems: 'center', justifyContent: 'center' }}
        >
          <T weight={700} color={c.pr}>
            صوّر مرة ثانية
          </T>
        </Pressable>
      ) : null}
    </View>
  );
}

function Candidates({ line }: { line: ScanLine }) {
  const { c } = useTheme();
  if (!line.candidates.length)
    return (
      <T size={13} color={c.ink2}>
        ما لقينا اسم قريب في السجل الرسمي. عدّل الاسم وابحث.
      </T>
    );
  return (
    <View style={{ gap: 6 }}>
      <T size={12.5} color={c.ink2}>
        الأقرب في السجل الرسمي
      </T>
      {line.candidates.map((cand) => (
        <Pressable
          key={cand.register_number}
          onPress={() => router.push({ pathname: '/drug/[register]', params: { register: cand.register_number } })}
          style={[styles.candidate, { borderColor: c.ln }]}
        >
          <View style={{ flex: 1 }}>
            <T weight={600}>{displayName(cand)}</T>
            {cand.trade_name_en ? (
              <T size={12.5} color={c.ink2} latin align="right">
                {cand.trade_name_en}
              </T>
            ) : null}
            <T size={12.5} color={c.ink2}>
              {candidateDetails(cand)}
            </T>
          </View>
          <ArrowRightIcon size={18} color={c.ink2} style={{ transform: [{ scaleX: -1 }] }} />
        </Pressable>
      ))}
    </View>
  );
}

// Choose which registry product a read name is: the closest are offered, and a search by the name as
// the person corrected it adds others.
function PickCandidates({
  line,
  name,
  picked,
  onPick,
}: {
  line: ScanLine;
  name: string;
  picked: ScanCandidate | null;
  onPick: (cand: ScanCandidate) => void;
}) {
  const { c } = useTheme();
  const [more, setMore] = useState<ScanCandidate[]>([]);
  const [note, setNote] = useState<string | null>(null);

  const search = async () => {
    try {
      const { results } = await searchDrugs(name.trim(), undefined, 8);
      const offered = new Set(line.candidates.map((x) => x.register_number));
      const found = results
        .filter((hit) => !offered.has(hit.register_number))
        .map((hit) => ({ ...hit, ingredients: hit.ingredients.map((n) => ({ name: n, strength: null, unit: null })) }));
      setMore(found);
      setNote(found.length ? null : 'ما لقينا غير اللي فوق. عدّل الاسم وجرّب مرة ثانية.');
    } catch (e) {
      setNote(friendlyError(e));
    }
  };

  return (
    <View style={{ gap: 6 }}>
      <T size={12.5} color={c.ink2}>
        {!line.candidates.length
          ? 'ما لقينا اسم قريب في السجل الرسمي. عدّل الاسم وابحث.'
          : isUncertain(line) || line.one_match
            ? 'اختر الدواء الصحيح من السجل الرسمي'
            : 'فيه أكثر من دواء بهذا الاسم. اختر التركيز والشكل الصحيح'}
      </T>
      {[...line.candidates, ...more].map((cand) => {
        const on = picked?.register_number === cand.register_number;
        return (
          <Pressable
            key={cand.register_number}
            onPress={() => onPick(cand)}
            accessibilityRole="radio"
            aria-selected={on}
            style={[styles.candidate, { borderColor: on ? c.pr : c.ln, backgroundColor: on ? c.prs : 'transparent' }]}
          >
            <View style={{ flex: 1 }}>
              <T weight={600}>{displayName(cand)}</T>
              {cand.trade_name_en ? (
                <T size={12.5} color={c.ink2} latin align="right">
                  {cand.trade_name_en}
                </T>
              ) : null}
              <T size={12.5} color={c.ink2}>
                {candidateDetails(cand)}
              </T>
              {cand.from_people ? (
                <T size={12.5} weight={600} color={c.wn}>
                  انختار قبل لنفس الاسم المقروء. تأكد منه
                </T>
              ) : null}
            </View>
            {on ? <CheckIcon size={18} color={c.pr} weight="bold" /> : null}
          </Pressable>
        );
      })}
      {note ? (
        <T size={13} color={c.ink2}>
          {note}
        </T>
      ) : null}
      <Pressable onPress={search} disabled={!name.trim()} accessibilityRole="button" style={styles.searchName}>
        <MagnifyingGlassIcon size={16} color={c.pr} />
        <T size={13.5} weight={600} color={c.pr}>
          الدواء مو هنا؟ ابحث بالاسم
        </T>
      </Pressable>
    </View>
  );
}

// B7 · confirm what was read (box)
function BoxReview({
  photo,
  result,
  code,
  onLink,
  onBack,
}: {
  photo: string;
  result: ScanResult;
  code: BoxCode | null; // read from the same box before the photo, and not linked to a product yet
  onLink: (register: string) => void;
  onBack: () => void;
}) {
  const { c } = useTheme();
  const [picked, setPicked] = useState<ScanCandidate | null>(null);
  const corrections = useCorrections();
  const first = result.lines[0];
  const [name, setName] = useState(first ? [first.name, first.strength].filter(Boolean).join(' ') : '');

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.bg }}>
      <ReviewHeader title="راجع ما قرأناه" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.review}>
        <Image source={{ uri: photo }} style={styles.photo} contentFit="cover" />
        <T size={14} color={c.ink2}>
          لن نبحث قبل أن تؤكد. عدّل أي حقل غير صحيح.
        </T>
        {result.status !== 'nothing_read' && isUncertain(first) ? <UncertainNotice onRetake={onBack} /> : null}
        {result.status === 'nothing_read' ? (
          <View style={[styles.card, { backgroundColor: c.sf }, cardShadow]}>
            <T weight={700}>ما قدرنا نقرأ اسم دواء في الصورة</T>
            <T size={14} color={c.ink2}>
              جرّب صورة أوضح للاسم والتركيز، أو اكتب الاسم هنا.
            </T>
          </View>
        ) : null}
        <View style={[styles.card, { backgroundColor: c.sf }, cardShadow]}>
          <T size={12.5} color={c.ink2}>
            اسم الدواء والتركيز
          </T>
          <Row gap={8}>
            <TextInput
              value={name}
              onChangeText={setName}
              placeholder="اكتب الاسم"
              placeholderTextColor={c.ink2}
              style={[styles.field, { color: c.ink, fontFamily: fonts.ar[600] }]}
            />
            <PencilSimpleIcon size={18} color={c.ink2} />
          </Row>
          {first?.form ? (
            <T size={13} color={c.ink2}>
              {`الشكل المقروء: ${first.form}`}
            </T>
          ) : null}
          <ExpiryLine expiry={code?.expiry ?? null} />
          {first && code ? (
            <>
              <PickCandidates line={first} name={name} picked={picked} onPick={setPicked} />
              <T size={13} color={c.ink2}>
                اختر الدواء نفسه المكتوب على العلبة بالتركيز والشكل. نحفظ رقم الباركود مع اختيارك عشان نعرفه المرة الجاية.
              </T>
              <Pressable
                onPress={() => {
                  if (!picked) return;
                  corrections.learn(first, picked);
                  onLink(picked.register_number);
                }}
                disabled={!picked}
                accessibilityRole="button"
                style={[styles.confirm, { borderColor: c.ok, opacity: picked ? 1 : 0.5 }]}
              >
                <CheckIcon size={18} color={c.ok} weight="bold" />
                <T weight={600} color={c.ok}>
                  {picked ? 'نعم، نفس العلبة ونفس الدواء' : 'اختر الدواء الصحيح أول'}
                </T>
              </Pressable>
            </>
          ) : first ? (
            <Candidates line={first} />
          ) : null}
        </View>
        {code && first && corrections.ask && isCorrection(first, picked) ? (
          <AskCorrections onAnswer={corrections.answer} />
        ) : null}
        <Pressable
          onPress={() => name.trim() && router.push({ pathname: '/search', params: { q: name.trim() } })}
          disabled={!name.trim()}
          style={[styles.primary, { backgroundColor: c.pr, opacity: name.trim() ? 1 : 0.5 }]}
        >
          <MagnifyingGlassIcon size={20} color={c.prt} />
          <T weight={700} color={c.prt}>
            ابحث
          </T>
        </Pressable>
        <Row gap={6} style={{ justifyContent: 'center' }}>
          <ShieldCheckIcon size={16} color={c.ink2} />
          <T size={13} color={c.ink2}>
            لا نحتفظ بصورتك بعد المعالجة
          </T>
        </Row>
      </ScrollView>
    </SafeAreaView>
  );
}

// C2 · prescription review: each line confirmed by a person; the dose is never read
function PrescriptionReview({ photo, result, onBack }: { photo: string; result: ScanResult; onBack: () => void }) {
  const { c } = useTheme();
  const [names, setNames] = useState(result.lines.map((l) => l.name));
  const [confirmed, setConfirmed] = useState<boolean[]>(result.lines.map(() => false));
  const [picked, setPicked] = useState<(ScanCandidate | null)[]>(result.lines.map(() => null));
  const count = confirmed.filter(Boolean).length;
  const { role } = useRole();
  const basket = useSavedBasket();
  const corrections = useCorrections();

  // the products the person confirmed: a line counts once they chose which registry product it is
  const chosen: BasketItem[] = result.lines.flatMap((_, i) => {
    const p = confirmed[i] ? picked[i] : null;
    return p ? [{ register: p.register_number, ar: p.trade_name_ar, en: p.trade_name_en }] : [];
  });
  const unique = chosen.filter((item, i) => chosen.findIndex((x) => x.register === item.register) === i);

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.bg }}>
      <ReviewHeader title="راجع أسماء الأدوية" onBack={onBack} />
      <DisclaimerBar />
      <ScrollView contentContainerStyle={styles.review}>
        <Image source={{ uri: photo }} style={styles.photoSmall} contentFit="cover" />
        <T size={14} color={c.ink2}>
          {result.lines.length
            ? `${result.lines.length} أسماء مقروءة. أكّد كل صف قبل البحث.`
            : 'ما قدرنا نقرأ أسماء أدوية في الروشتة. جرّب صورة أوضح.'}
        </T>
        {result.lines.some((l) => isUncertain(l)) ? <UncertainNotice onRetake={onBack} /> : null}
        {result.lines.map((line, i) => (
          <View
            key={`${line.raw_text}-${i}`}
            style={[
              styles.card,
              { backgroundColor: c.sf, borderWidth: 1.5, borderColor: confirmed[i] ? c.ok : c.wn },
              cardShadow,
            ]}
          >
            <Row style={{ justifyContent: 'space-between' }}>
              <T size={13} color={c.ink2}>{`سطر ${i + 1}`}</T>
              {confirmed[i] ? (
                <Pill tone="ok" label="مؤكَّد" />
              ) : isUncertain(line) ? (
                <Pill tone="wn" label="مو متأكدين من الاسم" />
              ) : (
                <Pill tone="wn" label="يحتاج مراجعة" />
              )}
            </Row>
            <Row gap={8}>
              <TextInput
                value={names[i]}
                onChangeText={(v) => setNames((all) => all.map((n, j) => (j === i ? v : n)))}
                style={[styles.field, { color: c.ink, fontFamily: fonts.ar[600] }]}
              />
              <PencilSimpleIcon size={18} color={c.ink2} />
            </Row>
            <T size={13} color={c.ink2}>
              {`التركيز والشكل المقروء: ${[line.strength, line.form].filter(Boolean).join(' · ') || 'غير مقروء'}`}
            </T>
            <Row gap={6}>
              <QuestionIcon size={16} color={c.wn} weight="fill" />
              <T size={13} color={c.wn} weight={600}>
                {`تعليمات الجرعة: ${line.dose ?? 'غير واضح'}`}
              </T>
            </Row>
            <PickCandidates
              line={line}
              name={names[i]}
              picked={picked[i]}
              onPick={(cand) => setPicked((all) => all.map((p, j) => (j === i ? cand : p)))}
            />
            <Pressable
              onPress={() => {
                // unless one product is left, the person picks it first: "Augmentin" alone is a sure
                // name of nine products
                if (!line.one_match && !picked[i] && !confirmed[i]) return;
                const turningOn = !confirmed[i];
                setConfirmed((all) => all.map((v, j) => (j === i ? !v : v)));
                if (turningOn && !picked[i] && line.candidates[0])
                  setPicked((all) => all.map((p, j) => (j === i ? line.candidates[0] : p)));
                if (turningOn) corrections.learn(line, picked[i]);
              }}
              disabled={!line.one_match && !picked[i] && !confirmed[i]}
              style={[
                styles.confirm,
                {
                  borderColor: c.ok,
                  backgroundColor: confirmed[i] ? c.oks : 'transparent',
                  opacity: !line.one_match && !picked[i] && !confirmed[i] ? 0.5 : 1,
                },
              ]}
            >
              <CheckIcon size={18} color={c.ok} weight="bold" />
              <T weight={600} color={c.ok}>
                {confirmed[i] ? 'تم التأكيد' : !line.one_match && !picked[i] ? 'اختر الدواء الصحيح أول' : 'تأكيد السطر'}
              </T>
            </Pressable>
          </View>
        ))}
        {corrections.ask && result.lines.some((l, i) => confirmed[i] && isCorrection(l, picked[i])) ? (
          <AskCorrections onAnswer={corrections.answer} />
        ) : null}
        {result.lines.length ? (
          <>
            <Pressable
              onPress={() => {
                const first = names.find((_, i) => confirmed[i]);
                if (first) router.push({ pathname: '/search', params: { q: first } });
              }}
              disabled={!count}
              style={[styles.primary, { backgroundColor: c.pr, opacity: count ? 1 : 0.5 }]}
            >
              <MagnifyingGlassIcon size={20} color={c.prt} />
              <T weight={700} color={c.prt}>{`عرض نتائج المؤكَّد (${count})`}</T>
            </Pressable>
            <T size={13} color={c.ink2} align="center">
              الصف غير المؤكَّد لن يُبحث عنه
            </T>
            <Pressable
              onPress={() =>
                router.push({ pathname: '/interactions', params: { items: JSON.stringify(unique) } })
              }
              disabled={unique.length < 2}
              style={[styles.primary, { backgroundColor: c.pr, opacity: unique.length >= 2 ? 1 : 0.5 }]}
              accessibilityRole="button"
            >
              <ShieldCheckIcon size={20} color={c.prt} />
              <T weight={700} color={c.prt}>{`افحص التداخل بين المؤكَّد (${unique.length})`}</T>
            </Pressable>
            {role === 'patient' ? (
              <Pressable
                onPress={async () => {
                  const merged = [...basket.items];
                  unique.forEach((item) => {
                    if (!merged.some((m) => m.register === item.register)) merged.push(item);
                  });
                  await basket.set(merged);
                  router.push('/my-medicines');
                }}
                disabled={!unique.length}
                style={[styles.primary, { backgroundColor: c.sf, borderWidth: 1.5, borderColor: c.pr, opacity: unique.length ? 1 : 0.5 }]}
                accessibilityRole="button"
              >
                <T weight={700} color={c.pr}>{`أضف المؤكَّد لأدويتي (${unique.length})`}</T>
              </Pressable>
            ) : null}
            <T size={12.5} color={c.ink2} align="center">
              الفحص يستخدم تداخلات مسجّلة في مصدر خارجي وليس نصيحة طبية. عدم ظهور تداخل لا يعني أن الجمع آمن، والصيدلي أو الطبيب هو من يقرر.
            </T>
          </>
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  cameraArea: { flex: 1, overflow: 'hidden' },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 14, padding: 24 },
  overlay: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, backgroundColor: 'rgba(0,0,0,0.55)' },
  permission: { paddingVertical: 12, paddingHorizontal: 22, borderRadius: radius.md },
  guideWrap: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, alignItems: 'center', justifyContent: 'center', gap: 16 },
  guide: { width: '78%', aspectRatio: 1.6, borderWidth: 2.5, borderColor: '#FFFFFF', borderRadius: radius.lg },
  guidePage: { width: '72%', aspectRatio: 0.72 },
  hint: { backgroundColor: 'rgba(0,0,0,0.55)', borderRadius: radius.pill, paddingVertical: 6, paddingHorizontal: 14 },
  controls: { alignItems: 'center', gap: 14, paddingTop: 14, paddingBottom: 18 },
  toggle: { flexDirection: 'row-reverse', backgroundColor: 'rgba(255,255,255,0.15)', borderRadius: radius.pill, padding: 3 },
  toggleItem: { minWidth: 88, paddingVertical: 8, borderRadius: radius.pill },
  shutter: { width: 76, height: 76, borderRadius: 38, borderWidth: 4, borderColor: '#FFFFFF', alignItems: 'center', justifyContent: 'center' },
  shutterInner: { width: 58, height: 58, borderRadius: 29, backgroundColor: '#FFFFFF' },
  gallery: { width: 52, height: 52, borderRadius: radius.md, backgroundColor: 'rgba(255,255,255,0.15)', alignItems: 'center', justifyContent: 'center' },
  header: { height: 52, flexDirection: 'row-reverse', alignItems: 'center', gap: 8, paddingHorizontal: 8 },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  review: { padding: 16, gap: 14 },
  photo: { height: 200, borderRadius: radius.lg },
  photoSmall: { height: 140, borderRadius: radius.lg },
  card: { borderRadius: radius.lg, padding: 16, gap: 10 },
  field: { flex: 1, minWidth: 0, fontSize: 18, textAlign: 'right', writingDirection: 'rtl', paddingVertical: 4 },
  candidate: { flexDirection: 'row-reverse', alignItems: 'center', gap: 8, borderWidth: 1, borderRadius: radius.md, padding: 10 },
  searchName: { flexDirection: 'row-reverse', alignItems: 'center', gap: 6, minHeight: 44 },
  confirm: { minHeight: 44, borderWidth: 1.5, borderRadius: radius.md, flexDirection: 'row-reverse', alignItems: 'center', justifyContent: 'center', gap: 6 },
  primary: { minHeight: 52, borderRadius: radius.md, flexDirection: 'row-reverse', alignItems: 'center', justifyContent: 'center', gap: 8 },
});
