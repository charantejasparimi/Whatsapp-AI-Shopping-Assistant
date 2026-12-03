import { Image } from 'expo-image';
import { router, useLocalSearchParams } from 'expo-router';
import { useDeferredValue, useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, StyleSheet, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ChevronRight } from '@/components/icons';
import { BarChartIcon, CloseIcon, DownloadIcon, PlusIcon, SearchIcon } from '@/components/icons-extra';
import { SideScreen } from '@/components/side-screen';
import { Txt } from '@/components/txt';
import { shortDate, statusColours, useArchiveOrder, useOrders, useOrderSummary, type OrderRow, type OrderType } from '@/lib/orders';
import { rupees } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

export default function OrdersList() {
  const { t, i18n } = useTranslation();
  const insets = useSafeAreaInsets();
  const params = useLocalSearchParams<{ archived?: string; type?: string }>();
  const [type, setType] = useState<OrderType>(params.type === 'printing' ? 'printing' : 'tailoring');
  const [q, setQ] = useState('');
  const query = useDeferredValue(q);
  const summary = useOrderSummary().data;
  const orders = useOrders({ type, q: query });

  // "Order archived · Undo" for 8 seconds after archiving from the edit screen.
  const [dismissed, setDismissed] = useState<string | null>(null);
  const archive = useArchiveOrder();
  const archivedId = params.archived && params.archived !== dismissed ? Number(params.archived) : null;
  useEffect(() => {
    if (!params.archived) return;
    const id = params.archived;
    const timer = setTimeout(() => setDismissed(id), 8000);
    return () => clearTimeout(timer);
  }, [params.archived]);

  const openCount = summary ? (type === 'tailoring' ? summary.tailoring_open : summary.printing_open) : null;

  return (
    <SideScreen
      title={t('orders.title')}
      subtitle={openCount != null ? t(type === 'tailoring' ? 'orders.subTailoring' : 'orders.subPrinting', { count: openCount }) : undefined}
      color={colors.orders}
      deep={colors.ordersDeep}
      action={
        <Pressable
          accessibilityRole="link"
          accessibilityLabel={t('download.title')}
          onPress={() => router.push('/download')}
          style={styles.downloadBtn}>
          <DownloadIcon />
        </Pressable>
      }>
      <View style={styles.tabs} accessibilityRole="tablist">
        {(['tailoring', 'printing'] as const).map((k) => {
          const on = type === k;
          const n = summary ? (k === 'tailoring' ? summary.tailoring_open : summary.printing_open) : null;
          return (
            <Pressable
              key={k}
              accessibilityRole="tab"
              accessibilityState={{ selected: on }}
              onPress={() => setType(k)}
              style={[styles.tab, on && { backgroundColor: colors.orders }]}>
              <Txt weight={700} style={{ fontSize: 14, color: on ? '#fff' : colors.ink }} numberOfLines={1}>
                {t(`orders.${k}`)}
                {n != null ? ` · ${n}` : ''}
              </Txt>
            </Pressable>
          );
        })}
        <Pressable
          accessibilityRole="link"
          accessibilityLabel={t('stats.title')}
          onPress={() => router.push('/orders/stats')}
          style={[styles.tab, styles.statsTab]}>
          <BarChartIcon />
          <Txt weight={700} style={{ fontSize: 14, color: colors.ink }} numberOfLines={1}>
            {t('stats.tab')}
          </Txt>
        </Pressable>
      </View>

      <View style={styles.searchWrap}>
        <View style={styles.search}>
          <SearchIcon />
          <TextInput
            value={q}
            onChangeText={setQ}
            placeholder={t('orders.search')}
            placeholderTextColor="#9A958B"
            accessibilityLabel={t('orders.search')}
            returnKeyType="search"
            autoCorrect={false}
            style={[styles.searchInput, { fontFamily: fontFamily(i18n.language, 400) }]}
          />
          {q ? (
            <Pressable accessibilityRole="button" accessibilityLabel={t('common.close')} onPress={() => setQ('')} hitSlop={10}>
              <CloseIcon />
            </Pressable>
          ) : null}
        </View>
      </View>

      <FlatList
        data={orders.data ?? []}
        keyExtractor={(o) => String(o.id)}
        renderItem={({ item }) => <OrderRowView o={item} />}
        contentContainerStyle={[styles.list, { paddingBottom: 100 + insets.bottom }]}
        keyboardShouldPersistTaps="handled"
        refreshing={orders.isRefetching && !orders.isPlaceholderData}
        onRefresh={() => void orders.refetch()}
        ListEmptyComponent={
          orders.isPending ? (
            <View style={styles.center}>
              <ActivityIndicator color={colors.orders} />
              <Txt style={styles.muted}>{t('common.wakingServer')}</Txt>
            </View>
          ) : orders.isError ? (
            <View style={styles.center}>
              <Txt style={styles.muted}>{t('common.networkError')}</Txt>
              <Pressable accessibilityRole="button" onPress={() => void orders.refetch()} style={styles.retry}>
                <Txt weight={700} style={{ color: colors.orders }}>
                  {t('common.tryAgain')}
                </Txt>
              </Pressable>
            </View>
          ) : (
            <Txt style={[styles.muted, { padding: 8 }]}>{q.trim() ? t('orders.noResults') : t('orders.empty')}</Txt>
          )
        }
      />

      {archivedId ? (
        <View style={[styles.snack, { bottom: 92 + insets.bottom }]} accessibilityLiveRegion="polite">
          <Txt weight={600} style={{ color: '#fff', flex: 1 }}>
            {t('orders.archived')}
          </Txt>
          <Pressable
            accessibilityRole="button"
            onPress={() => {
              archive.mutate({ id: archivedId, restore: true });
              setDismissed(params.archived ?? null);
            }}
            style={styles.snackBtn}>
            <Txt weight={700} style={{ color: '#9CC3F0' }}>
              {t('orders.undo')}
            </Txt>
          </Pressable>
        </View>
      ) : null}

      <Pressable
        accessibilityRole="button"
        onPress={() => router.push({ pathname: '/orders/new', params: { type } })}
        style={({ pressed }) => [styles.fab, { bottom: 24 + insets.bottom }, pressed && { opacity: 0.9 }]}>
        <PlusIcon />
        <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
          {t('orders.newOrder')}
        </Txt>
      </Pressable>
    </SideScreen>
  );
}

function OrderRowView({ o }: { o: OrderRow }) {
  const { t, i18n } = useTranslation();
  const pill = statusColours(o.status);
  const date = shortDate(o.due_date, i18n.language);
  return (
    <Pressable
      accessibilityRole="link"
      onPress={() => router.push(`/orders/${o.id}`)}
      style={({ pressed }) => [styles.row, pressed && { backgroundColor: '#F7FAFD' }]}>
      {o.cover_thumb_url ? (
        <Image source={{ uri: o.cover_thumb_url, cacheKey: `order-thumb-${o.id}` }} style={styles.thumb} contentFit="cover" />
      ) : null}
      <View style={{ flex: 1, minWidth: 0 }}>
        <Txt weight={700} style={{ fontSize: 16 }} numberOfLines={1}>
          {o.customer.name}
        </Txt>
        <Txt style={styles.meta} numberOfLines={1}>
          {o.title}
        </Txt>
        <View style={styles.rowBottom}>
          <Txt weight={600} style={{ fontSize: 13, color: o.overdue ? colors.danger : colors.ink }}>
            {o.due_date ? (o.overdue ? t('orders.overdue', { date }) : t('orders.due', { date })) : t('orders.noDue')}
          </Txt>
          {o.balance > 0 ? (
            <Txt weight={700} style={{ fontSize: 13, color: colors.danger }}>
              {t('orders.owed', { amount: rupees(o.balance) })}
            </Txt>
          ) : null}
        </View>
      </View>
      <View style={{ alignItems: 'flex-end', gap: 8 }}>
        <View style={[styles.pill, { backgroundColor: pill.bg }]}>
          <Txt weight={700} style={{ fontSize: 12, color: pill.fg }}>
            {t(`orders.status.${o.status}`)}
          </Txt>
        </View>
        <ChevronRight color={colors.muted} size={20} />
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  downloadBtn: { width: 48, height: 48, borderRadius: 14, backgroundColor: 'rgba(255,255,255,0.22)', alignItems: 'center', justifyContent: 'center' },
  tabs: { marginHorizontal: 20, marginTop: 14, backgroundColor: colors.chip, borderRadius: 14, padding: 4, flexDirection: 'row', gap: 4 },
  tab: { flex: 1, minWidth: 0, minHeight: 46, borderRadius: 11, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 6 },
  // Sized to its content (flex: 0 means zero width on web).
  statsTab: { flexGrow: 0, flexShrink: 0, flexBasis: 'auto', flexDirection: 'row', gap: 5, paddingHorizontal: 12 },
  searchWrap: { paddingHorizontal: 20, paddingTop: 12, paddingBottom: 10 },
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 14,
    paddingHorizontal: 14,
    minHeight: 52,
  },
  searchInput: { flex: 1, minWidth: 0, fontSize: 16, color: colors.ink, paddingVertical: 12, outlineStyle: 'none' } as never,
  list: { paddingHorizontal: 20, gap: 10 },
  row: {
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 16,
    padding: 14,
    flexDirection: 'row',
    gap: 12,
    alignItems: 'center',
  },
  thumb: { width: 52, height: 64, borderRadius: 10, backgroundColor: colors.chip },
  meta: { fontSize: 14, color: colors.muted, marginTop: 2 },
  rowBottom: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginTop: 6 },
  pill: { paddingHorizontal: 12, paddingVertical: 5, borderRadius: 999 },
  center: { alignItems: 'center', gap: 10, paddingVertical: 32 },
  muted: { color: colors.muted, fontSize: 14, textAlign: 'center' },
  retry: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 16 },
  fab: {
    position: 'absolute',
    right: 20,
    height: 56,
    paddingHorizontal: 22,
    borderRadius: 999,
    backgroundColor: colors.orders,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    shadowColor: '#143C6E',
    shadowOpacity: 0.3,
    shadowRadius: 16,
    shadowOffset: { width: 0, height: 6 },
    elevation: 6,
  },
  snack: {
    position: 'absolute',
    left: 20,
    right: 20,
    minHeight: 52,
    borderRadius: 14,
    backgroundColor: colors.ink,
    flexDirection: 'row',
    alignItems: 'center',
    paddingLeft: 16,
    paddingRight: 6,
  },
  snackBtn: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 12 },
});
