import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, TextInput, View, useWindowDimensions } from 'react-native';
import { useTranslation } from 'react-i18next';

import { CatalogueReadiness } from '@/components/catalogue-readiness';
import { GREEN, GREEN_DEEP } from '@/components/chats/chat-bubble';
import { ChatThread } from '@/components/chats/chat-thread';
import { ContactList } from '@/components/chats/contact-list';
import { Simulator } from '@/components/chats/simulator';
import { SideScreen } from '@/components/side-screen';
import { Txt } from '@/components/txt';
import { setOwnerKey, useOwnerKey } from '@/lib/owner-key';
import { useChatContacts, useScreenActive } from '@/lib/whatsapp-chats';
import { colors, fontFamily } from '@/theme';

type Mode = 'live' | 'sim';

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
  const contacts = useChatContacts(active && mode === 'live', ownerKey);
  const list = contacts.contacts;
  // Wide screens open the first contact; reading sends nothing. Phones start on the list.
  const selectedId = list?.some((c) => c.id === picked) ? picked : wide ? list?.[0]?.id ?? null : null;
  const selected = list?.find((c) => c.id === selectedId) ?? null;
  const needsKey = mode === 'live' ? contacts.error === 'key' : simNeedsKey;

  const unlock = (value: string) => { setOwnerKey(value); setSimNeedsKey(false); contacts.retry(); };
  const lock = ownerKey ? <Pressable accessibilityRole="button" onPress={() => setOwnerKey('')} style={styles.lock}>
    <Txt weight={700} style={{ color: '#fff', fontSize: 13 }}>{t('chats.lock')}</Txt>
  </Pressable> : undefined;

  const side = <ScrollView contentContainerStyle={styles.listBody}>
    <ContactList contacts={list} error={contacts.error} loading={contacts.loading} selected={selectedId} onSelect={setPicked} onRetry={contacts.retry} />
    <CatalogueReadiness active={active && mode === 'live' && !needsKey} ownerKey={ownerKey} />
  </ScrollView>;

  let content;
  if (needsKey) content = <ScrollView contentContainerStyle={styles.listBody}><KeyPrompt onUnlock={unlock} /></ScrollView>;
  else if (mode === 'sim') content = <View style={[styles.flex, wide && styles.centered]}><Simulator ownerKey={ownerKey} onNeedKey={() => setSimNeedsKey(true)} /></View>;
  else if (wide) content = <View style={styles.split}>
    <View style={styles.left}>{side}</View>
    <View style={styles.flex}>
      {selected ? <ChatThread key={selected.id} contact={selected} active={active} ownerKey={ownerKey} />
        : <View style={styles.placeholder}><Txt style={styles.muted}>{t('chats.selectPrompt')}</Txt></View>}
    </View>
  </View>;
  else content = selected ? <ChatThread key={selected.id} contact={selected} active={active} ownerKey={ownerKey} onBack={() => setPicked(null)} /> : side;

  return <SideScreen title={t('chats.title')} subtitle={t('chats.subtitle')} color={GREEN} deep={GREEN_DEEP} action={lock}>
    <View style={styles.flex}>
      <View style={styles.modes} accessibilityRole="tablist" accessibilityLabel={t('chats.modeLabel')}>
        {(['live', 'sim'] as const).map((value) => <Pressable key={value} accessibilityRole="tab" aria-selected={mode === value} accessibilityState={{ selected: mode === value }}
          onPress={() => setMode(value)} style={[styles.mode, mode === value && styles.modeOn]}>
          <Txt weight={700} style={{ fontSize: 14, color: mode === value ? '#fff' : colors.ink }}>{t(value === 'live' ? 'chats.modeLive' : 'chats.modeSim')}</Txt>
        </Pressable>)}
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
  mode: { flex: 1, minHeight: 44, borderRadius: 10, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 8 },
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
