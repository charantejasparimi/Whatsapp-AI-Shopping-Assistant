import { useRef, useState, type ComponentRef, type ReactNode } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { ChevronLeft } from '../icons';
import { Txt } from '../txt';
import type { ChatContact, ChatMessage, ChatProduct } from '@/lib/whatsapp-chats';
import { messageDay, resume, useChatHistory } from '@/lib/whatsapp-chats';
import type { CustomerRequest } from '@/lib/whatsapp-requests';
import { colors } from '@/theme';

import { ChatBubble, GREEN } from './chat-bubble';
import { KindBadge, sentence } from './request-badge';
import { StateBanner } from './state-banner';

// Read-only conversation for one approved contact. Viewing or switching sends nothing.
export function ChatThread({ contact, active, ownerKey, onBack, requests, onOpenRequests }: {
  contact: ChatContact;
  active: boolean;
  ownerKey: string;
  onBack?: () => void;
  // This contact's open (new) requests; the strip shows at most two.
  requests?: CustomerRequest[];
  onOpenRequests?: () => void;
}) {
  const { t } = useTranslation();
  const history = useChatHistory(contact.id, active, ownerKey);
  const [busy, setBusy] = useState(false);
  const [resumeError, setResumeError] = useState(false);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const doResume = async () => {
    if (busy) return;
    setBusy(true); setResumeError(false);
    try { await resume(contact.id, ownerKey); history.retry(); }
    catch { setResumeError(true); }
    finally { setBusy(false); }
  };
  const data = history.data;
  return <View style={styles.pane}>
    <View style={styles.heading}>
      {onBack ? <Pressable accessibilityRole="button" accessibilityLabel={t('chats.back')} onPress={onBack} style={styles.back}>
        <ChevronLeft color={GREEN} />
        <Txt weight={700} style={{ color: GREEN, fontSize: 15 }}>{t('chats.back')}</Txt>
      </Pressable> : null}
      <Txt weight={700} style={{ fontSize: 19 }} accessibilityRole="header" numberOfLines={1}>{contact.name || contact.phone}</Txt>
      {contact.name ? <Txt style={styles.muted}>{contact.phone}</Txt> : null}
    </View>
    {requests?.length ? <RequestStrip requests={requests} onPress={onOpenRequests} /> : null}
    <ScrollView ref={scroll} contentContainerStyle={styles.body} onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: false })}>
      {history.loading && !data && !history.error ? <ActivityIndicator color={GREEN} style={{ marginTop: 24 }} /> : null}
      {history.error && history.error !== 'key' ? <Notice alert text={t(history.error === 'unavailable' ? 'chats.unavailable' : history.error === 'denied' ? 'chats.accessDenied' : data ? 'chats.historyError' : 'common.networkError')} action={t('common.tryAgain')} onPress={history.retry} /> : null}
      {data ? <>
        <StateBanner history={data} busy={busy} error={resumeError} onResume={() => void doResume()} />
        {!data.messages.length ? <Txt style={[styles.muted, { textAlign: 'center', marginVertical: 16 }]}>{t(data.history_available ? 'chats.empty' : 'chats.noHistory')}</Txt> : null}
        <MessageList messages={data.messages.slice(-10)} products={data.products} />
        <Txt style={[styles.muted, { textAlign: 'center' }]}>{t('chats.latestNote')}</Txt>
      </> : null}
    </ScrollView>
  </View>;
}

function RequestStrip({ requests, onPress }: { requests: CustomerRequest[]; onPress?: () => void }) {
  const { t } = useTranslation();
  return <View style={styles.strip} accessibilityLabel={t('chats.openRequests', { n: requests.length })}>
    {requests.slice(0, 2).map((item) => <Pressable key={item.id} accessibilityRole="button" accessibilityHint={t('chats.openRequestsHint')} onPress={onPress}
      style={({ pressed }) => [styles.stripRow, pressed && { opacity: 0.8 }]}>
      <KindBadge kind={item.kind} />
      <Txt numberOfLines={1} style={styles.stripText}>{sentence(item, t)}</Txt>
    </Pressable>)}
    {requests.length > 2 ? <Pressable accessibilityRole="button" onPress={onPress} style={styles.stripMore}>
      <Txt weight={600} style={[styles.muted, { color: GREEN }]}>{t('chats.moreRequests', { n: requests.length - 2 })}</Txt>
    </Pressable> : null}
  </View>;
}

// Bubbles with compact date separators. Shared with the simulator.
export function MessageList({ messages, products, simulated = false, selectedId, onSelect }: {
  messages: ChatMessage[];
  products?: Record<string, ChatProduct>;
  simulated?: boolean;
  selectedId?: string | null;
  onSelect?: (message: ChatMessage) => void;
}) {
  const { i18n } = useTranslation();
  const byId = new Map(messages.map((m) => [m.id, m]));
  const rows: ReactNode[] = [];
  let lastDay = '';
  for (const message of messages) {
    const day = messageDay(message.created_at, i18n.language);
    if (day && day !== lastDay) {
      rows.push(<View key={`day-${message.id}`} style={styles.day}><Txt weight={600} style={styles.dayText}>{day}</Txt></View>);
      lastDay = day;
    }
    const quote = message.quoted_text ?? (message.reply_to_id ? byId.get(message.reply_to_id)?.text ?? null : null);
    rows.push(<ChatBubble key={message.id} message={message} products={products} quote={quote} simulated={simulated}
      selected={selectedId === message.id}
      onPress={onSelect && message.direction === 'out' ? () => onSelect(message) : undefined} />);
  }
  return <View style={{ gap: 8 }}>{rows}</View>;
}

export function Notice({ text, action, onPress, alert = false }: { text: string; action?: string; onPress?: () => void; alert?: boolean }) {
  return <View style={styles.notice} accessibilityRole={alert ? 'alert' : undefined}>
    <Txt style={{ fontSize: 14, lineHeight: 21, color: alert ? colors.danger : colors.muted }}>{text}</Txt>
    {action && onPress ? <Pressable accessibilityRole="button" onPress={onPress} style={styles.retry}>
      <Txt weight={700} style={{ color: GREEN, fontSize: 14 }}>{action}</Txt>
    </Pressable> : null}
  </View>;
}

const styles = StyleSheet.create({
  pane: { flex: 1, minWidth: 0 },
  heading: { paddingHorizontal: 16, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: colors.line, backgroundColor: '#fff', gap: 2 },
  back: { flexDirection: 'row', alignItems: 'center', gap: 2, minHeight: 44, alignSelf: 'flex-start' },
  body: { padding: 16, gap: 10, paddingBottom: 32 },
  muted: { fontSize: 13, lineHeight: 20, color: colors.muted },
  day: { alignSelf: 'center', backgroundColor: colors.chip, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 2, marginVertical: 4 },
  dayText: { fontSize: 11, lineHeight: 17, color: colors.muted },
  notice: { backgroundColor: '#fff', borderRadius: 12, borderWidth: 1, borderColor: colors.line, padding: 12, gap: 8 },
  strip: { paddingHorizontal: 16, paddingVertical: 8, gap: 6, backgroundColor: colors.stockTint, borderBottomWidth: 1, borderBottomColor: colors.line },
  stripRow: { minHeight: 36, flexDirection: 'row', alignItems: 'center', gap: 8 },
  stripText: { flex: 1, minWidth: 0, fontSize: 13, lineHeight: 20 },
  stripMore: { minHeight: 32, justifyContent: 'center', alignSelf: 'flex-start' },
  retry: { minHeight: 44, borderWidth: 1, borderColor: GREEN, borderRadius: 10, paddingHorizontal: 14, alignItems: 'center', justifyContent: 'center', alignSelf: 'flex-start' },
});
