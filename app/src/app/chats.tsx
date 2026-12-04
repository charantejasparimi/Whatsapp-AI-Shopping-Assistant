import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, TextInput, View, useWindowDimensions } from 'react-native';
import { useTranslation } from 'react-i18next';

import { CatalogueReadiness } from '@/components/catalogue-readiness';
import { GREEN, GREEN_DEEP } from '@/components/chats/chat-bubble';
import { ChatThread } from '@/components/chats/chat-thread';
import { ContactList } from '@/components/chats/contact-list';
import { RequestsView } from '@/components/chats/requests-view';
import { Simulator } from '@/components/chats/simulator';
import { SideScreen } from '@/components/side-screen';
import { Txt } from '@/components/txt';
import { setOwnerKey, useOwnerKey } from '@/lib/owner-key';
import { useChatContacts, useScreenActive } from '@/lib/whatsapp-chats';
import { useRequests, type RequestFilter } from '@/lib/whatsapp-requests';
import { colors, fontFamily } from '@/theme';

type Mode = 'live' | 'requests' | 'sim';
const MODES: Mode[] = ['live', 'requests', 'sim'];

// Chats: read-only view of approved test conversations, plus an offline simulator.
// Nothing on this screen sends a WhatsApp message.
export default function Chats() {
  const { t } = useTranslation();
  const { width } = useWindowDimensions();
  const wide = width >= 768;
  const active = useScreenActive();
  const ownerKey = useOwnerKey();
  const [mode, setMode] = useState<Mode>('live');
  const [picked, setPicked] = useState<number | null>(null);
  const [simNeedsKey, setSimNeedsKey] = useState(false);
  const [filter, setFilter] = useState<RequestFilter>('new');
  const contacts = useChatContacts(active && mode === 'live', ownerKey);
  // Open requests feed the tab count and the strip above a thread, so they poll on every tab
  // (every 10 s, only while this screen is focused and the app is in the foreground).
  const fresh = useRequests('new', active, ownerKey);
  const other = useRequests(filter, active && mode === 'requests' && filter !== 'new', ownerKey);
  const shown = filter === 'new' ? fresh : other;
  const newCount = fresh.error ? null : fresh.count;
  const list = contacts.contacts;
  // Wide screens open the first contact; reading sends nothing. Phones start on the list.
  const selectedId = list?.some((c) => c.id === picked) ? picked : wide ? list?.[0]?.id ?? null : null;
  const selected = list?.find((c) => c.id === selectedId) ?? null;
  const needsKey = mode === 'live' ? contacts.error === 'key' : mode === 'requests' ? shown.error === 'key' : simNeedsKey;
  const openFor = (contactId: number) => (fresh.items ?? []).filter((r) => r.contact.id === contactId && r.status === 'new');
  const openChat = (contactId: number) => { setPicked(contactId); setMode('live'); };
  const toRequests = () => { setFilter('new'); setMode('requests'); };

  const unlock = (value: string) => { setOwnerKey(value); setSimNeedsKey(false); contacts.retry(); fresh.retry(); other.retry(); };
  const lock = ownerKey ? <Pressable accessibilityRole="button" onPress={() => setOwnerKey('')} style={styles.lock}>
    <Txt weight={700} style={{ color: '#fff', fontSize: 13 }}>{t('chats.lock')}</Txt>
  </Pressable> : undefined;

  const side = <ScrollView contentContainerStyle={styles.listBody}>
    <ContactList contacts={list} error={contacts.error} loading={contacts.loading} selected={selectedId} onSelect={setPicked} onRetry={contacts.retry} />
    <CatalogueReadiness active={active && mode === 'live' && !needsKey} ownerKey={ownerKey} />
  </ScrollView>;

  let content;
  if (needsKey) content = <ScrollView contentContainerStyle={styles.listBody}><KeyPrompt onUnlock={unlock} /></ScrollView>;
  else if (mode === 'requests') content = <View style={styles.flex}>
    <RequestsView items={shown.items} error={shown.error} loading={shown.loading} filter={filter} onFilter={setFilter} ownerKey={ownerKey}
      onRetry={shown.retry} onOpenChat={openChat}
      onChanged={(item) => { fresh.remember(item); fresh.retry(); if (filter !== 'new') { other.remember(item); other.retry(); } }} />
  </View>;
  else if (mode === 'sim') content = <View style={[styles.flex, wide && styles.centered]}><Simulator ownerKey={ownerKey} onNeedKey={() => setSimNeedsKey(true)} /></View>;
  else if (wide) content = <View style={styles.split}>
    <View style={styles.left}>{side}</View>
    <View style={styles.flex}>
      {selected ? <ChatThread key={selected.id} contact={selected} active={active} ownerKey={ownerKey} requests={openFor(selected.id)} onOpenRequests={toRequests} />
        : <View style={styles.placeholder}><Txt style={styles.muted}>{t('chats.selectPrompt')}</Txt></View>}
    </View>
  </View>;
  else content = selected ? <ChatThread key={selected.id} contact={selected} active={active} ownerKey={ownerKey} requests={openFor(selected.id)} onOpenRequests={toRequests} onBack={() => setPicked(null)} /> : side;

  return <SideScreen title={t('chats.title')} subtitle={t('chats.subtitle')} color={GREEN} deep={GREEN_DEEP} action={lock}>
    <View style={styles.flex}>
      <View style={styles.modes} accessibilityRole="tablist" accessibilityLabel={t('chats.modeLabel')}>
        {MODES.map((value) => {
          const on = mode === value;
          const label = t(value === 'live' ? 'chats.modeLive' : value === 'requests' ? 'chats.modeRequests' : 'chats.modeSim');
          const count = value === 'requests' && newCount ? newCount : 0;
          return <Pressable key={value} accessibilityRole="tab" aria-selected={on} accessibilityState={{ selected: on }}
            accessibilityLabel={count ? t('chats.modeRequestsCount', { label, n: count }) : label}
            onPress={() => setMode(value)} style={[styles.mode, on && styles.modeOn]}>
            <Txt weight={700} numberOfLines={1} style={{ fontSize: 13, color: on ? '#fff' : colors.ink, flexShrink: 1 }}>{label}</Txt>
            {count ? <View style={styles.count}><Txt weight={700} style={styles.countText}>{count > 99 ? '99+' : count}</Txt></View> : null}
          </Pressable>;
        })}
      </View>
      {content}
    </View>
  </SideScreen>;
}

// Same unlock as the WhatsApp screen; the key is held only in memory (lib/owner-key).
function KeyPrompt({ onUnlock }: { onUnlock: (value: string) => void }) {
  const { t, i18n } = useTranslation();
  const [draft, setDraft] = useState('');
  return <View style={styles.card} accessibilityRole="alert">
    <Txt weight={700}>{t('chats.keyRequired')}</Txt>
    <Txt style={styles.muted}>{t('chats.keyHint')}</Txt>
    <TextInput value={draft} onChangeText={setDraft} secureTextEntry autoComplete="off" autoCapitalize="none" autoCorrect={false}
      accessibilityLabel={t('whatsapp.ownerKey')} placeholder={t('whatsapp.ownerKey')} placeholderTextColor={colors.muted}
      onSubmitEditing={() => { if (draft.trim()) { onUnlock(draft); setDraft(''); } }}
      style={[styles.input, { fontFamily: fontFamily(i18n.language, 400) }]} />
    <Pressable accessibilityRole="button" accessibilityState={{ disabled: !draft.trim() }} disabled={!draft.trim()}
      onPress={() => { onUnlock(draft); setDraft(''); }} style={[styles.action, !draft.trim() && { opacity: 0.5 }]}>
      <Txt weight={700} style={{ color: '#fff', fontSize: 15 }}>{t('chats.unlock')}</Txt>
    </Pressable>
  </View>;
}

const styles = StyleSheet.create({
  flex: { flex: 1, minWidth: 0 },
  centered: { width: '100%', maxWidth: 760, alignSelf: 'center' },
  modes: { flexDirection: 'row', margin: 16, marginBottom: 8, padding: 4, borderRadius: 14, backgroundColor: colors.chip, alignSelf: 'stretch', maxWidth: 480 },
  mode: { flex: 1, minHeight: 44, borderRadius: 10, flexDirection: 'row', gap: 5, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 6 },
  count: { minWidth: 20, height: 20, borderRadius: 10, paddingHorizontal: 5, backgroundColor: colors.lime, alignItems: 'center', justifyContent: 'center' },
  countText: { fontSize: 11, lineHeight: 16, color: colors.onLime },
  modeOn: { backgroundColor: GREEN },
  split: { flex: 1, flexDirection: 'row', borderTopWidth: 1, borderTopColor: colors.line },
  left: { width: 340, borderRightWidth: 1, borderRightColor: colors.line },
  listBody: { padding: 16, gap: 16, paddingBottom: 40, width: '100%', maxWidth: 560, alignSelf: 'center' },
  placeholder: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24 },
  muted: { fontSize: 14, lineHeight: 22, color: colors.muted },
  card: { backgroundColor: '#fff', borderRadius: 18, borderWidth: 1, borderColor: colors.line, padding: 18, gap: 12 },
  input: { minHeight: 50, paddingHorizontal: 14, borderWidth: 1, borderColor: colors.border, borderRadius: 12, fontSize: 16, color: colors.ink },
  action: { minHeight: 50, backgroundColor: GREEN, borderRadius: 12, padding: 14, alignItems: 'center', justifyContent: 'center' },
  lock: { minHeight: 40, paddingHorizontal: 12, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(255,255,255,0.7)', justifyContent: 'center' },
});
