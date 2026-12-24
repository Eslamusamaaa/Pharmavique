// "لمين؟": me and the people I added. With `manage` people are added, renamed and removed here;
// without it nothing is drawn until there is someone to choose.
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import { ApiError } from '@/api/client';
import { addPerson, arabicMeError, removePerson, renamePerson } from '@/api/me';
import { PrimaryButton, Row, T } from '@/components/ui';
import { confirmAction } from '@/lib/confirm';
import { reloadPeople, selectPerson, usePeople } from '@/state/person';
import { radius, useTheme } from '@/theme';

const MAX_PEOPLE = 8;
const RELATIONS = ['أمي', 'أبوي', 'زوجتي', 'زوجي', 'ولدي', 'بنتي'];

export function PersonPicker({ manage = false }: { manage?: boolean }) {
  const { c } = useTheme();
  const { on, people, person } = usePeople();
  const [form, setForm] = useState<'add' | 'rename' | null>(null);
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    reloadPeople();
  }, []);

  if (!on || (!manage && !people.length)) return null;

  const open = (which: 'add' | 'rename') => {
    setName(which === 'rename' ? (person?.label ?? '') : '');
    setError(null);
    setForm(which);
  };

  const failed = (e: unknown) =>
    setError(e instanceof ApiError && e.status === 422 ? 'اكتب اسم مختلف عن الموجودين، لين 40 حرف' : arabicMeError(e));

  const save = async () => {
    try {
      if (form === 'add') {
        const added = await addPerson(name);
        await reloadPeople();
        selectPerson(added);
      } else if (person) {
        await renamePerson(person.id, name);
        await reloadPeople();
      }
      setForm(null);
    } catch (e) {
      failed(e);
    }
  };

  const remove = () =>
    person &&
    confirmAction(`حذف ${person.label}`, 'بتنحذف كل الأدوية والحساسية والتنبيهات المسجّلة بهذا الاسم. ما فيه رجعة.', 'احذف', () => {
      removePerson(person.id).then(reloadPeople).catch(failed);
    });

  const chip = (key: string, label: string, chosen: boolean, onPress: () => void) => (
    <Pressable
      key={key}
      onPress={onPress}
      accessibilityRole="button"
      aria-pressed={chosen}
      style={[styles.chip, { borderColor: chosen ? c.pr : c.ln, backgroundColor: chosen ? c.pr : c.sf }]}
    >
      <T size={14} weight={600} color={chosen ? c.prt : c.ink}>
        {label}
      </T>
    </Pressable>
  );

  return (
    <View style={{ gap: 8 }}>
      <T size={13} weight={600} color={c.ink2}>
        لمين؟
      </T>
      <Row gap={8} style={{ flexWrap: 'wrap' }}>
        {chip('me', 'أنا', person === null, () => selectPerson(null))}
        {people.map((p) => chip(p.id, p.label, person?.id === p.id, () => selectPerson(p)))}
        {manage && people.length < MAX_PEOPLE ? chip('add', '+ أضف شخص', false, () => open('add')) : null}
      </Row>
      {manage && person && !form ? (
        <Row gap={16}>
          <Pressable onPress={() => open('rename')} accessibilityRole="button" style={styles.link}>
            <T size={13} weight={600} color={c.pr}>
              غيّر الاسم
            </T>
          </Pressable>
          <Pressable onPress={remove} accessibilityRole="button" style={styles.link}>
            <T size={13} weight={600} color={c.rd}>
              احذف {person.label}
            </T>
          </Pressable>
        </Row>
      ) : null}
      {form ? (
        <View style={{ gap: 8 }}>
          {form === 'add' ? (
            <Row gap={8} style={{ flexWrap: 'wrap' }}>
              {RELATIONS.filter((r) => people.every((p) => p.label !== r)).map((r) =>
                chip(r, r, name === r, () => setName(r)),
              )}
            </Row>
          ) : null}
          <TextInput
            value={name}
            onChangeText={(text) => {
              setName(text);
              setError(null);
            }}
            accessibilityLabel="اسم الشخص"
            placeholder="صلة القرابة أو اسم قصير، ما يحتاج الاسم الكامل"
            placeholderTextColor={c.ink2}
            maxLength={40}
            style={[styles.input, { borderColor: c.ln, color: c.ink, backgroundColor: c.bg }]}
          />
          <Row gap={8}>
            <View style={{ flex: 1 }}>
              <PrimaryButton label={form === 'add' ? 'أضف' : 'احفظ الاسم'} onPress={() => (name.trim() ? save() : undefined)} />
            </View>
            <Pressable onPress={() => setForm(null)} accessibilityRole="button" style={styles.cancel}>
              <T weight={600} color={c.pr}>
                إلغاء
              </T>
            </Pressable>
          </Row>
        </View>
      ) : null}
      {error ? (
        <T size={13} color={c.rd}>
          {error}
        </T>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  chip: { minHeight: 44, justifyContent: 'center', borderWidth: 1.5, borderRadius: radius.pill, paddingHorizontal: 16 },
  link: { minHeight: 40, justifyContent: 'center' },
  cancel: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 14 },
  input: { minHeight: 48, borderWidth: 1, borderRadius: radius.md, paddingHorizontal: 14, fontSize: 16, textAlign: 'right' },
});
