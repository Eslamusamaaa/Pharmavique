// The page for the doctor: one person's medicines, allergies and recorded interactions, to print or
// save as a PDF from the browser. Made when it is opened and stored nowhere; it has no link to share.
import { router } from 'expo-router';
import { createElement, useEffect, useState } from 'react';
import { Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { arabicMeError, getAllergies, getCurrentInteractions, getFeatures, getSaved } from '@/api/me';
import { ArrowRightIcon } from '@/components/icons';
import { PersonPicker } from '@/components/PersonPicker';
import { Loading, Message, PrimaryButton, T } from '@/components/ui';
import { doctorSheet } from '@/lib/doctor-sheet';
import { useAccount } from '@/state/auth';
import { usePeople } from '@/state/person';
import { useTheme } from '@/theme';

// Black on white whatever the theme is: this is paper.
const SHEET_CSS = `
.doctor-sheet { direction: rtl; background: #fff; color: #111; font: 14px/1.6 'Segoe UI', Tahoma, Arial, sans-serif; }
.doctor-sheet h1 { font-size: 21px; margin: 0 0 10px; }
.doctor-sheet h2 { font-size: 16px; margin: 18px 0 6px; padding-bottom: 3px; border-bottom: 1px solid #999; break-after: avoid; }
.doctor-sheet h1 span, .doctor-sheet h2 span { font-size: 0.8em; font-weight: 400; color: #444; }
.doctor-sheet p { margin: 4px 0; }
.doctor-sheet ol, .doctor-sheet ul { margin: 0; padding: 0 22px 0 0; }
.doctor-sheet li, .doctor-sheet tr { break-inside: avoid; }
.doctor-sheet li { margin-bottom: 6px; }
.doctor-sheet table { width: 100%; border-collapse: collapse; }
.doctor-sheet th, .doctor-sheet td { border: 1px solid #999; padding: 5px 7px; text-align: right; vertical-align: top; overflow-wrap: anywhere; }
.doctor-sheet td:last-child { white-space: nowrap; }
.doctor-sheet .small { font-size: 12px; color: #444; }
.doctor-sheet .flag { font-weight: 700; }
.doctor-sheet .line { display: inline-block; width: 220px; border-bottom: 1px solid #111; }
.doctor-sheet .foot { margin-top: 18px; padding-top: 6px; border-top: 1px solid #999; font-size: 12px; }
#doctor-print { display: none; }
@media print {
  html, body { height: auto !important; overflow: visible !important; background: #fff !important; }
  body > * { display: none !important; }
  body > #doctor-print { display: block !important; }
  @page { margin: 14mm; }
}`;

/** The app scrolls inside a box as tall as the screen, so paper would get one screen of it: the
 * sheet is put beside the app as well, where only the printer sees it. */
function usePrintCopy(html: string | null) {
  useEffect(() => {
    if (Platform.OS !== 'web' || !html) return;
    const style = document.createElement('style');
    style.textContent = SHEET_CSS;
    const copy = document.createElement('div');
    copy.id = 'doctor-print';
    copy.className = 'doctor-sheet';
    copy.innerHTML = html;
    document.head.appendChild(style);
    document.body.appendChild(copy);
    return () => {
      style.remove();
      copy.remove();
    };
  }, [html]);
}

export default function DoctorPage() {
  const { c } = useTheme();
  const { account } = useAccount();
  const { person } = usePeople();
  const whose = person?.id ?? null;
  const label = person?.label ?? null;
  const [on, setOn] = useState<boolean | null>(null);
  // the page with whose it is: one person's is never shown or printed under another's name
  const [made, setMade] = useState<{ whose: string | null; label: string | null; html: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const html = account && made?.whose === whose && made.label === label ? made.html : null;
  usePrintCopy(html);

  useEffect(() => {
    getFeatures().then((f) => setOn(f.doctor_page && Platform.OS === 'web'));
  }, []);

  useEffect(() => {
    if (!account || !on) return;
    const controller = new AbortController();
    setError(null);
    setMade(null);
    Promise.all([
      getSaved(whose, controller.signal),
      getAllergies(whose, controller.signal),
      getCurrentInteractions(whose, controller.signal).catch(() => null), // said on the page
    ])
      .then(([saved, allergies, among]) => {
        if (controller.signal.aborted) return;
        const sheet = doctorSheet({
          person: label,
          madeOn: new Date(),
          medicines: saved.items,
          allergies: allergies.items.map((a) => a.ingredient),
          among,
        });
        setMade({ whose, label, html: sheet });
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(arabicMeError(e));
      });
    return () => controller.abort();
  }, [account, on, whose, label]);

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.bg }}>
      <View style={styles.topBar}>
        <Pressable
          onPress={() => (router.canGoBack() ? router.back() : router.navigate('/medicines'))}
          style={styles.iconBtn}
          accessibilityRole="button"
          accessibilityLabel="رجوع"
        >
          <ArrowRightIcon size={24} color={c.ink} />
        </Pressable>
        <T size={17} weight={700} style={{ flex: 1 }}>
          صفحة للطبيب
        </T>
      </View>
      {on === false ? (
        <Message title="هذي الصفحة غير متاحة الحين" />
      ) : account === null ? (
        <Message title="سجّل الدخول أول" />
      ) : (
        <ScrollView contentContainerStyle={styles.content}>
          <PersonPicker />
          <T size={13.5} color={c.ink2}>
            اطبعها أو احفظها PDF وورّها طبيبك أو الصيدلي. ما نحفظ نسخة منها، وما لها رابط.
          </T>
          {error ? (
            <Message title={error} />
          ) : html ? (
            <>
              <PrimaryButton label="اطبع أو احفظ PDF" onPress={() => window.print()} />
              <View style={[styles.paper, { borderColor: c.ln }]}>
                {createElement('div', { className: 'doctor-sheet', dangerouslySetInnerHTML: { __html: html } })}
              </View>
            </>
          ) : (
            <Loading />
          )}
        </ScrollView>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  topBar: { height: 52, flexDirection: 'row-reverse', alignItems: 'center', paddingHorizontal: 8, gap: 4 },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  content: { padding: 16, gap: 16 },
  paper: { borderWidth: 1, borderRadius: 8, padding: 16, backgroundColor: '#fff' },
});
