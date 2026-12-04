import { router } from 'expo-router';
import type { ComponentType } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { BoxIcon, ChevronRight, ClipboardIcon } from '@/components/icons';
import { LanguageSwitch } from '@/components/language-switch';
import { Txt } from '@/components/txt';
import { useOrderSummary } from '@/lib/orders';
import { useOwnerKey } from '@/lib/owner-key';
import { useScreenActive } from '@/lib/whatsapp-chats';
import { useNewRequestCount } from '@/lib/whatsapp-requests';
import { useSummary } from '@/lib/stock';
import { LinearGradient } from 'expo-linear-gradient';

import { colors } from '@/theme';

// Home: two separate sides, Stock (orange) and Orders (blue). Nothing else.
export default function Home() {
  const { t, i18n } = useTranslation();
  const today = new Intl.DateTimeFormat(i18n.language === 'te' ? 'te-IN' : 'en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
  }).format(new Date());
  const fmt = (v: number) => v.toLocaleString('en-IN');
  const stock = useSummary().data;
  const stockChips = stock
    ? [
        { label: t('home.pieces', { count: stock.pieces, n: fmt(stock.pieces) }) },
        ...(stock.low_models > 0 ? [{ label: t('home.low', { count: stock.low_models, n: fmt(stock.low_models) }), strong: true }] : []),
      ]
    : [];
  const orders = useOrderSummary().data;
  // New WhatsApp customer requests; hidden when zero or on any error (e.g. locked or older server).
  const requests = useNewRequestCount(useScreenActive(), useOwnerKey());
  const orderChips = orders
    ? [
        ...(orders.new > 0 ? [{ label: t('home.newOrders', { count: orders.new, n: fmt(orders.new) }) }] : []),
        ...(orders.due_this_week > 0 ? [{ label: t('home.dueWeek', { count: orders.due_this_week, n: fmt(orders.due_this_week) }), strong: true }] : []),
      ]
    : [];

  return (
    <View style={{ flex: 1, backgroundColor: HOME_BG }}>
    <SafeAreaView style={styles.screen}>
      <View style={[styles.top, { justifyContent: 'space-between' }]}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 16 }}>
          <Pressable accessibilityRole="link" onPress={() => router.push('/whatsapp')} style={{ minHeight: 44, justifyContent: 'center' }}>
            <Txt weight={700} style={{ color: '#1E9E5A', fontSize: 15 }}>WhatsApp</Txt>
          </Pressable>
          <Pressable accessibilityRole="link" accessibilityLabel={requests > 0 ? t('chats.homeRequests', { name: t('chats.title'), n: requests }) : undefined}
            onPress={() => router.push('/chats')} style={{ minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 6, paddingRight: 8 }}>
            <Txt weight={700} style={{ color: '#1E9E5A', fontSize: 15 }}>{t('chats.title')}</Txt>
            {requests > 0 ? <View style={styles.badge}>
              <Txt weight={700} style={{ fontSize: 11, lineHeight: 16, color: colors.onLime }}>{requests > 99 ? '99+' : requests}</Txt>
            </View> : null}
          </Pressable>
        </View>
        <LanguageSwitch variant="soft" />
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

// Home: soft lavender-white background; pale green Stock tile and pale blue Orders tile, each
// with a matching border, so the two sides are told apart at a glance.
const HOME_BG = '#F4F5FA';
const TILE = {
  stock: {
    gradient: ['#F4FCE9', '#E3F6CC'] as const,
    border: '#CFEBB3',
    title: '#1E2A12',
    sub: '#465040',
    iconBg: '#1F5A2B',
    icon: colors.lime,
    chevron: '#1E2A12',
    chipBg: 'rgba(30,60,20,0.09)',
    chipText: '#2E3A24',
    strongBg: '#FFE7A3',
    strongText: '#6B4E00',
  },
  orders: {
    gradient: ['#EAF1FF', '#DCE8FC'] as const,
    border: '#BCD0F4',
    title: '#0F2A5C',
    sub: '#2A4A82',
    iconBg: colors.orders,
    icon: '#fff',
    chevron: '#0F2A5C',
    chipBg: 'rgba(15,42,92,0.08)',
    chipText: '#0F2A5C',
    strongBg: '#FFE7A3',
    strongText: '#6B4E00',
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
      style={({ pressed }) => [styles.card, { overflow: 'hidden', borderWidth: 1.5, borderColor: c.border }, pressed && { opacity: 0.92 }]}>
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
  badge: { minWidth: 20, height: 20, borderRadius: 10, paddingHorizontal: 5, backgroundColor: colors.lime, borderWidth: 1, borderColor: colors.onLime, alignItems: 'center', justifyContent: 'center' },
  top: { flexDirection: 'row', justifyContent: 'flex-end', alignItems: 'center' },
  date: { fontSize: 13, color: '#6B7080' },
  hello: { fontSize: 28, letterSpacing: -0.3, marginTop: 2, color: '#2B2F3A' },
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
