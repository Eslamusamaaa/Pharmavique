// The home cards of a pharmacist and of a company: the tools each one opens most.
import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import type { StyleProp, ViewStyle } from 'react-native';

import { getShelfAlerts } from '@/api/me';
import { HomeCard } from '@/components/HomeCard';
import { BellIcon, BuildingsIcon, EqualsIcon, StorefrontIcon, WarningIcon } from '@/components/icons';
import { useAccount } from '@/state/auth';
import { useCompany } from '@/state/company';
import { useTheme } from '@/theme';

type Props = { tile: StyleProp<ViewStyle> };

export function PharmacistCards({ tile }: Props) {
  const { c } = useTheme();
  const { account } = useAccount();
  const [alerts, setAlerts] = useState<number | null>(null);
  const allowed = account?.role === 'pharmacist' || account?.role === 'operator';
  useEffect(() => {
    setAlerts(null);
    if (!allowed) return;
    const controller = new AbortController();
    // the count is an extra on the card: without it the card still opens the shelf
    getShelfAlerts(controller.signal)
      .then((r) => !controller.signal.aborted && setAlerts(r.count))
      .catch(() => {});
    return () => controller.abort();
  }, [allowed]);
  return (
    <>
      <HomeCard
        style={tile}
        icon={<WarningIcon size={26} color={c.pr} />}
        title="فحص التداخل بين الأدوية"
        detail="أضف دوائين أو أكثر لترى التداخلات المسجّلة"
        onPress={() => router.push('/interactions')}
      />
      <HomeCard
        style={tile}
        icon={<EqualsIcon size={26} color={c.pr} />}
        title="مقارنة دوائين"
        detail="المادة والتركيز والشكل والسعر جنب بعض"
        onPress={() => router.push({ pathname: '/search', params: { compare: '1' } })}
      />
      <HomeCard
        style={tile}
        icon={<BellIcon size={26} color={c.pr} />}
        title="رف الصيدلية وتنبيهاته"
        detail="صوّر الرف، ونعلّمك بأي نقص أو تعميم أو تغيّر سعر"
        alert={alerts ? `${alerts} دواء عليه تنبيه` : null}
        onPress={() => router.push('/shelf')}
      />
    </>
  );
}

export function CompanyCards({ tile }: Props) {
  const { c } = useTheme();
  const { company } = useCompany();
  return (
    <>
      <HomeCard
        style={tile}
        icon={<BuildingsIcon size={26} color={c.pr} />}
        title="منتجات شركتي"
        detail={company ?? 'اختر شركتك مرة وحدة وتلقى كل منتجاتها وأسعارها'}
        onPress={() => router.push({ pathname: '/company', params: { tab: 'products' } })}
      />
      <HomeCard
        style={tile}
        icon={<BellIcon size={26} color={c.pr} />}
        title="وش تغيّر في السوق"
        detail="الأدوية الجديدة وتغيّرات الأسعار في السجل"
        onPress={() => router.push({ pathname: '/company', params: { tab: 'changes' } })}
      />
      <HomeCard
        style={tile}
        icon={<StorefrontIcon size={26} color={c.pr} />}
        title="منافسيني"
        detail="مين يسجّل نفس المادة والتركيز والشكل، وبكم"
        onPress={() => router.push({ pathname: '/company', params: { tab: 'rivals' } })}
      />
    </>
  );
}
