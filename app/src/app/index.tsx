import { useCallback } from 'react';
import { router, useFocusEffect } from 'expo-router';
import type { ComponentType } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { BoxIcon, ChevronRight, ClipboardIcon } from '@/components/icons';
import { LanguageSwitch } from '@/components/language-switch';
import { Txt } from '@/components/txt';
import { useOrderSummary } from '@/lib/orders';
import { useSummary } from '@/lib/stock';
import { LinearGradient } from 'expo-linear-gradient';
import { setStatusBarStyle } from 'expo-status-bar';

import { colors } from '@/theme';

// Home: two separate sides, Stock (orange) and Orders (blue). Nothing else.
export default function Home() {
  const { t, i18n } = useTranslation();
  const today = new Intl.DateTimeFormat(i18n.language === 'te' ? 'te-IN' : 'en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
  }).format(new Date());
  // Light clock/battery icons only while Home (dark background) is on screen.
  useFocusEffect(
    useCallback(() => {
      setStatusBarStyle('light');
      return () => setStatusBarStyle('dark');
    }, []),
  );
  const stock = useSummary().data;
  const stockChips = stock
    ? [
        { label: t('home.pieces', { count: stock.pieces }) },
        ...(stock.low_models > 0 ? [{ label: t('home.low', { count: stock.low_models }), strong: true }] : []),
      ]
    : [];
  const orders = useOrderSummary().data;
  const orderChips = orders
    ? [
        ...(orders.new > 0 ? [{ label: t('home.newOrders', { count: orders.new }) }] : []),
        ...(orders.due_this_week > 0 ? [{ label: t('home.dueWeek', { count: orders.due_this_week }), strong: true }] : []),
      ]
    : [];

  return (
    <View style={{ flex: 1 }}>
    {/* Wine velvet: berry -> plum -> midnight, so the light Stock/Orders tiles glow. */}
    <LinearGradient
      colors={['#5A1430', '#25122E', '#0F1020']}
      locations={[0, 0.5, 1]}
      start={{ x: 0, y: 0 }}
      end={{ x: 1, y: 1 }}
      style={StyleSheet.absoluteFill}
    />
    <SafeAreaView style={styles.screen}>
      <View style={[styles.top, { justifyContent: 'space-between' }]}>
        <Pressable accessibilityRole="link" onPress={() => router.push('/whatsapp')} style={{ minHeight: 44, justifyContent: 'center', paddingRight: 8 }}>
          <Txt weight={700} style={{ color: '#7EE2B8', fontSize: 15 }}>WhatsApp</Txt>
        </Pressable>
        <LanguageSwitch variant="onColor" activeColor="#5A1430" />
      </View>

      <View>
        <Txt weight={500} style={styles.date}>
          {today}
        </Txt>
        <Txt weight={700} style={styles.hello} accessibilityRole="header">
          {t('home.hello')}
        </Txt>
      </View>

      <SideCard
        href="/stock"
        color={colors.stock}
        deep={colors.stockDeep}
        Icon={BoxIcon}
        title={t('home.stock')}
        subtitle={t('home.stockSub')}
        chips={stockChips}
      />
      <SideCard
        href="/orders"
        color={colors.orders}
        deep={colors.ordersDeep}
        Icon={ClipboardIcon}
        title={t('home.orders')}
        subtitle={t('home.ordersSub')}
        chips={orderChips}
      />
    </SafeAreaView>
    </View>
  );
}

type CardProps = {
  href: '/stock' | '/orders';
  color: string;
  deep: string;
  chips?: { label: string; strong?: boolean }[];
  Icon: ComponentType<{ size?: number; color?: string }>;
  title: string;
  subtitle: string;
};

// Home tiles: two different light colours so Stock and Orders are told apart at a glance.
const TILE = {
  stock: {
    gradient: ['#F3FCD6', '#D3F26A'] as const,
    title: '#16181D',
    sub: '#3D4A14',
    iconBg: colors.ink,
    icon: colors.lime,
    chevron: colors.ink,
    chipBg: 'rgba(22,24,29,0.08)',
    chipText: '#16181D',
    strongBg: colors.ink,
    strongText: colors.lime,
  },
  orders: {
    gradient: ['#EEF4FF', '#BED5FF'] as const,
    title: '#0F2A5C',
    sub: '#2A4A82',
    iconBg: colors.orders,
    icon: '#fff',
    chevron: colors.ordersDeep,
    chipBg: 'rgba(15,42,92,0.08)',
    chipText: '#0F2A5C',
    strongBg: colors.orders,
    strongText: '#fff',
  },
} as const;

function SideCard({ href, chips = [], Icon, title, subtitle }: CardProps) {
  const { t } = useTranslation();
  const c = href === '/stock' ? TILE.stock : TILE.orders;
  return (
    <Pressable
      accessibilityRole="link"
      accessibilityLabel={t('home.open', { name: title })}
      onPress={() => router.push(href)}
      style={({ pressed }) => [styles.card, { overflow: 'hidden' }, pressed && { opacity: 0.92 }]}>
      <LinearGradient colors={c.gradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={StyleSheet.absoluteFill} />
      <View style={styles.cardTop}>
        <View style={[styles.iconBox, { backgroundColor: c.iconBg }]}>
          <Icon size={30} color={c.icon} />
        </View>
        <ChevronRight color={c.chevron} />
      </View>
      <View>
        <Txt weight={700} style={[styles.cardTitle, { color: c.title }]}>
          {title}
        </Txt>
        <Txt style={[styles.cardSub, { color: c.sub }]}>{subtitle}</Txt>
        {chips.length ? (
          <View style={styles.chips}>
            {chips.map((chip) => (
              <View key={chip.label} style={[styles.chip, { backgroundColor: chip.strong ? c.strongBg : c.chipBg }]}>
                <Txt weight={chip.strong ? 700 : 600} style={{ fontSize: 13, color: chip.strong ? c.strongText : c.chipText }}>
                  {chip.label}
                </Txt>
              </View>
            ))}
          </View>
        ) : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, paddingHorizontal: 20, paddingTop: 12, paddingBottom: 24, gap: 14 },
  top: { flexDirection: 'row', justifyContent: 'flex-end', alignItems: 'center' },
  date: { fontSize: 13, color: '#E3B5C6' },
  hello: { fontSize: 28, letterSpacing: -0.3, marginTop: 2, color: '#fff' },
  card: { flex: 1, borderRadius: 24, padding: 22, justifyContent: 'space-between' },
  cardTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start' },
  iconBox: {
    width: 56,
    height: 56,
    borderRadius: 16,
    backgroundColor: 'rgba(255,255,255,0.18)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  cardTitle: { fontSize: 32, color: '#fff', letterSpacing: -0.3 },
  cardSub: { fontSize: 15, marginTop: 4 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 14 },
  chip: { backgroundColor: 'rgba(255,255,255,0.2)', paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999 },
});
