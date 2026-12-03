import { router } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { ApiError, request } from '@/lib/api';
import { colors } from '@/theme';

import { Txt } from './txt';

type Settings = { enabled: boolean; self_chat: boolean };
const GREEN = '#117C60';

// Mounted only while the owner screen is focused and the app is in the foreground.
// Owner keys stay in memory, never a persisted cache. Conversations are read on the Chats screen.
export function WhatsAppAgent({ accessKey }: { accessKey: string }) {
  const { t } = useTranslation();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [loadError, setLoadError] = useState(false);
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
        const next = await request<Settings>('/whatsapp/agent', { headers, signal: controller.signal, cache: 'no-store' });
        if (!cancelled && !pending.current && revision.current === version) {
          setSettings(next);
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
    <Txt weight={700} style={{ fontSize: 17 }}>{t('whatsappAgent.chatsTitle')}</Txt>
    <Txt style={styles.hint}>{t('whatsappAgent.chatsHint')}</Txt>
    <Button label={t('chats.openChats')} onPress={() => router.push('/chats')} />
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
  button: { minHeight: 44, borderWidth: 1, borderColor: GREEN, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, alignItems: 'center', justifyContent: 'center' },
});
