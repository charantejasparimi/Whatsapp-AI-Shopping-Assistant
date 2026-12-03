import { router, type Href } from 'expo-router';
import type { ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { colors } from '@/theme';

import { ChevronLeft } from './icons';
import { LanguageSwitch } from './language-switch';
import { Txt } from './txt';

// Back link, language switch and an optional action, on the cream ground (detail and form screens).
export function TopBar({ backLabel, backTo, color = colors.stock, right }: { backLabel: string; backTo: Href; color?: string; right?: ReactNode }) {
  return (
    <View style={styles.row}>
      <Pressable
        accessibilityRole="link"
        onPress={() => (router.canGoBack() ? router.back() : router.replace(backTo))}
        style={styles.back}>
        <ChevronLeft color={color} />
        <Txt weight={700} style={{ color, fontSize: 15 }}>
          {backLabel}
        </Txt>
      </Pressable>
      <View style={styles.right}>
        <LanguageSwitch />
        {right}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 64, gap: 8 },
  back: { flexDirection: 'row', alignItems: 'center', gap: 2, minHeight: 48, paddingRight: 8 },
  right: { flexDirection: 'row', alignItems: 'center', gap: 8 },
});
