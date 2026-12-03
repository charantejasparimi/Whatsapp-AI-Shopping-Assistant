import { Image } from 'expo-image';
import { router, useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState, type ComponentRef } from 'react';
import { ActivityIndicator, AppState, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { WhatsAppContacts } from '@/components/whatsapp-contacts';
import { WhatsAppAgent } from '@/components/whatsapp-agent';
import { setOwnerKey, useOwnerKey } from '@/lib/owner-key';
import { useWhatsAppPairing } from '@/lib/whatsapp';
import { colors, fontFamily } from '@/theme';

const GREEN = '#117C60';
export default function WhatsApp() {
  const { t, i18n } = useTranslation();
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const contactsY = useRef(0);
  const [focused, setFocused] = useState(false);
  const [foreground, setForeground] = useState(AppState.currentState !== 'background');
  // Shared in-memory unlock with the Chats screen; never persisted.
  const accessKey = useOwnerKey();
  const [draftKey, setDraftKey] = useState('');
  const [now, setNow] = useState(() => Date.now());
  useFocusEffect(useCallback(() => { setFocused(true); return () => setFocused(false); }, []));
  useEffect(() => {
    const listener = AppState.addEventListener('change', (state) => setForeground(state === 'active'));
    return () => listener.remove();
  }, []);
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  const pairing = useWhatsAppPairing(focused && foreground, accessKey);
  const data = pairing.data;
  const expiry = data?.qr_expires_at ? new Date(data.qr_expires_at).getTime() : 0;
  const expired = data?.status === 'qr' && (!Number.isFinite(expiry) || expiry <= now);
  const status = expired ? 'disconnected' : data?.status;
  const errorCode = expired ? 'qr_expired' : data?.last_error;
  const showQR = data?.status === 'qr' && !expired && !!data.qr_data_url && focused && foreground;
  const waiting = pairing.connecting || status === 'connecting' || status === 'reconnecting';
  const needsKey = pairing.error?.status === 401;
  const canConnect = !!status && !['connected', 'connecting', 'reconnecting', 'unavailable'].includes(status) && !pairing.connecting && !showQR;
  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView ref={scroll} contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
        <TopBar backLabel={t('common.home')} backTo="/" color={GREEN} />
        <View style={{ gap: 6 }}>
          <Txt weight={700} style={{ fontSize: 28 }} accessibilityRole="header">{t('whatsapp.title')}</Txt>
          <Txt style={styles.muted}>{t('whatsapp.subtitle')}</Txt>
        </View>
        <View style={styles.notice}><Txt weight={600} style={{ color: GREEN, fontSize: 14 }}>{t('whatsappAgent.connectionNotice')}</Txt></View>
        <Action label={t('chats.openChats')} onPress={() => router.push('/chats')} />
        {pairing.loading && !data && !pairing.error ? <ActivityIndicator color={GREEN} /> : null}
        {pairing.error ? <View style={styles.card} accessibilityRole="alert">
          <Txt weight={700}>{t(needsKey ? 'whatsapp.keyRequired' : pairing.error.status === 403 ? 'whatsapp.accessDenied' : 'common.networkError')}</Txt>
          {needsKey ? <>
            <Txt style={styles.muted}>{t('whatsapp.keyHint')}</Txt>
            <TextInput value={draftKey} onChangeText={setDraftKey} secureTextEntry autoComplete="off" autoCapitalize="none" autoCorrect={false}
              accessibilityLabel={t('whatsapp.ownerKey')} placeholder={t('whatsapp.ownerKey')}
              style={[styles.input, { fontFamily: fontFamily(i18n.language, 400) }]} />
            <Action label={t('whatsapp.unlock')} disabled={!draftKey.trim()} onPress={() => { setOwnerKey(draftKey); setDraftKey(''); }} />
          </> : <Action label={t('common.tryAgain')} onPress={pairing.retry} />}
        </View> : null}
        {data ? <View style={styles.card}>
          <View style={styles.row}>
            <View style={[styles.dot, { backgroundColor: status === 'connected' ? GREEN : waiting ? '#C88811' : colors.muted }]} />
            <Txt weight={700} style={{ fontSize: 18 }} accessibilityLiveRegion="polite">{t(`whatsapp.status_${status}`)}</Txt>
            {waiting ? <ActivityIndicator size="small" color={GREEN} /> : null}
          </View>
          {status === 'connected' ? <>
            {data.phone ? <Txt weight={700} style={{ fontSize: 22, color: GREEN }}>{data.phone}</Txt> : null}
            <Txt style={styles.muted}>{t('whatsappAgent.linkedHint')}</Txt>
          </> : null}
          {showQR ? <>
            <View style={styles.qrBox}>
              <Image source={{ uri: data.qr_data_url! }} cachePolicy="none" style={styles.qr} contentFit="contain" accessibilityLabel={t('whatsapp.qrLabel')} />
            </View>
            <Txt weight={600} style={{ textAlign: 'center', color: GREEN }} accessibilityLiveRegion="none">{t('whatsapp.expires', { count: Math.max(0, Math.ceil((expiry - now) / 1000)) })}</Txt>
          </> : null}
          {status === 'reconnecting' ? <Txt style={styles.muted}>{t('whatsapp.reconnectingHint')}</Txt> : null}
          {errorCode ? <Txt style={{ fontSize: 14, color: colors.danger }} accessibilityLiveRegion="polite">{t(`whatsapp.error_${errorCode}`, { defaultValue: t('whatsapp.error_connection_failed') })}</Txt> : null}
          {status === 'disconnected' && !expired && !errorCode ? <Txt style={styles.muted}>{t('whatsapp.disconnectedHint')}</Txt> : null}
          {canConnect ? <Action label={t(errorCode === 'qr_expired' ? 'whatsapp.refreshQR' : 'whatsapp.connect')} onPress={() => void pairing.connect()} /> : null}
          {status === 'unavailable' ? <Action label={t('common.tryAgain')} onPress={pairing.retry} /> : null}
        </View> : null}
        {focused && foreground && !needsKey && pairing.error?.status !== 403 ? <View onLayout={(e) => { contactsY.current = e.nativeEvent.layout.y; }}><WhatsAppContacts accessKey={accessKey} onEdit={() => scroll.current?.scrollTo({ y: contactsY.current, animated: true })} /></View> : null}
        {focused && foreground && !needsKey && pairing.error?.status !== 403 ? <WhatsAppAgent key={accessKey} accessKey={accessKey} /> : null}
        <View style={styles.card}>
          <Txt weight={700} style={{ fontSize: 17 }}>{t('whatsapp.scanTitle')}</Txt>
          <Txt style={styles.step}>{t('whatsapp.step1')}</Txt>
          <Txt style={styles.step}>{t('whatsapp.step2')}</Txt>
          <Txt style={styles.step}>{t('whatsapp.step3')}</Txt>
          <Txt style={styles.muted}>{t('whatsapp.scanHint')}</Txt>
        </View>
        {accessKey ? <Action label={t('whatsapp.lock')} onPress={() => { setOwnerKey(''); setDraftKey(''); }} /> : null}
      </ScrollView>
    </SafeAreaView>
  );
}
function Action({ label, onPress, disabled = false }: { label: string; onPress: () => void; disabled?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress} style={[styles.action, disabled && { opacity: 0.5 }]}>
    <Txt weight={700} style={{ color: '#fff', fontSize: 15 }}>{label}</Txt>
  </Pressable>;
}
const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 40, gap: 16, maxWidth: 560, width: '100%', alignSelf: 'center' },
  card: { backgroundColor: '#fff', borderRadius: 18, borderWidth: 1, borderColor: colors.line, padding: 18, gap: 14 },
  notice: { padding: 14, borderRadius: 14, backgroundColor: '#E3F2E9', borderWidth: 1, borderColor: '#B7DACC' },
  muted: { fontSize: 14, lineHeight: 22, color: colors.muted },
  step: { fontSize: 15, lineHeight: 24 },
  row: { flexDirection: 'row', gap: 10, alignItems: 'center', flexWrap: 'wrap' },
  dot: { width: 10, height: 10, borderRadius: 99 },
  qrBox: { width: '100%', maxWidth: 320, alignSelf: 'center', backgroundColor: '#fff', borderRadius: 12, overflow: 'hidden' },
  qr: { width: '100%', aspectRatio: 1 },
  action: { minHeight: 50, backgroundColor: GREEN, borderRadius: 12, padding: 14, alignItems: 'center', justifyContent: 'center' },
  input: { minHeight: 50, paddingHorizontal: 14, borderWidth: 1, borderColor: colors.border, borderRadius: 12, fontSize: 16, color: colors.ink },
});
