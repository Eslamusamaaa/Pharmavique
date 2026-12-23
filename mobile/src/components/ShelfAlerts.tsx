// تنبيهات رفّي: the shelf medicines that have a shortage, a recent SFDA notice or a price change.
import { router } from 'expo-router';
import { Linking, Pressable, View } from 'react-native';

import { displayName } from '@/api/client';
import type { ShelfAlert, ShelfAlerts as Alerts, ShelfNotice } from '@/api/me';
import { currencyText, money } from '@/components/company/shared';
import { WarningIcon } from '@/components/icons';
import { Card, H2, Pill, Row, T } from '@/components/ui';
import { useTheme } from '@/theme';

const NOTICE_AR: Record<string, string> = {
  'safety-alert': 'تنبيه سلامة من الهيئة',
  dhpc: 'رسالة سلامة للممارسين الصحيين',
  'drugs-circulars': 'تعميم سحب أو تحذير',
  'safety-labeling': 'تحديث معلومات السلامة في النشرة',
};

const date = (iso: string) => new Date(iso).toLocaleDateString('ar-EG');

export function ShelfAlerts({ data }: { data: Alerts }) {
  const { c } = useTheme();
  if (data.shelf_count === 0) return null;
  return (
    <View style={{ gap: 10 }}>
      <H2>{data.count ? `تنبيهات رفّي (${data.count})` : 'تنبيهات رفّي'}</H2>
      {data.count === 0 ? (
        <T size={14} color={c.ink2}>
          ما عندنا نقص ولا تعميم ولا تغيّر سعر مسجّل على أدوية رفك خلال آخر {data.days} يوم.
        </T>
      ) : null}
      {data.items.map((item) => (
        <Item key={item.register_number} item={item} />
      ))}
      <T size={12.5} color={c.ink2}>
        من قوائم الهيئة المنشورة وتغيّرات السعر المسجّل خلال آخر {data.days} يوم. عدم وجود تنبيه ما يعني إن الدواء متوفر
        أو ما عليه ملاحظات.
      </T>
    </View>
  );
}

function Item({ item }: { item: ShelfAlert }) {
  const { c } = useTheme();
  const price = item.price_change;
  const warn = <WarningIcon size={14} color={c.wn} weight="fill" />;
  return (
    <Card style={{ gap: 6 }}>
      <Pressable
        onPress={() => router.push({ pathname: '/drug/[register]', params: { register: item.register_number } })}
        accessibilityRole="button"
      >
        <T weight={700}>{displayName(item.product)}</T>
        {item.product.trade_name_ar && item.product.trade_name_en ? (
          <T size={13} color={c.ink2} latin align="right">
            {item.product.trade_name_en}
          </T>
        ) : null}
      </Pressable>
      <Row style={{ flexWrap: 'wrap' }}>
        {item.shortage === 'listed_in_shortage' ? (
          <Pill tone="wn" icon={warn} label="مدرج في قائمة نقص الأدوية" />
        ) : null}
        {item.shortage === 'possibly_listed' ? (
          <Pill tone="muted" label="الاسم في قائمة النقص، والهيئة ما ذكرت التركيز" />
        ) : null}
        {item.withdrawn ? <Pill tone="rd" label="انسحب من السجل" /> : null}
      </Row>
      {price ? (
        <T size={14}>
          تغيّر السعر من {money(price.old)} إلى {money(price.new)} {currencyText(price.currency_code, price.currency_basis)} ·{' '}
          {date(price.changed_at)}
        </T>
      ) : null}
      {item.notices.map((n) => (
        <Notice key={`${n.list_name}-${n.title}-${n.published}`} notice={n} />
      ))}
    </Card>
  );
}

function Notice({ notice }: { notice: ShelfNotice }) {
  const { c } = useTheme();
  return (
    <Pressable onPress={() => Linking.openURL(notice.source_url)} accessibilityRole="link" style={{ paddingVertical: 4 }}>
      <T size={14}>
        {NOTICE_AR[notice.list_name] ?? 'إشعار من الهيئة'} · {date(notice.published)}
        {notice.about === 'substance' ? ' · عن المادة الفعالة، مو عن هذا الدواء بالاسم' : ''}
      </T>
      {notice.title ? (
        <T size={13} color={c.pr}>
          {notice.title}
        </T>
      ) : (
        <T size={13} color={c.pr}>
          افتحه في موقع الهيئة
        </T>
      )}
    </Pressable>
  );
}
