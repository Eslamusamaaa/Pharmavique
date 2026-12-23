// Choose the company once. The biggest companies are listed before anything is typed.
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import { getCompanies } from '@/api/company';
import { ErrorLine, useLoad } from '@/components/company/shared';
import { H2, Loading, Row, T } from '@/components/ui';
import { radius, useTheme } from '@/theme';

export function CompanyPicker({ onPick, onCancel }: { onPick: (name: string) => void; onCancel?: () => void }) {
  const { c } = useTheme();
  const [typed, setTyped] = useState('');
  const [query, setQuery] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setQuery(typed.trim()), 250);
    return () => clearTimeout(timer);
  }, [typed]);
  const { data, error, loading } = useLoad((signal) => getCompanies(query, signal), query);

  return (
    <View style={{ gap: 10 }}>
      <Row style={{ justifyContent: 'space-between' }}>
        <H2>اختر شركتك</H2>
        {onCancel ? (
          <Pressable onPress={onCancel} style={styles.cancel} accessibilityRole="button">
            <T weight={600} color={c.pr}>
              إلغاء
            </T>
          </Pressable>
        ) : null}
      </Row>
      <T size={14} color={c.ink2}>
        تختارها مرة وحدة، وبعدها الشاشة تفتح على منتجاتها ومنافسينها. تقدر تغيّرها أي وقت.
      </T>
      <TextInput
        value={typed}
        onChangeText={setTyped}
        placeholder="ابحث باسم الشركة (بالإنجليزي مثل السجل)"
        placeholderTextColor={c.ink2}
        autoCorrect={false}
        autoCapitalize="none"
        style={[styles.input, { borderColor: c.ink2, color: c.ink, backgroundColor: c.sf }]}
      />
      <ErrorLine text={error} />
      {!data && loading ? <Loading /> : null}
      {data && !query ? (
        <T size={13} color={c.ink2}>
          أكثر الشركات تسجيلًا
        </T>
      ) : null}
      {data?.items.map((item) => (
        <Pressable
          key={item.name}
          onPress={() => onPick(item.name)}
          style={[styles.option, { borderColor: c.ln, backgroundColor: c.sf }]}
          accessibilityRole="button"
        >
          <T latin align="left" style={{ flex: 1 }}>
            {item.name}
          </T>
          <T size={13} color={c.ink2}>
            {item.listed} دواء
          </T>
        </Pressable>
      ))}
      {data && data.items.length === 0 && !loading ? (
        <T size={14} color={c.ink2}>
          ما فيه شركة بهذا الاسم في السجل. جرّب جزء من الاسم.
        </T>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  cancel: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 8 },
  input: { minHeight: 48, borderWidth: 1, borderRadius: radius.md, paddingHorizontal: 14, fontSize: 15, textAlign: 'left' },
  option: {
    minHeight: 48,
    borderWidth: 1,
    borderRadius: radius.md,
    paddingHorizontal: 14,
    paddingVertical: 8,
    flexDirection: 'row-reverse',
    alignItems: 'center',
    gap: 10,
  },
});
