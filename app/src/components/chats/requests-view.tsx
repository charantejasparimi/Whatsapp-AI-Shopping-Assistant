import { router } from 'expo-router';
import { Image } from 'expo-image';
import { useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { errorKind } from '@/lib/whatsapp-chats';
import type { CustomerRequest, LoadError, RequestFilter } from '@/lib/whatsapp-requests';
import { setRequestStatus } from '@/lib/whatsapp-requests';
import { colors } from '@/theme';

import { Txt } from '../txt';
import { GREEN } from './chat-bubble';
import { Notice } from './chat-thread';
import { KindBadge, sentence, timeAgo } from './request-badge';

type Props = {
  items: CustomerRequest[] | null;
  error: LoadError | null;
  loading: boolean;
  filter: RequestFilter;
  onFilter: (value: RequestFilter) => void;
  onRetry: () => void;
  onChanged: (item: CustomerRequest) => void;
  onOpenChat: (contactId: number) => void;
  ownerKey: string;
};

const FILTERS: RequestFilter[] = ['new', 'done', 'all'];

// Which customer wants which product. Marking done only changes the stored status; nothing is sent.
export function RequestsView({ items, error, loading, filter, onFilter, onRetry, onChanged, onOpenChat, ownerKey }: Props) {
  const { t } = useTranslation();
  return <ScrollView contentContainerStyle={styles.body}>
    <View style={styles.chips} accessibilityRole="radiogroup" accessibilityLabel={t('chats.requestsFilter')}>
      {FILTERS.map((value) => {
        const on = filter === value;
        return <Pressable key={value} accessibilityRole="radio" aria-checked={on} accessibilityState={{ checked: on }}
          onPress={() => onFilter(value)} style={[styles.chip, on && styles.chipOn]}>
          <Txt weight={700} style={{ fontSize: 14, color: on ? colors.lime : colors.ink }}>{t(`chats.filter_${value}`)}</Txt>
        </Pressable>;
      })}
    </View>
    {loading && !items && !error ? <ActivityIndicator color={GREEN} style={{ marginTop: 16 }} /> : null}
    {error === 'unavailable' ? <Notice text={t('chats.requestsUnavailable')} /> : null}
    {error && error !== 'unavailable' && error !== 'key' ? <Notice alert text={t(error === 'denied' ? 'chats.accessDenied' : items ? 'chats.requestsStale' : 'chats.requestsError')} action={t('common.tryAgain')} onPress={onRetry} /> : null}
    {items && !items.length ? <Notice text={t(filter === 'done' ? 'chats.requestsNoneDone' : filter === 'new' ? 'chats.requestsNoneNew' : 'chats.requestsEmpty')} /> : null}
    {items?.map((item) => <RequestCard key={item.id} item={item} ownerKey={ownerKey} onChanged={onChanged} onOpenChat={onOpenChat} />)}
  </ScrollView>;
}

function RequestCard({ item, ownerKey, onChanged, onOpenChat }: { item: CustomerRequest; ownerKey: string; onChanged: (item: CustomerRequest) => void; onOpenChat: (contactId: number) => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const done = item.status === 'done';
  const toggle = async () => {
    if (busy) return;
    setBusy(true); setFailed(null);
    try { onChanged(await setRequestStatus(item.id, done ? 'new' : 'done', ownerKey)); }
    catch (e) { const kind = errorKind(e); setFailed(t(kind === 'unavailable' ? 'chats.requestsUnavailable' : kind === 'key' ? 'chats.keyRequired' : 'chats.requestUpdateError')); }
    finally { setBusy(false); }
  };
  const time = timeAgo(item.created_at, t);
  return <View style={[styles.card, done && styles.cardDone]}>
    <View style={styles.top}>
      <Thumb item={item} />
      <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
        <View style={styles.metaRow}>
          <KindBadge kind={item.kind} />
          {done ? <View style={styles.doneTag}><Txt weight={600} style={styles.doneText}>{t('chats.statusDone')}</Txt></View> : null}
          {time ? <Txt style={styles.muted}>{time}</Txt> : null}
        </View>
        <Txt weight={600} style={styles.sentence}>{sentence(item, t)}</Txt>
        {item.kind !== 'service' && item.note ? <Txt style={styles.note} numberOfLines={3}>“{item.note}”</Txt> : null}
        <Txt style={styles.muted} numberOfLines={1}>{item.contact.name ? `${item.contact.name} · ${item.contact.phone}` : item.contact.phone}</Txt>
      </View>
    </View>
    <View style={styles.actions}>
      <Pressable accessibilityRole="button" accessibilityState={{ disabled: busy }} disabled={busy} onPress={() => void toggle()}
        style={[styles.primary, done && styles.secondary, busy && { opacity: 0.6 }]}>
        {busy ? <ActivityIndicator size="small" color={done ? colors.ink : colors.lime} /> : null}
        <Txt weight={700} style={{ fontSize: 14, color: done ? colors.ink : colors.lime }}>{t(done ? 'chats.markNew' : 'chats.markDone')}</Txt>
      </Pressable>
      <Pressable accessibilityRole="button" onPress={() => onOpenChat(item.contact.id)} style={styles.secondary}>
        <Txt weight={700} style={{ fontSize: 14, color: GREEN }}>{t('chats.openChat')}</Txt>
      </Pressable>
      {item.product ? <Pressable accessibilityRole="link" onPress={() => router.push(`/stock/${item.product!.id}`)} style={styles.secondary}>
        <Txt weight={700} style={{ fontSize: 14, color: colors.ink }}>{t('chats.viewItem')}</Txt>
      </Pressable> : null}
    </View>
    {failed ? <Txt accessibilityRole="alert" style={[styles.muted, { color: colors.danger }]}>{failed}</Txt> : null}
  </View>;
}

function Thumb({ item }: { item: CustomerRequest }) {
  const { t } = useTranslation();
  if (item.product?.thumb_url) {
    return <Image source={{ uri: item.product.thumb_url }} style={styles.thumb} contentFit="cover" accessibilityLabel={item.product.title ?? t('chats.photo')} />;
  }
  const service = item.kind === 'service';
  return <View style={[styles.thumb, styles.thumbIcon, service && { backgroundColor: '#FFF1CC' }]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
    <Txt weight={700} style={{ fontSize: 24, color: service ? '#7A4B00' : colors.muted }}>{service ? '✂' : '?'}</Txt>
  </View>;
}

const styles = StyleSheet.create({
  body: { padding: 16, gap: 12, paddingBottom: 40, width: '100%', maxWidth: 720, alignSelf: 'center' },
  chips: { flexDirection: 'row', gap: 8, flexWrap: 'wrap' },
  chip: { minHeight: 40, paddingHorizontal: 16, borderRadius: 999, borderWidth: 1, borderColor: colors.border, backgroundColor: '#fff', justifyContent: 'center' },
  chipOn: { backgroundColor: colors.ink, borderColor: colors.ink },
  card: { backgroundColor: '#fff', borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 14, gap: 12 },
  cardDone: { backgroundColor: '#FAFBF7' },
  top: { flexDirection: 'row', gap: 12 },
  thumb: { width: 64, height: 64, borderRadius: 12, backgroundColor: colors.chip },
  thumbIcon: { alignItems: 'center', justifyContent: 'center' },
  metaRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 6 },
  doneTag: { borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2, backgroundColor: colors.chip },
  doneText: { fontSize: 11, lineHeight: 16, color: colors.muted },
  sentence: { fontSize: 15, lineHeight: 22 },
  note: { fontSize: 14, lineHeight: 21, color: colors.ink, fontStyle: 'italic' },
  muted: { fontSize: 12, lineHeight: 18, color: colors.muted },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  primary: { minHeight: 44, flexDirection: 'row', gap: 6, paddingHorizontal: 14, borderRadius: 10, backgroundColor: colors.ink, alignItems: 'center', justifyContent: 'center' },
  secondary: { minHeight: 44, flexDirection: 'row', gap: 6, paddingHorizontal: 14, borderRadius: 10, borderWidth: 1, borderColor: colors.border, backgroundColor: '#fff', alignItems: 'center', justifyContent: 'center' },
});
