import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { ApiError } from '@/lib/api';
import type { ChatMessage, ChatState, SimCatalogue, SimMessage, SimulateOut } from '@/lib/whatsapp-chats';
import { errorKind, simulate } from '@/lib/whatsapp-chats';
import { colors, fontFamily } from '@/theme';

import { Txt } from '../txt';
import { GREEN } from './chat-bubble';
import { MessageList, Notice } from './chat-thread';

type Debug = Pick<SimulateOut, 'action' | 'resolved_by' | 'provider_error' | 'shown_product_ids' | 'handover'>;

// Offline simulator: a fake customer talks to the conversation engine through the stateless
// simulate endpoint. Its state lives only in this component and Reset clears only that.
// It never touches a live chat, the bridge or WhatsApp.
export function Simulator({ ownerKey, onNeedKey }: { ownerKey: string; onNeedKey: () => void }) {
  const { t, i18n } = useTranslation();
  const [messages, setMessages] = useState<SimMessage[]>([]);
  const [stage, setStage] = useState<ChatState>('idle');
  const [state, setState] = useState<Record<string, unknown>>({});
  const [catalogue, setCatalogue] = useState<SimCatalogue>('synthetic');
  const [text, setText] = useState('');
  const [forwarded, setForwarded] = useState(false);
  const [replyTo, setReplyTo] = useState<SimMessage | null>(null);
  const [pending, setPending] = useState<SimMessage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [debug, setDebug] = useState<Debug | null>(null);
  const controller = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  useEffect(() => () => controller.current?.abort(), []);

  const send = async () => {
    const value = text.trim();
    if (!value || pending) return;
    const version = ++generation.current;
    const input: SimMessage = { id: `local-${version}`, direction: 'in', text: value, created_at: new Date().toISOString(), reply_to_id: replyTo?.id ?? null };
    setPending(input); setError(null);
    const abort = new AbortController();
    controller.current = abort;
    try {
      const out = await simulate({
        text: value, reply_to_id: replyTo?.id ?? null, is_forwarded: forwarded,
        stage, state, messages: messages.slice(-10), catalogue,
      }, ownerKey, abort.signal);
      if (version !== generation.current) return;
      setMessages(out.messages.slice(-10));
      setStage(out.stage);
      setState(out.state ?? {});
      setDebug({ action: out.action, resolved_by: out.resolved_by, provider_error: out.provider_error, shown_product_ids: out.shown_product_ids ?? [], handover: out.handover });
      setText(''); setReplyTo(null); setForwarded(false);
    } catch (e) {
      if (version !== generation.current) return;
      const kind = errorKind(e);
      if (kind === 'key') { onNeedKey(); setError(t('chats.keyRequired')); }
      else if (e instanceof ApiError && e.message === 'synthetic_catalogue_unavailable') setError(t('chats.simCatalogueMissing'));
      else setError(t(kind === 'unavailable' ? 'chats.simUnavailable' : kind === 'denied' ? 'chats.accessDenied' : 'chats.simError'));
    } finally {
      if (version === generation.current) setPending(null);
    }
  };
  const reset = () => {
    generation.current++;
    controller.current?.abort();
    setMessages([]); setStage('idle'); setState({}); setText(''); setForwarded(false);
    setReplyTo(null); setPending(null); setError(null); setDebug(null);
  };

  const shown: ChatMessage[] = [...messages, ...(pending ? [pending] : [])].map((m) => ({ ...m, text: m.text ?? '' }));
  const filters = describeFilters(state.filters);
  const language = typeof state.language === 'string' ? t(`chats.lang_${state.language}`, { defaultValue: state.language }) : t('chats.none');
  const results = debug?.shown_product_ids.length ? debug.shown_product_ids.join(', ') : Array.isArray(state.last_results) && state.last_results.length ? state.last_results.join(', ') : t('chats.none');

  return <View style={styles.pane}>
    <View style={styles.label} accessibilityRole="summary">
      <Txt weight={700} style={{ color: '#fff', fontSize: 15 }}>{t('chats.simLabel')}</Txt>
      <Txt style={{ color: '#fff', fontSize: 13, lineHeight: 20, opacity: 0.95 }}>{t('chats.simHint')}</Txt>
    </View>
    <View style={styles.controls}>
      <View style={styles.segment} accessibilityRole="radiogroup" accessibilityLabel={t('chats.catalogue')}>
        {(['synthetic', 'shop'] as const).map((value) => <Pressable key={value} accessibilityRole="radio" aria-checked={catalogue === value} accessibilityState={{ checked: catalogue === value }}
          onPress={() => setCatalogue(value)} style={[styles.segmentItem, catalogue === value && styles.segmentOn]}>
          <Txt weight={600} style={{ fontSize: 13, color: catalogue === value ? '#fff' : colors.ink }}>{t(`chats.cat_${value}`)}</Txt>
        </Pressable>)}
      </View>
      <Pressable accessibilityRole="button" onPress={reset} style={styles.outline}>
        <Txt weight={700} style={{ color: GREEN, fontSize: 13 }}>{t('chats.reset')}</Txt>
      </Pressable>
    </View>
    <View style={styles.debug} accessibilityLabel={t('chats.debugTitle')}>
      <Txt style={styles.debugText}>{t('chats.debugStage', { value: t(`chats.state_${stage}`) })} · {t('chats.debugLanguage', { value: language })}</Txt>
      <Txt style={styles.debugText}>{t('chats.debugFilters', { value: filters || t('chats.none') })} · {t('chats.debugResults', { value: results })}</Txt>
      {debug ? <Txt style={styles.debugText}>{t('chats.debugAction', { value: debug.action, by: debug.resolved_by })}{debug.handover ? ` · ${t('chats.handover')}` : ''}</Txt> : null}
      {debug?.provider_error ? <Txt style={[styles.debugText, { color: colors.danger }]}>{t('chats.providerError', { code: debug.provider_error })}</Txt> : null}
    </View>
    <ScrollView ref={scroll} style={{ flex: 1 }} contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled" onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}>
      {!shown.length ? <Txt style={[styles.muted, { textAlign: 'center', marginVertical: 16 }]}>{t('chats.simEmpty')}</Txt> : null}
      <MessageList messages={shown} simulated selectedId={replyTo?.id}
        onSelect={(m) => setReplyTo((current) => current?.id === m.id ? null : messages.find((x) => x.id === m.id) ?? null)} />
      {pending ? <View style={styles.thinking}><ActivityIndicator size="small" color={GREEN} /><Txt style={styles.muted}>{t('chats.sending')}</Txt></View> : null}
      {error ? <Notice alert text={error} /> : null}
    </ScrollView>
    <View style={styles.composer}>
      {replyTo ? <View style={styles.replying}>
        <Txt numberOfLines={2} style={[styles.muted, { flex: 1 }]}>{t('chats.replyingTo', { text: replyTo.text })}</Txt>
        <Pressable accessibilityRole="button" onPress={() => setReplyTo(null)} style={styles.small}><Txt weight={700} style={{ color: GREEN, fontSize: 13 }}>{t('chats.cancelReply')}</Txt></Pressable>
      </View> : messages.some((m) => m.direction === 'out') ? <Txt style={styles.muted}>{t('chats.replyHint')}</Txt> : null}
      <Pressable accessibilityRole="switch" aria-checked={forwarded} accessibilityState={{ checked: forwarded }} onPress={() => setForwarded((v) => !v)} style={styles.toggle}>
        <View style={[styles.box, forwarded && { backgroundColor: GREEN, borderColor: GREEN }]}>{forwarded ? <Txt weight={700} style={{ color: '#fff', fontSize: 12 }}>✓</Txt> : null}</View>
        <Txt style={{ fontSize: 14 }}>{t('chats.forwardedToggle')}</Txt>
      </Pressable>
      <View style={styles.inputRow}>
        <TextInput value={text} onChangeText={setText} multiline maxLength={1000} placeholder={t('chats.composer')} accessibilityLabel={t('chats.composer')}
          // Web keyboards: Enter sends, Shift+Enter adds a line (phones use the Send button).
          onKeyPress={(e) => {
            const ev = e.nativeEvent as unknown as { key: string; shiftKey?: boolean };
            if (Platform.OS === 'web' && ev.key === 'Enter' && !ev.shiftKey) {
              (e as unknown as { preventDefault: () => void }).preventDefault();
              if (text.trim() && !pending) void send();
            }
          }}
          placeholderTextColor={colors.muted} style={[styles.input, { fontFamily: fontFamily(i18n.language, 400) }]} />
        <Pressable accessibilityRole="button" accessibilityState={{ disabled: !text.trim() || !!pending }} disabled={!text.trim() || !!pending} onPress={() => void send()}
          style={[styles.send, (!text.trim() || !!pending) && { opacity: 0.5 }]}>
          <Txt weight={700} style={{ color: '#fff', fontSize: 14 }}>{t('chats.send')}</Txt>
        </Pressable>
      </View>
    </View>
  </View>;
}

function describeFilters(raw: unknown): string {
  if (!raw || typeof raw !== 'object') return '';
  return Object.entries(raw as Record<string, unknown>)
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => `${key}=${String(value)}`)
    .join(', ');
}

const styles = StyleSheet.create({
  pane: { flex: 1, minWidth: 0 },
  label: { backgroundColor: '#8A4B00', paddingHorizontal: 16, paddingVertical: 10, gap: 2 },
  controls: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8, paddingHorizontal: 16, paddingTop: 10 },
  segment: { flexDirection: 'row', borderRadius: 10, borderWidth: 1, borderColor: colors.border, overflow: 'hidden', backgroundColor: '#fff' },
  segmentItem: { minHeight: 40, paddingHorizontal: 12, justifyContent: 'center' },
  segmentOn: { backgroundColor: GREEN },
  outline: { minHeight: 40, borderWidth: 1, borderColor: GREEN, borderRadius: 10, paddingHorizontal: 12, justifyContent: 'center', backgroundColor: '#fff' },
  debug: { marginHorizontal: 16, marginTop: 8, padding: 8, borderRadius: 8, backgroundColor: colors.chip, gap: 2 },
  debugText: { fontSize: 11, lineHeight: 17, color: colors.ink },
  body: { padding: 16, gap: 10, paddingBottom: 24 },
  muted: { fontSize: 13, lineHeight: 20, color: colors.muted },
  thinking: { flexDirection: 'row', alignItems: 'center', gap: 8, alignSelf: 'flex-end' },
  composer: { borderTopWidth: 1, borderTopColor: colors.line, backgroundColor: '#fff', padding: 12, gap: 8 },
  replying: { flexDirection: 'row', alignItems: 'center', gap: 8, borderLeftWidth: 3, borderLeftColor: GREEN, paddingLeft: 8 },
  small: { minHeight: 36, paddingHorizontal: 8, justifyContent: 'center' },
  toggle: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 36, alignSelf: 'flex-start' },
  box: { width: 22, height: 22, borderRadius: 6, borderWidth: 1.5, borderColor: colors.border, alignItems: 'center', justifyContent: 'center' },
  inputRow: { flexDirection: 'row', gap: 8, alignItems: 'flex-end' },
  input: { flex: 1, minHeight: 46, maxHeight: 120, paddingHorizontal: 12, paddingVertical: 10, borderWidth: 1, borderColor: colors.border, borderRadius: 12, fontSize: 15, color: colors.ink },
  send: { minHeight: 46, backgroundColor: GREEN, borderRadius: 12, paddingHorizontal: 14, alignItems: 'center', justifyContent: 'center' },
});
