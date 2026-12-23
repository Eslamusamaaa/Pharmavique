// A card on the home screen that opens one tool. `alert` is a short count worth noticing.
import type { ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

import { Pill, T } from '@/components/ui';
import { radius, useTheme } from '@/theme';

export function HomeCard({
  icon,
  title,
  detail,
  alert,
  onPress,
  style,
}: {
  icon: ReactNode;
  title: string;
  detail: string;
  alert?: string | null;
  onPress: () => void;
  style?: StyleProp<ViewStyle>;
}) {
  const { c } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      style={[styles.card, { backgroundColor: c.sf, borderColor: c.ln }, style]}
      accessibilityRole="button"
    >
      {icon}
      <View style={{ flex: 1 }}>
        <T weight={700}>{title}</T>
        <T size={13} color={c.ink2}>
          {detail}
        </T>
        {alert ? (
          <View style={{ alignSelf: 'flex-end', marginTop: 4 }}>
            <Pill tone="wn" label={alert} />
          </View>
        ) : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    minHeight: 64,
    borderRadius: radius.lg,
    borderWidth: 1,
    flexDirection: 'row-reverse',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 10,
  },
});
