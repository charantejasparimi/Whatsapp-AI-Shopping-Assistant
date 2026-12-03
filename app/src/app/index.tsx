import { router } from 'expo-router';
import type { ComponentType } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { BoxIcon, ChevronRight, ClipboardIcon } from '@/components/icons';
import { LanguageSwitch } from '@/components/language-switch';
import { Txt } from '@/components/txt';
import { useOrderSummary } from '@/lib/orders';
import { useSummary } from '@/lib/stock';
import { colors } from '@/theme';

// Home: two separate sides, Stock (orange) and Orders (blue). Nothing else.
export default function Home() {
  const { t, i18n } = useTranslation();
  const today = new Intl.DateTimeFormat(i18n.language === 'te' ? 'te-IN' : 'en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
  }).format(new Date());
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
    <SafeAreaView style={styles.screen}>
      <View style={[styles.top, { justifyContent: 'space-between' }]}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 16 }}>
          <Pressable accessibilityRole="link" onPress={() => router.push('/whatsapp')} style={{ minHeight: 44, justifyContent: 'center' }}>
            <Txt weight={700} style={{ color: '#117C60', fontSize: 15 }}>WhatsApp</Txt>
          </Pressable>
          <Pressable accessibilityRole="link" onPress={() => router.push('/chats')} style={{ minHeight: 44, justifyContent: 'center', paddingRight: 8 }}>
            <Txt weight={700} style={{ color: '#117C60', fontSize: 15 }}>{t('chats.title')}</Txt>
          </Pressable>
        </View>
        <LanguageSwitch />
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

function SideCard({ href, color, deep, chips = [], Icon, title, subtitle }: CardProps) {
  const { t } = useTranslation();
  return (
    <Pressable
      accessibilityRole="link"
      accessibilityLabel={t('home.open', { name: title })}
      onPress={() => router.push(href)}
      style={({ pressed }) => [styles.card, { backgroundColor: color }, pressed && { opacity: 0.92 }]}>
      <View style={styles.cardTop}>
        <View style={styles.iconBox}>
          <Icon size={30} color="#fff" />
        </View>
        <ChevronRight />
      </View>
      <View>
        <Txt weight={700} style={styles.cardTitle}>
          {title}
        </Txt>
        <Txt style={styles.cardSub}>{subtitle}</Txt>
        {chips.length ? (
          <View style={styles.chips}>
            {chips.map((c) => (
              <View key={c.label} style={[styles.chip, c.strong && { backgroundColor: '#fff' }]}>
                <Txt weight={c.strong ? 700 : 600} style={{ fontSize: 13, color: c.strong ? deep : '#fff' }}>
                  {c.label}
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
  screen: { flex: 1, backgroundColor: colors.ground, paddingHorizontal: 20, paddingTop: 12, paddingBottom: 24, gap: 14 },
  top: { flexDirection: 'row', justifyContent: 'flex-end', alignItems: 'center' },
  date: { fontSize: 13, color: colors.muted },
  hello: { fontSize: 28, letterSpacing: -0.3, marginTop: 2 },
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
  cardSub: { fontSize: 15, color: '#fff', opacity: 0.95, marginTop: 4 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 14 },
  chip: { backgroundColor: 'rgba(255,255,255,0.2)', paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999 },
});
