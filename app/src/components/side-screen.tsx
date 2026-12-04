import { Link } from 'expo-router';
import type { ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { LinearGradient } from 'expo-linear-gradient';

import { colors, gradients } from '@/theme';

import { ChevronLeft } from './icons';
import { LanguageSwitch } from './language-switch';
import { Txt } from './txt';

// Shared frame for the Stock and Orders sides: coloured header with Home, language and title.
export function SideScreen({
  title,
  color,
  deep,
  subtitle,
  action,
  children,
}: {
  title: string;
  subtitle?: string;
  // Optional button at the right of the title, e.g. the Download icon.
  action?: ReactNode;
  color: string;
  deep: string;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  // Stock: black -> charcoal with neon-lime accents. Orders: electric blue gradient.
  const isStock = color === colors.stock;
  const isOrders = color === colors.orders;
  const fill = isStock ? gradients.stock : isOrders ? gradients.orders : ([color, deep] as const);
  // Lime on the Stock side, light blue on the Orders side (both on dark gradient headers).
  const accent = isStock ? colors.lime : isOrders ? colors.ordersAccent : '#fff';
  const line = isStock ? colors.lime : isOrders ? colors.orders : null;
  return (
    <SafeAreaView edges={['bottom']} style={styles.screen}>
      <LinearGradient colors={fill} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={styles.header}>
        <SafeAreaView edges={['top']}>
          <View style={styles.headerRow}>
            <Link href="/" asChild>
              <Pressable accessibilityRole="link" style={styles.back}>
                <ChevronLeft color={accent} />
                <Txt weight={600} style={{ color: accent, fontSize: 15 }}>
                  {t('common.home')}
                </Txt>
              </Pressable>
            </Link>
            <LanguageSwitch variant="onColor" activeColor={deep} />
          </View>
          <View style={styles.titleRow}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Txt weight={700} style={styles.title} accessibilityRole="header">
                {title}
              </Txt>
              {line ? <View style={[styles.underline, { backgroundColor: line }]} /> : null}
              {subtitle ? <Txt style={styles.subtitle}>{subtitle}</Txt> : null}
            </View>
            {action}
          </View>
        </SafeAreaView>
      </LinearGradient>
      <View style={styles.body}>{children}</View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  header: { paddingHorizontal: 20, paddingTop: 8, paddingBottom: 18, borderBottomLeftRadius: 24, borderBottomRightRadius: 24 },
  headerRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  back: { flexDirection: 'row', alignItems: 'center', gap: 2, minHeight: 48 },
  titleRow: { flexDirection: 'row', alignItems: 'flex-end', gap: 12 },
  title: { color: '#fff', fontSize: 30, letterSpacing: -0.3, marginTop: 4 },
  subtitle: { color: '#E8ECEF', fontSize: 14, marginTop: 4 },
  underline: { width: 36, height: 4, borderRadius: 2, backgroundColor: colors.lime, marginTop: 4 },
  body: { flex: 1 },
});
