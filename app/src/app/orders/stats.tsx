import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Modal, Pressable, RefreshControl, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { shortDate } from '@/lib/orders';
import { daysUntil, monthLabel, monthOnly, useOrderStats, type DueSoon, type OrderStats } from '@/lib/stats';
import { rupees } from '@/lib/stock';
import { colors } from '@/theme';

const STATUS_COLOURS = { new: '#174A85', in_work: '#5B93D3', ready: '#A9C8EA', delivered: '#D5D0C4' } as const;
const STATUS_KEYS = ['new', 'in_work', 'ready', 'delivered'] as const;

export default function OrderStatsScreen() {
  const { t, i18n } = useTranslation();
  const [month, setMonth] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const stats = useOrderStats(month);
  const s = stats.data;
  const lang = i18n.language;

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView
        contentContainerStyle={styles.body}
        refreshControl={<RefreshControl refreshing={stats.isRefetching && !stats.isPlaceholderData} onRefresh={() => void stats.refetch()} />}>
        <TopBar backLabel={t('orders.title')} backTo="/orders" color={colors.orders} />

        <View style={styles.titleRow}>
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {t('stats.title')}
          </Txt>
          {s ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={t('stats.pickMonth')}
              onPress={() => setPicking(true)}
              style={styles.monthPill}>
              <Txt weight={700} style={{ fontSize: 14 }}>
                {monthOnly(s.month, lang)}
              </Txt>
              <Txt weight={700} style={{ fontSize: 12, color: colors.muted }}>
                ▾
              </Txt>
            </Pressable>
          ) : null}
        </View>

        {!s ? (
          <View style={styles.center}>
            {stats.isError ? (
              <>
                <Txt style={styles.muted}>{t('common.networkError')}</Txt>
                <Pressable accessibilityRole="button" onPress={() => void stats.refetch()} style={styles.retry}>
                  <Txt weight={700} style={{ color: colors.orders }}>
                    {t('common.tryAgain')}
                  </Txt>
                </Pressable>
              </>
            ) : (
              <>
                <ActivityIndicator color={colors.orders} />
                <Txt style={styles.muted}>{t('common.wakingServer')}</Txt>
              </>
            )}
          </View>
        ) : (
          <Stats s={s} />
        )}
      </ScrollView>

      <Modal visible={picking} transparent animationType="slide" onRequestClose={() => setPicking(false)}>
        <Pressable style={styles.backdrop} onPress={() => setPicking(false)} accessibilityLabel={t('common.close')} />
        <SafeAreaView edges={['bottom']} style={styles.sheet}>
          <Txt weight={700} style={{ fontSize: 18, paddingHorizontal: 20, paddingTop: 16 }} accessibilityRole="header">
            {t('stats.pickMonth')}
          </Txt>
          <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 10, gap: 8 }}>
            {(s?.months ?? []).map((m) => {
              const on = m === s?.month;
              return (
                <Pressable
                  key={m}
                  accessibilityRole="button"
                  accessibilityState={{ selected: on }}
                  onPress={() => {
                    setMonth(m);
                    setPicking(false);
                  }}
                  style={[styles.monthOption, on && { borderColor: colors.orders, borderWidth: 2, backgroundColor: '#E1ECF7' }]}>
                  <Txt weight={on ? 700 : 600} style={{ fontSize: 16 }}>
                    {monthLabel(m, lang)}
                  </Txt>
                </Pressable>
              );
            })}
          </ScrollView>
        </SafeAreaView>
      </Modal>
    </SafeAreaView>
  );
}

function Stats({ s }: { s: OrderStats }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const statusTotal = STATUS_KEYS.reduce((n, k) => n + s.by_status[k], 0);
  const typeMax = Math.max(1, ...s.by_type.map((x) => x.value));

  return (
    <View style={{ gap: 14 }}>
      <View style={styles.hero} accessibilityRole="summary">
        <Txt weight={600} style={{ color: '#fff', fontSize: 14, opacity: 0.95 }}>
          {t('stats.toCollect')}
        </Txt>
        <Txt weight={700} style={{ color: '#fff', fontSize: 38, letterSpacing: -0.5, marginTop: 2 }}>
          {rupees(s.to_collect.amount)}
        </Txt>
        <Txt style={{ color: '#fff', fontSize: 13, opacity: 0.95, marginTop: 2 }}>
          {t('stats.fromOrders', { count: s.to_collect.orders })}
        </Txt>
      </View>

      <View style={styles.pair}>
        <View style={styles.tile}>
          <Txt weight={600} style={styles.tileLabel}>
            {t('stats.orderValue')}
          </Txt>
          <Txt weight={700} style={styles.tileValue}>
            {rupees(s.order_value)}
          </Txt>
          <Txt style={styles.tileSub}>{t('stats.ordersCreated', { count: s.orders_created })}</Txt>
        </View>
        <View style={styles.tile}>
          <Txt weight={600} style={styles.tileLabel}>
            {t('stats.received')}
          </Txt>
          <Txt weight={700} style={styles.tileValue}>
            {rupees(s.received)}
          </Txt>
        </View>
      </View>

      <View style={styles.card}>
        <Txt weight={700} style={styles.h2} accessibilityRole="header">
          {t('stats.where')}
        </Txt>
        <View style={styles.bar} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
          {statusTotal === 0 ? (
            <View style={{ flex: 1, backgroundColor: colors.chip }} />
          ) : (
            STATUS_KEYS.filter((k) => s.by_status[k] > 0).map((k) => (
              <View key={k} style={{ flex: s.by_status[k], backgroundColor: STATUS_COLOURS[k] }} />
            ))
          )}
        </View>
        <View style={styles.statusGrid}>
          {STATUS_KEYS.map((k) => (
            <View key={k} style={styles.statusCell}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5 }}>
                <View style={[styles.dot, { backgroundColor: STATUS_COLOURS[k] }]} />
                <Txt weight={700} style={{ fontSize: 22 }}>
                  {s.by_status[k]}
                </Txt>
              </View>
              <Txt weight={600} style={{ fontSize: 12, color: colors.muted, textAlign: 'center' }} numberOfLines={2}>
                {t(`stats.status.${k}`)}
              </Txt>
            </View>
          ))}
        </View>
        {statusTotal === 0 ? <Txt style={styles.muted}>{t('stats.noOrders')}</Txt> : null}
      </View>

      <View style={styles.card}>
        <Txt weight={700} style={styles.h2} accessibilityRole="header">
          {t('stats.types')}
        </Txt>
        <View style={{ gap: 12 }}>
          {(['tailoring', 'printing'] as const).map((type, i) => {
            const row = s.by_type.find((x) => x.type === type) ?? { type, orders: 0, value: 0 };
            return (
              <View key={type}>
                <View style={styles.typeRow}>
                  <Txt weight={600} style={{ fontSize: 14, flexShrink: 1 }}>
                    {t(`orders.${type}`)} · {t('stats.ordersCount', { count: row.orders })}
                  </Txt>
                  <Txt weight={700} style={{ fontSize: 14 }}>
                    {rupees(row.value)}
                  </Txt>
                </View>
                <View style={styles.track}>
                  <View
                    style={{
                      width: `${Math.round((row.value / typeMax) * 100)}%`,
                      height: 12,
                      borderRadius: 999,
                      backgroundColor: i === 0 ? colors.orders : '#5B93D3',
                    }}
                  />
                </View>
              </View>
            );
          })}
        </View>
      </View>

      <View style={styles.card}>
        <Txt weight={700} style={styles.h2} accessibilityRole="header">
          {t('stats.dueSoon')}
        </Txt>
        {s.due_soon.length === 0 ? (
          <Txt style={styles.muted}>{t('stats.nothingDue')}</Txt>
        ) : (
          s.due_soon.map((d, i) => <DueRow key={d.id} d={d} last={i === s.due_soon.length - 1} lang={lang} />)
        )}
      </View>
    </View>
  );
}

function DueRow({ d, last, lang }: { d: DueSoon; last: boolean; lang: string }) {
  const { t } = useTranslation();
  const days = daysUntil(d.due_date);
  // Red: overdue or today. Amber: within 3 days. Green: later.
  const tone =
    d.overdue || days <= 0
      ? { bg: '#F8E4E1', fg: '#8E2A21' }
      : days <= 3
        ? { bg: '#FCEBCB', fg: '#7A4300' }
        : { bg: '#DDF0E4', fg: '#1E6B45' };
  const pill = d.overdue && days < 0 ? t('stats.overdue') : days === 0 ? t('stats.today') : shortDate(d.due_date, lang);

  return (
    <Pressable
      accessibilityRole="link"
      onPress={() => router.push(`/orders/${d.id}`)}
      style={({ pressed }) => [styles.dueRow, !last && styles.dueBorder, pressed && { backgroundColor: '#F7F5F0' }]}>
      <View style={[styles.duePill, { backgroundColor: tone.bg }]}>
        <Txt weight={700} style={{ fontSize: 12, color: tone.fg, textAlign: 'center' }} numberOfLines={2}>
          {pill}
        </Txt>
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Txt weight={700} style={{ fontSize: 15 }} numberOfLines={1}>
          {d.customer_name}
        </Txt>
        <Txt style={{ fontSize: 13, color: colors.muted }} numberOfLines={1}>
          {d.title}
        </Txt>
      </View>
      {d.balance > 0 ? (
        <Txt weight={700} style={{ fontSize: 13, color: tone.fg }} numberOfLines={1}>
          {t('stats.owed', { amount: rupees(d.balance) })}
        </Txt>
      ) : (
        <Txt weight={600} style={{ fontSize: 12, color: colors.ok }}>
          {t('stats.paid')}
        </Txt>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 32, gap: 14, maxWidth: 560, width: '100%', alignSelf: 'center' },
  titleRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  title: { fontSize: 26, letterSpacing: -0.2, flexShrink: 1 },
  monthPill: {
    minHeight: 44,
    paddingHorizontal: 14,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  center: { alignItems: 'center', gap: 10, paddingVertical: 40 },
  muted: { color: colors.muted, fontSize: 14, textAlign: 'center' },
  retry: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 16 },
  hero: { backgroundColor: colors.orders, borderRadius: 20, padding: 18 },
  pair: { flexDirection: 'row', gap: 10 },
  tile: { flex: 1, minWidth: 0, backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 14 },
  tileLabel: { fontSize: 13, color: colors.muted },
  tileValue: { fontSize: 22, marginTop: 2 },
  tileSub: { fontSize: 12, color: colors.muted, marginTop: 2 },
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 14, gap: 12 },
  h2: { fontSize: 16 },
  bar: { flexDirection: 'row', height: 16, borderRadius: 999, overflow: 'hidden', gap: 2 },
  statusGrid: { flexDirection: 'row', gap: 4 },
  statusCell: { flex: 1, minWidth: 0, alignItems: 'center', gap: 2 },
  dot: { width: 10, height: 10, borderRadius: 999 },
  typeRow: { flexDirection: 'row', justifyContent: 'space-between', gap: 8 },
  track: { height: 12, borderRadius: 999, backgroundColor: '#EDE9DF', marginTop: 6, overflow: 'hidden' },
  dueRow: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10, minHeight: 56 },
  dueBorder: { borderBottomWidth: 1, borderBottomColor: '#EFEBE2' },
  // Grows to fit longer Telugu words like "గడువు దాటింది"; at least 72 px so rows line up.
  duePill: { minWidth: 72, maxWidth: 120, flexShrink: 0, alignItems: 'center', paddingVertical: 4, paddingHorizontal: 8, borderRadius: 999 },
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, maxHeight: '70%' },
  monthOption: {
    minHeight: 52,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
    justifyContent: 'center',
    paddingHorizontal: 16,
  },
});
