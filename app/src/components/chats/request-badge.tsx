import type { TFunction } from 'i18next';
import { StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import type { CustomerRequest, RequestKind } from '@/lib/whatsapp-requests';
import { ago, contactLabel, requestItemLine } from '@/lib/whatsapp-requests';
import { colors } from '@/theme';

import { Txt } from '../txt';

// Shared by the Requests list and the strip above a chat thread.
type T = TFunction;

export function sentence(item: CustomerRequest, t: T): string {
  const name = contactLabel(item.contact);
  const line = requestItemLine(item);
  if (item.kind === 'service') return item.note?.trim() ? `${name}: ${item.note.trim()}` : t('chats.reqService', { name });
  if (!line) return t(item.kind === 'order' ? 'chats.reqOrderNoItem' : 'chats.reqInterestNoItem', { name });
  return t(item.kind === 'order' ? 'chats.reqOrder' : 'chats.reqInterest', { name, item: line });
}

export function timeAgo(value: string, t: T): string {
  const a = ago(value);
  if (!a) {
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : '';
  }
  return a.unit === 'now' ? t('chats.agoNow') : t(`chats.ago_${a.unit}`, { n: a.n });
}

const KIND_STYLE: Record<RequestKind, { bg: string; fg: string; label: string }> = {
  order: { bg: colors.lime, fg: colors.onLime, label: 'chats.kind_order' },
  interest: { bg: colors.ordersTint, fg: colors.ordersDeep, label: 'chats.kind_interest' },
  service: { bg: '#FFF1CC', fg: '#7A4B00', label: 'chats.kind_service' },
};

export function KindBadge({ kind }: { kind: RequestKind }) {
  const { t } = useTranslation();
  const s = KIND_STYLE[kind] ?? KIND_STYLE.interest;
  return <View style={[styles.badge, { backgroundColor: s.bg }]}>
    <Txt weight={700} style={{ fontSize: 11, lineHeight: 16, color: s.fg }}>{t(s.label)}</Txt>
  </View>;
}

const styles = StyleSheet.create({
  badge: { borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2 },
});
