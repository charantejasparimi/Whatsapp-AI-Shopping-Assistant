import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { ApiError, request } from '@/lib/api';
import { colors } from '@/theme';

import { Txt } from './txt';

type Settings = { enabled: boolean; self_chat: boolean };
type Contact = { id: number; phone: string; name: string | null; enabled: boolean };
type Message = {
  id: string;
  direction: 'in' | 'out' | 'owner';
  text: string;
  created_at: string;
  source: 'live' | 'history';
  delivery: 'received' | 'pending' | 'sent' | 'failed';
};
type History = {
  messages: Message[];
  state: 'idle' | 'choice' | 'assistant' | 'human';
  history_available: boolean;
};
const GREEN = '#117C60';

// Mounted only while the owner screen is focused and the app is in the foreground.
// Owner keys and conversation content stay in component memory, never a persisted cache.
export function WhatsAppAgent({ accessKey }: { accessKey: string }) {
  const { t, i18n } = useTranslation();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [historyError, setHistoryError] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const pending = useRef(false);
  const revision = useRef(0);
  const live = useRef(true);
  const headers: Record<string, string> = accessKey ? { 'X-WhatsApp-Admin-Key': accessKey } : {};
  useEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const headers: Record<string, string> = accessKey ? { 'X-WhatsApp-Admin-Key': accessKey } : {};
    const load = async () => {
      const version = revision.current;
      try {
        const [next, list] = await Promise.all([
          request<Settings>('/whatsapp/agent', { headers, signal: controller.signal, cache: 'no-store' }),
          request<{ contacts: Contact[] }>('/whatsapp/contacts', { headers, signal: controller.signal, cache: 'no-store' }),
        ]);
        if (!cancelled && !pending.current && revision.current === version) {
          setSettings(next);
          setContacts(list.contacts);
          setSelected((id) => list.contacts.some((c) => c.id === id) ? id : list.contacts[0]?.id ?? null);
          setLoadError(false);
        }
      } catch {
        if (!cancelled) setLoadError(true);
      } finally {
        if (!cancelled) timer = setTimeout(() => { void load(); }, 3000);
      }
    };
    void load();
    return () => { cancelled = true; controller.abort(); clearTimeout(timer); };
  }, [accessKey, refresh]);

  useEffect(() => {
    if (selected === null) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const headers: Record<string, string> = accessKey ? { 'X-WhatsApp-Admin-Key': accessKey } : {};
    const load = async () => {
      const version = revision.current;
      try {
        const next = await request<History>(`/whatsapp/agent/history/${selected}`, { headers, signal: controller.signal, cache: 'no-store' });
        if (!cancelled && !pending.current && revision.current === version) {
          setHistory(next);
          setHistoryError(false);
        }
      } catch {
        if (!cancelled) setHistoryError(true);
      } finally {
        if (!cancelled) timer = setTimeout(() => { void load(); }, 3000);
      }
    };
    queueMicrotask(() => { if (!cancelled) { setHistory(null); setHistoryError(false); } });
    void load();
    return () => { cancelled = true; controller.abort(); clearTimeout(timer); };
  }, [accessKey, selected, refresh]);

  const mutate = async (operation: () => Promise<void>) => {
    if (pending.current) return;
    pending.current = true;
    revision.current++;
    setBusy(true);
    setActionError(null);
    try { await operation(); }
    catch (error) {
      if (live.current) setActionError(t(error instanceof ApiError && [401, 403].includes(error.status) ? 'whatsappAgent.accessRequired' : 'common.networkError'));
    } finally {
      pending.current = false;
      if (live.current) { setBusy(false); setRefresh((n) => n + 1); }
    }
  };
  const update = (patch: Partial<Settings>) => void mutate(async () => {
    const next = await request<Settings>('/whatsapp/agent', { method: 'PATCH', headers, json: patch });
    if (live.current) setSettings(next);
  });
  const resume = () => {
    if (selected === null) return;
    void mutate(async () => {
      await request(`/whatsapp/agent/resume/${selected}`, { method: 'POST', headers });
    });
  };
  const time = (value: string) => {
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toLocaleString(i18n.language === 'te' ? 'te-IN' : 'en-IN', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';
  };
  return <View style={styles.section}>
    <Txt weight={700} style={{ fontSize: 20 }} accessibilityRole="header">{t('whatsappAgent.title')}</Txt>
    <Txt style={styles.hint}>{t('whatsappAgent.hint')}</Txt>
    {!settings && !loadError ? <ActivityIndicator color={GREEN} /> : null}
    {settings ? <>
      <Toggle label={t('whatsappAgent.enabled')} checked={settings.enabled} disabled={busy} onPress={() => update({ enabled: !settings.enabled })} />
      <Txt weight={600} style={{ fontSize: 14, color: settings.enabled ? GREEN : colors.muted }} accessibilityLiveRegion="polite">{t(settings.enabled ? 'whatsappAgent.on' : 'whatsappAgent.off')}</Txt>
      <Txt style={styles.hint}>{t('whatsappAgent.enableHint')}</Txt>
      <Toggle label={t('whatsappAgent.selfChat')} checked={settings.self_chat} disabled={busy} onPress={() => update({ self_chat: !settings.self_chat })} />
      <Txt style={styles.hint}>{t('whatsappAgent.selfChatHint')}</Txt>
      {busy ? <ActivityIndicator color={GREEN} /> : null}
    </> : null}
    {loadError || actionError ? <View style={{ gap: 8 }} accessibilityRole="alert">
      <Txt style={styles.error}>{actionError ?? t('common.networkError')}</Txt>
      <Button label={t('common.tryAgain')} disabled={busy} onPress={() => { setActionError(null); setRefresh((n) => n + 1); }} />
    </View> : null}
    <View style={styles.divider} />
    <Txt weight={700} style={{ fontSize: 17 }}>{t('whatsappAgent.historyTitle')}</Txt>
    <Txt style={styles.hint}>{t('whatsappAgent.historyHint')}</Txt>
    {!contacts.length ? <Txt style={styles.hint}>{t('whatsappAgent.noContacts')}</Txt> : <>
      <View accessibilityRole="radiogroup" accessibilityLabel={t('whatsappAgent.selectContact')} style={{ gap: 8 }}>
        {contacts.map((contact) => <Pressable key={contact.id} accessibilityRole="radio" aria-checked={selected === contact.id} accessibilityState={{ checked: selected === contact.id }}
          onPress={() => { setSelected(contact.id); setActionError(null); }} style={[styles.contact, selected === contact.id && styles.selected]}>
          <View style={styles.contactHeading}><Txt weight={700} style={{ flex: 1 }}>{contact.name || contact.phone}</Txt><Txt style={{ color: GREEN }}>{selected === contact.id ? '●' : '○'}</Txt></View>
          {contact.name ? <Txt style={styles.hint}>{contact.phone}</Txt> : null}
          {!contact.enabled ? <Txt style={styles.hint}>{t('whatsappAgent.contactDisabled')}</Txt> : null}
        </Pressable>)}
      </View>
      {historyError ? <View accessibilityRole="alert" style={{ gap: 8 }}><Txt style={styles.error}>{t('whatsappAgent.historyError')}</Txt><Button label={t('common.tryAgain')} onPress={() => setRefresh((n) => n + 1)} /></View> : null}
      {!history && !historyError ? <ActivityIndicator color={GREEN} /> : null}
      {history ? <>
        <Txt weight={600} style={{ fontSize: 14, color: GREEN }} accessibilityLiveRegion="polite">{t(`whatsappAgent.state_${history.state}`)}</Txt>
        {history.state === 'human' ? <><Txt style={styles.hint}>{t('whatsappAgent.resumeHint')}</Txt><Button label={t('whatsappAgent.resume')} disabled={busy} onPress={resume} /></> : null}
        {!history.messages.length ? <Txt style={styles.hint}>{t(history.history_available ? 'whatsappAgent.empty' : 'whatsappAgent.unavailable')}</Txt> : null}
        <View style={{ gap: 10 }}>
          {history.messages.slice(-10).map((message) => <View key={message.id} style={[styles.message, message.direction === 'out' ? styles.outgoing : styles.incoming]}>
            <View style={styles.messageMeta}><Txt weight={700} style={styles.meta}>{t(`whatsappAgent.direction_${message.direction}`)}</Txt><Txt style={styles.meta}>{time(message.created_at)}</Txt></View>
            <Txt selectable style={{ fontSize: 14, lineHeight: 22 }}>{message.text}</Txt>
            <View style={styles.messageMeta}>
              {message.source === 'history' ? <Txt style={styles.meta}>{t('whatsappAgent.historical')}</Txt> : null}
              {message.direction === 'out' ? <Txt style={[styles.meta, message.delivery === 'failed' && styles.error]}>{t(`whatsappAgent.delivery_${message.delivery}`)}</Txt> : null}
            </View>
          </View>)}
        </View>
      </> : null}
    </>}
  </View>;
}
function Toggle({ label, checked, disabled, onPress }: { label: string; checked: boolean; disabled: boolean; onPress: () => void }) {
  return <Pressable accessibilityRole="switch" accessibilityLabel={label} aria-checked={checked} accessibilityState={{ checked, disabled }} disabled={disabled} onPress={onPress} style={[styles.toggle, disabled && { opacity: 0.5 }]}>
    <Txt weight={600} style={{ flex: 1, fontSize: 15 }}>{label}</Txt>
    <View style={[styles.track, checked && { backgroundColor: GREEN }]}><View style={[styles.knob, checked && { alignSelf: 'flex-end' }]} /></View>
  </Pressable>;
}
function Button({ label, disabled = false, onPress }: { label: string; disabled?: boolean; onPress: () => void }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress} style={[styles.button, disabled && { opacity: 0.5 }]}><Txt weight={700} style={{ color: GREEN, fontSize: 14 }}>{label}</Txt></Pressable>;
}
const styles = StyleSheet.create({
  section: { gap: 14, backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 18, padding: 18 },
  hint: { fontSize: 13, lineHeight: 21, color: colors.muted },
  error: { fontSize: 13, lineHeight: 21, color: colors.danger },
  toggle: { minHeight: 50, flexDirection: 'row', alignItems: 'center', gap: 12 },
  track: { width: 46, height: 28, borderRadius: 16, padding: 3, backgroundColor: '#A6ABA8', justifyContent: 'center' },
  knob: { width: 22, height: 22, borderRadius: 12, backgroundColor: '#fff', alignSelf: 'flex-start' },
  divider: { height: 1, backgroundColor: colors.line, marginVertical: 2 },
  contact: { padding: 12, borderWidth: 1, borderColor: colors.line, borderRadius: 12, gap: 3, minHeight: 50 },
  selected: { borderColor: GREEN, backgroundColor: '#F0F9F4' },
  contactHeading: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  button: { minHeight: 44, borderWidth: 1, borderColor: GREEN, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, alignItems: 'center', justifyContent: 'center' },
  message: { borderRadius: 12, padding: 12, gap: 6, borderWidth: 1, borderColor: colors.line },
  outgoing: { backgroundColor: '#EAF6EE', marginLeft: 16 },
  incoming: { backgroundColor: '#F7F7F5', marginRight: 16 },
  messageMeta: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, justifyContent: 'space-between' },
  meta: { fontSize: 11, lineHeight: 17, color: colors.muted },
});
