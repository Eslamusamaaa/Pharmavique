// What the barcode on a box says, over the camera. The link between a barcode and a medicine comes
// from people who scanned it before, not from SFDA, so a single person's word is only "possible".
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { displayName, type BarcodeMatch } from '@/api/client';
import { Pill, Row, T } from '@/components/ui';
import type { BoxCode } from '@/scan/gs1';
import { cardShadow, radius, useTheme } from '@/theme';

export type Scanned = { box: BoxCode; match: BarcodeMatch | null; failed: boolean };

/** "31/03/2027", and whether that day has passed. */
export function expiryText(expiry: string): { text: string; passed: boolean } {
  const [year, month, day] = expiry.split('-');
  const today = new Date();
  const now = [today.getFullYear(), today.getMonth() + 1, today.getDate()].map((n) => String(n).padStart(2, '0')).join('-');
  return { text: `${day}/${month}/${year}`, passed: expiry < now };
}

export function ExpiryLine({ expiry }: { expiry: string | null }) {
  const { c } = useTheme();
  if (!expiry) return null;
  const { text, passed } = expiryText(expiry);
  return (
    <T size={13.5} weight={600} color={passed ? c.wn : c.ink2}>
      {passed ? `تاريخ الانتهاء على العلبة فات: ${text}. اسأل الصيدلي` : `تاريخ الانتهاء على العلبة: ${text}`}
    </T>
  );
}

export function BoxCodeCard({
  scanned,
  onOpen,
  onConfirm,
  onReject,
  onRetry,
  onClose,
}: {
  scanned: Scanned;
  onOpen: (register: string) => void;
  onConfirm: (register: string) => void;
  onReject: () => void;
  onRetry: () => void;
  onClose: () => void;
}) {
  const { c } = useTheme();
  const { match, box, failed } = scanned;
  const product = match?.product;

  return (
    <View style={[styles.card, { backgroundColor: c.sf }, cardShadow]} accessibilityLiveRegion="polite">
      <Row style={{ justifyContent: 'space-between' }}>
        <T size={12.5} color={c.ink2}>
          باركود العلبة
        </T>
        <Pressable onPress={onClose} accessibilityRole="button" style={styles.close}>
          <T size={13.5} weight={600} color={c.pr}>
            إغلاق
          </T>
        </Pressable>
      </Row>
      {failed ? (
        <T weight={600}>ما قدرنا نبحث عن الباركود. جرّب مرة ثانية أو صوّر الاسم.</T>
      ) : !match ? (
        <Row gap={8}>
          <ActivityIndicator color={c.pr} />
          <T>نبحث عن الباركود…</T>
        </Row>
      ) : product ? (
        <>
          <T size={17} weight={700}>
            {displayName(product)}
          </T>
          {product.trade_name_en ? (
            <T size={12.5} color={c.ink2} latin align="right">
              {product.trade_name_en}
            </T>
          ) : null}
          <Row>
            <Pill
              tone={match.status === 'confirmed' ? 'ok' : 'wn'}
              label={match.status === 'confirmed' ? 'أكّده أكثر من شخص' : 'محتمل، راجع العلبة'}
            />
          </Row>
        </>
      ) : (
        <T weight={600}>قرينا الباركود، بس ما نعرف لأي دواء. صوّر الاسم مرة وحدة عشان نربطه.</T>
      )}
      <ExpiryLine expiry={box.expiry} />
      {failed ? (
        <Button label="جرّب مرة ثانية" onPress={onRetry} primary />
      ) : product ? (
        <>
          <Button
            label={match.status === 'confirmed' ? 'افتح الدواء' : 'نعم، نفس الدواء على العلبة'}
            onPress={() => (match.status === 'confirmed' ? onOpen : onConfirm)(product.register_number)}
            primary
          />
          <Button label="لا، مو هذا الدواء" onPress={onReject} />
        </>
      ) : null}
    </View>
  );
}

function Button({ label, onPress, primary = false }: { label: string; onPress: () => void; primary?: boolean }) {
  const { c } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      style={[styles.button, { borderColor: c.pr, backgroundColor: primary ? c.pr : 'transparent' }]}
    >
      <T weight={700} color={primary ? c.prt : c.pr}>
        {label}
      </T>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: { position: 'absolute', right: 12, left: 12, bottom: 12, borderRadius: radius.lg, padding: 14, gap: 8 },
  close: { minHeight: 32, justifyContent: 'center', paddingHorizontal: 6 },
  button: { minHeight: 46, borderWidth: 1.5, borderRadius: radius.md, alignItems: 'center', justifyContent: 'center' },
});
