// The two dates a person may keep with a saved medicine: when their box expires, and when they want
// to buy it again. They are reminders of a date only, never of a dose.
import { useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import { arabicMeError, saveMedicine, setMedicineDates, type SavedMedicine } from '@/api/me';
import { Card, PrimaryButton, Row, T } from '@/components/ui';
import { usePeople } from '@/state/person';
import { parseDay, showDay } from '@/scan/dates';
import { radius, useTheme } from '@/theme';

export const REMINDER_NOTE = 'نذكّرك في التطبيق وبالإيميل قبله بشهر تقريبًا وقبله بأسبوع تقريبًا.';

const shown = (day: string | null) => (day ? showDay(day).text : '');

export function MedicineDates({
  item,
  whose,
  onSaved,
}: {
  item: SavedMedicine;
  whose: string | null; // a family member's id; null: me
  onSaved: () => void;
}) {
  const { c } = useTheme();
  const [open, setOpen] = useState(false);
  const [expires, setExpires] = useState('');
  const [buyAgain, setBuyAgain] = useState('');
  const [error, setError] = useState<string | null>(null);

  const edit = () => {
    setExpires(shown(item.expires_on));
    setBuyAgain(shown(item.buy_again_on));
    setError(null);
    setOpen(true);
  };

  const type = (set: (text: string) => void, text: string) => {
    set(text);
    setError(null);
  };

  const save = async () => {
    const dates = [expires, buyAgain].map((typed) => (typed.trim() ? parseDay(typed) : null));
    if ((expires.trim() && !dates[0]) || (buyAgain.trim() && !dates[1])) {
      setError('اكتب التاريخ مثل 31/3/2027 أو 3/2027');
      return;
    }
    try {
      await setMedicineDates(whose, item.register_number, { expires_on: dates[0], buy_again_on: dates[1] });
      setOpen(false);
      onSaved();
    } catch (e) {
      setError(arabicMeError(e));
    }
  };

  if (!open) {
    const passed = item.expires_on ? showDay(item.expires_on).passed : false;
    return (
      <View style={{ gap: 2 }}>
        {item.expires_on ? (
          <T size={13.5} color={passed ? c.wn : c.ink2} weight={passed ? 600 : 400}>
            {passed ? 'تاريخ انتهاء العلبة فات' : 'تنتهي العلبة'}: {shown(item.expires_on)}
          </T>
        ) : null}
        {item.buy_again_on ? (
          <T size={13.5} color={c.ink2}>
            تاريخ الشراء الجاي: {shown(item.buy_again_on)}
          </T>
        ) : null}
        <Pressable onPress={edit} accessibilityRole="button" style={styles.link}>
          <T size={13.5} weight={600} color={c.pr}>
            {item.expires_on || item.buy_again_on ? 'عدّل التواريخ' : 'ذكّرني بانتهاء العلبة أو شرائها'}
          </T>
        </Pressable>
      </View>
    );
  }

  return (
    <View style={{ gap: 8 }}>
      <Field label="تاريخ الانتهاء على العلبة" value={expires} onChange={(v) => type(setExpires, v)} />
      <Field label="متى تبغى تشتريه مرة ثانية؟" value={buyAgain} onChange={(v) => type(setBuyAgain, v)} />
      <T size={12.5} color={c.ink2}>
        {REMINDER_NOTE}
      </T>
      {error ? (
        <T size={13} color={c.rd}>
          {error}
        </T>
      ) : null}
      <Row gap={8}>
        <View style={{ flex: 1 }}>
          <PrimaryButton label="احفظ" onPress={save} />
        </View>
        <Pressable onPress={() => setOpen(false)} accessibilityRole="button" style={styles.cancel}>
          <T weight={600} color={c.pr}>
            إلغاء
          </T>
        </Pressable>
      </Row>
    </View>
  );
}

function Field({ label, value, onChange }: { label: string; value: string; onChange: (text: string) => void }) {
  const { c } = useTheme();
  return (
    <View style={{ gap: 4 }}>
      <T size={13} weight={600}>
        {label}
      </T>
      <TextInput
        value={value}
        onChangeText={onChange}
        accessibilityLabel={label}
        placeholder="يوم/شهر/سنة"
        placeholderTextColor={c.ink2}
        maxLength={20}
        style={[styles.input, { borderColor: c.ln, color: c.ink, backgroundColor: c.bg }]}
      />
    </View>
  );
}

/** On a drug's page, after its box was scanned: keep the date that was read from the code. */
export function SaveExpiry({ register, expiry }: { register: string; expiry: string }) {
  const { c } = useTheme();
  const { person } = usePeople();
  const whose = person?.id ?? null;
  const list = person ? `أدوية ${person.label}` : 'أدويتي';
  const [state, setState] = useState<'ask' | 'busy' | 'saved'>('ask');
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setState('busy');
    try {
      await saveMedicine(whose, register);
      await setMedicineDates(whose, register, { expires_on: expiry });
      setState('saved');
    } catch (e) {
      setError(arabicMeError(e));
      setState('ask');
    }
  };

  return (
    <Card style={{ gap: 8 }}>
      <T weight={600}>تاريخ الانتهاء على علبتك: {showDay(expiry).text}</T>
      <T size={13} color={c.ink2}>
        {state === 'saved' ? `انحفظ في ${list}. ${REMINDER_NOTE}` : REMINDER_NOTE}
      </T>
      {error ? (
        <T size={13} color={c.rd}>
          {error}
        </T>
      ) : null}
      {state === 'saved' ? null : (
        <PrimaryButton label={`احفظه في ${list} وذكّرني`} onPress={state === 'busy' ? () => {} : save} />
      )}
    </Card>
  );
}

const styles = StyleSheet.create({
  link: { minHeight: 40, justifyContent: 'center' },
  cancel: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 14 },
  input: { minHeight: 48, borderWidth: 1, borderRadius: radius.md, paddingHorizontal: 14, fontSize: 16, textAlign: 'right' },
});
