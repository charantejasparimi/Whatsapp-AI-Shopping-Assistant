import { Image } from 'expo-image';
import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Linking, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { KindBadge, timeAgo } from '@/components/chats/request-badge';
import { StockTabs } from '@/components/stock-tabs';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { useOwnerKey } from '@/lib/owner-key';
import { rupees } from '@/lib/stock';
import { useScreenActive } from '@/lib/whatsapp-chats';
import {
  contactLabel,
  requestPrice,
  setRequestStatus,
  useRequests,
  type CustomerRequest,
  type RequestFilter,
} from '@/lib/whatsapp-requests';
import { colors } from '@/theme';

// Stock -> Requests: which customers asked for which product (from the WhatsApp assistant),
// grouped by product so the owner sees demand next to stock.
type Group = { key: string; productId: number | null; title: string; brand: string | null; price: number | null; thumb: string | null; items: CustomerRequest[] };

function groupByProduct(items: CustomerRequest[], serviceTitle: string): Group[] {
  const map = new Map<string, Group>();
  for (const it of items) {
    const key = it.product ? `p${it.product.id}` : it.kind === 'service' ? 'service' : 'other';
    let g = map.get(key);
    if (!g) {
      g = {
        key,
        productId: it.product?.id ?? null,
        title: it.product?.title ?? serviceTitle,
        brand: it.product?.brand ?? null,
        price: it.product?.price ?? null,
        thumb: it.product?.thumb_url ?? null,
        items: [],
      };
      map.set(key, g);
    }
    g.items.push(it);
  }
  // Products with open orders first, then by most recent request.
  return [...map.values()].sort((a, b) => {
    const ao = a.items.some((i) => i.kind === 'order' && i.status === 'new') ? 1 : 0;
    const bo = b.items.some((i) => i.kind === 'order' && i.status === 'new') ? 1 : 0;
    if (ao !== bo) return bo - ao;
    return (b.items[0]?.created_at ?? '').localeCompare(a.items[0]?.created_at ?? '');
  });
}

export default function StockRequests() {
  const { t } = useTranslation();
  const active = useScreenActive();
  const ownerKey = useOwnerKey();
  const [filter, setFilter] = useState<RequestFilter>('new');
  const list = useRequests(filter, active, ownerKey);
  const [busy, setBusy] = useState<number | null>(null);
  const [failed, setFailed] = useState<number | null>(null);

  const toggle = async (item: CustomerRequest) => {
    setBusy(item.id);
    setFailed(null);
    try {
      const updated = await setRequestStatus(item.id, item.status === 'new' ? 'done' : 'new', ownerKey);
      list.remember(updated);
      list.retry();
    } catch {
      setFailed(item.id);
    } finally {
      setBusy(null);
    }
  };

  const groups = list.items ? groupByProduct(list.items, t('stockReq.serviceGroup')) : [];

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView contentContainerStyle={styles.body}>
        <TopBar backLabel={t('stock.title')} backTo="/stock" />
        <StockTabs active="requests" newRequests={list.count ?? 0} />
        <View style={{ gap: 4 }}>
          <Txt weight={700} style={styles.title} accessibilityRole="header">{t('stockReq.title')}</Txt>
          <Txt style={styles.hint}>{t('stockReq.hint')}</Txt>
        </View>

        <View style={styles.chips}>
          {(['new', 'done', 'all'] as const).map((f) => (
            <Pressable key={f} accessibilityRole="tab" accessibilityState={{ selected: filter === f }} onPress={() => setFilter(f)}
              style={[styles.chip, filter === f && styles.chipOn]}>
              <Txt weight={700} style={{ fontSize: 14, color: filter === f ? '#fff' : colors.ink }}>
                {t(`stockReq.filter_${f}`)}{f === 'new' && list.count ? ` · ${list.count}` : ''}
              </Txt>
            </Pressable>
          ))}
        </View>

        {list.error === 'key' || list.error === 'denied' ? (
          <View style={styles.notice}>
            <Txt style={{ color: colors.ink }}>{t('stockReq.locked')}</Txt>
            <Pressable accessibilityRole="link" onPress={() => router.push('/whatsapp')} style={styles.linkBtn}>
              <Txt weight={700} style={{ color: colors.ordersDeep }}>{t('stockReq.openWhatsapp')}</Txt>
            </Pressable>
          </View>
        ) : list.error && !list.items ? (
          <View style={styles.notice}>
            <Txt style={{ color: colors.danger }}>{t(list.error === 'unavailable' ? 'chats.reqUnavailable' : 'common.networkError')}</Txt>
            <Pressable accessibilityRole="button" onPress={list.retry} style={styles.linkBtn}>
              <Txt weight={700} style={{ color: colors.ink }}>{t('catalog.retry')}</Txt>
            </Pressable>
          </View>
        ) : !list.items ? (
          <ActivityIndicator color={colors.stock} style={{ marginTop: 24 }} />
        ) : groups.length === 0 ? (
          <View style={styles.empty}>
            <Txt weight={700} style={{ fontSize: 16 }}>{t(`stockReq.empty_${filter}`)}</Txt>
            <Txt style={[styles.hint, { textAlign: 'center' }]}>{t('stockReq.emptyHint')}</Txt>
          </View>
        ) : (
          groups.map((g) => (
            <View key={g.key} style={styles.card}>
              <Pressable
                accessibilityRole={g.productId ? 'link' : undefined}
                disabled={!g.productId}
                onPress={() => g.productId && router.push(`/stock/${g.productId}`)}
                style={styles.product}>
                {g.thumb ? (
                  <Image source={{ uri: g.thumb }} style={styles.thumb} contentFit="cover" />
                ) : (
                  <View style={[styles.thumb, styles.thumbEmpty]}>
                    <Txt style={{ fontSize: 22 }}>{g.productId ? '?' : '✂'}</Txt>
                  </View>
                )}
                <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
                  <Txt weight={700} numberOfLines={2} style={{ fontSize: 16 }}>{g.title}</Txt>
                  <Txt style={styles.hint}>
                    {[g.brand, g.price != null ? rupees(g.price) : null].filter(Boolean).join(' · ')}
                  </Txt>
                  <Txt weight={700} style={{ fontSize: 13, color: colors.ordersDeep }}>
                    {t('stockReq.people', { count: new Set(g.items.map((i) => i.contact.id)).size })}
                  </Txt>
                </View>
              </Pressable>

              {g.items.map((it) => {
                const variant = [it.colour_name, it.size_label].filter(Boolean).join(' · ');
                const price = requestPrice(it);
                return (
                  <View key={it.id} style={[styles.person, it.status === 'done' && { opacity: 0.6 }]}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <KindBadge kind={it.kind} />
                      <Txt weight={700} style={{ fontSize: 15 }}>{contactLabel(it.contact)}</Txt>
                      <Txt style={styles.hint}>{timeAgo(it.created_at, t)}</Txt>
                    </View>
                    <Txt style={{ fontSize: 14, color: colors.ink }}>
                      {it.kind === 'service'
                        ? it.note || t('stockReq.serviceNoNote')
                        : t(it.kind === 'order' ? 'stockReq.wants' : 'stockReq.asked', {
                            variant: variant || t('stockReq.anyVariant'),
                            price: price != null ? ` · ${rupees(price)}` : '',
                          })}
                    </Txt>
                    <Txt style={styles.hint}>{it.contact.phone}</Txt>
                    <View style={styles.actions}>
                      <Pressable accessibilityRole="button" disabled={busy === it.id} onPress={() => void toggle(it)}
                        style={[styles.action, it.status === 'new' && styles.actionDone]}>
                        {busy === it.id ? <ActivityIndicator size="small" color={colors.ink} /> : null}
                        <Txt weight={700} style={{ fontSize: 13, color: it.status === 'new' ? colors.onLime : colors.ink }}>
                          {t(it.status === 'new' ? 'stockReq.markDone' : 'stockReq.markNew')}
                        </Txt>
                      </Pressable>
                      <Pressable accessibilityRole="link" onPress={() => router.push('/chats')} style={styles.action}>
                        <Txt weight={700} style={{ fontSize: 13, color: colors.ink }}>{t('stockReq.openChat')}</Txt>
                      </Pressable>
                      <Pressable accessibilityRole="link" onPress={() => void Linking.openURL(`tel:${it.contact.phone.replace(/\s+/g, '')}`)}
                        style={styles.action}>
                        <Txt weight={700} style={{ fontSize: 13, color: colors.ink }}>{t('stockReq.call')}</Txt>
                      </Pressable>
                    </View>
                    {failed === it.id ? <Txt style={{ color: colors.danger, fontSize: 13 }}>{t('common.networkError')}</Txt> : null}
                  </View>
                );
              })}
            </View>
          ))
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 16, paddingBottom: 48, gap: 14, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 24 },
  hint: { fontSize: 13, color: colors.muted, lineHeight: 19 },
  chips: { flexDirection: 'row', gap: 8 },
  chip: { minHeight: 40, paddingHorizontal: 14, borderRadius: 999, justifyContent: 'center', backgroundColor: '#fff', borderWidth: 1, borderColor: colors.border },
  chipOn: { backgroundColor: colors.ink, borderColor: colors.ink },
  notice: { padding: 14, borderRadius: 14, backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, gap: 10 },
  linkBtn: { alignSelf: 'flex-start', minHeight: 40, justifyContent: 'center', paddingHorizontal: 12, borderRadius: 10, borderWidth: 1, borderColor: colors.border },
  empty: { padding: 24, alignItems: 'center', gap: 6, backgroundColor: '#fff', borderRadius: 16, borderWidth: 1, borderColor: colors.line },
  card: { backgroundColor: '#fff', borderRadius: 16, borderWidth: 1, borderColor: colors.line, overflow: 'hidden' },
  product: { flexDirection: 'row', gap: 12, padding: 12, alignItems: 'center', backgroundColor: '#FAFBF6' },
  thumb: { width: 64, height: 64, borderRadius: 12, backgroundColor: colors.chip },
  thumbEmpty: { alignItems: 'center', justifyContent: 'center' },
  person: { gap: 4, padding: 12, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border },
  actions: { flexDirection: 'row', gap: 8, marginTop: 4, flexWrap: 'wrap' },
  action: { minHeight: 36, paddingHorizontal: 12, borderRadius: 10, flexDirection: 'row', alignItems: 'center', gap: 6, borderWidth: 1, borderColor: colors.border, backgroundColor: '#fff' },
  actionDone: { backgroundColor: colors.lime, borderColor: colors.lime },
});
