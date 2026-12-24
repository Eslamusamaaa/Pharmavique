// Asked once, when a person has just corrected a name: may the misread word be kept?
import { Pressable, StyleSheet, View } from 'react-native';

import { Card, Row, T } from '@/components/ui';
import { radius, useTheme } from '@/theme';

export function AskCorrections({ onAnswer }: { onAnswer: (yes: boolean) => void }) {
  const { c } = useTheme();
  return (
    <Card style={{ gap: 8 }}>
      <T weight={700}>تساعدنا نقرأ أحسن المرة الجاية؟</T>
      <T size={13.5} color={c.ink2}>
        نحفظ الكلمة اللي قرأناها غلط واسم الدواء اللي اخترته بس. ما نحفظ الصورة ولا باقي الروشتة. تقدر توقفه وتمسحه من صفحة حسابي.
      </T>
      <Row gap={8}>
        {[true, false].map((yes) => (
          <Pressable
            key={String(yes)}
            onPress={() => onAnswer(yes)}
            accessibilityRole="button"
            style={[styles.button, { borderColor: c.pr, backgroundColor: yes ? c.pr : 'transparent' }]}
          >
            <T weight={700} color={yes ? c.prt : c.pr}>
              {yes ? 'موافق' : 'لا، شكرًا'}
            </T>
          </Pressable>
        ))}
      </Row>
    </Card>
  );
}

const styles = StyleSheet.create({
  button: { flex: 1, minHeight: 46, borderWidth: 1.5, borderRadius: radius.md, alignItems: 'center', justifyContent: 'center' },
});
