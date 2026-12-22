// The product picture from the API. When the exact box is not there, the box of another strength of the
// same brand, always labelled as approximate; a quiet placeholder when the drug has neither.
import { Image } from 'expo-image';
import { PillIcon } from '@/components/icons';
import { useState } from 'react';
import { View } from 'react-native';

import { pictureUrl } from '@/api/client';
import { T } from '@/components/ui';
import { radius, useTheme } from '@/theme';

export type PictureKind = 'exact' | 'close' | 'none';

const LARGE = 120;

export function DrugPicture({
  register,
  size = 72,
  onKind,
}: {
  register: string;
  size?: number;
  /** Called when the exact picture turned out to be missing, with what is shown instead. */
  onKind?: (kind: PictureKind) => void;
}) {
  const { c } = useTheme();
  const [kind, setKind] = useState<PictureKind>('exact');
  const [loaded, setLoaded] = useState(false);
  const next = () => {
    const now = kind === 'exact' ? 'close' : 'none';
    setLoaded(false);
    setKind(now);
    onKind?.(now);
  };
  const approximate = kind === 'close' && loaded;
  return (
    <View style={{ alignItems: 'center', gap: 6 }}>
      <View
        style={{
          width: size,
          height: size,
          borderRadius: radius.md,
          backgroundColor: c.prs,
          alignItems: 'center',
          justifyContent: 'center',
          overflow: 'hidden',
        }}
      >
        {kind === 'none' ? (
          <PillIcon size={size * 0.42} color={c.ink2} />
        ) : (
          <Image
            key={kind}
            source={{ uri: pictureUrl(register, kind === 'close') }}
            style={{ width: size, height: size }}
            contentFit="contain"
            onLoad={() => setLoaded(true)}
            onError={next}
            accessibilityLabel={kind === 'close' ? 'صورة تقريبية للدواء' : 'صورة الدواء'}
          />
        )}
        {approximate && size < LARGE ? (
          <View style={{ position: 'absolute', bottom: 0, left: 0, right: 0, backgroundColor: c.bg, opacity: 0.92 }}>
            <T size={size < 60 ? 9 : 11} weight={600} color={c.ink2} align="center">
              تقريبية
            </T>
          </View>
        ) : null}
      </View>
      {approximate && size >= LARGE ? (
        <T size={13} color={c.ink2} align="center">
          صورة تقريبية: ممكن تكون لتركيز أو نوع ثاني بنفس الاسم التجاري. تأكد من الاسم والتركيز على العلبة.
        </T>
      ) : null}
    </View>
  );
}
