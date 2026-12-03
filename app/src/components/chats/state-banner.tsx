import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import type { ChatHistory } from '@/lib/whatsapp-chats';
import { colors } from '@/theme';

import { Txt } from '../txt';
import { GREEN } from './chat-bubble';

// Stage, language and anything that stops automatic replies. Resume only where it applies
// (owner handling); it changes the stored stage and sends nothing.
export function StateBanner({ history, busy, error, onResume }: { history: ChatHistory; busy: boolean; error: boolean; onResume: () => void }) {
  const { t } = useTranslation();
  const agentOff = history.agent_enabled === false;
  const contactOff = history.contact_enabled === false;
  const warn = agentOff || contactOff || history.state === 'human';
  return <View style={[styles.banner, warn && styles.warn]} accessibilityLiveRegion="polite">
    <Txt weight={700} style={{ fontSize: 14, color: warn ? '#7A4B00' : GREEN }}>
      {history.expired ? t('chats.expired') : t(`chats.state_${history.state}`)}
    </Txt>
    {history.language ? <Txt style={styles.line}>{t('chats.language', { name: t(`chats.lang_${history.language}`) })}</Txt> : null}
    {agentOff ? <Txt weight={600} style={styles.line}>{t('chats.agentOff')}</Txt> : null}
    {contactOff ? <Txt weight={600} style={styles.line}>{t('chats.contactOff')}</Txt> : null}
    {history.state === 'human' ? <>
      <Txt style={styles.line}>{t('chats.resumeHint')}</Txt>
      <Pressable accessibilityRole="button" accessibilityState={{ disabled: busy }} disabled={busy} onPress={onResume} style={[styles.button, busy && { opacity: 0.5 }]}>
        {busy ? <ActivityIndicator size="small" color={GREEN} /> : null}
        <Txt weight={700} style={{ color: GREEN, fontSize: 14 }}>{t('chats.resume')}</Txt>
      </Pressable>
      {error ? <Txt style={[styles.line, { color: colors.danger }]} accessibilityRole="alert">{t('chats.resumeError')}</Txt> : null}
    </> : null}
  </View>;
}

const styles = StyleSheet.create({
  banner: { borderRadius: 12, borderWidth: 1, borderColor: '#B7DACC', backgroundColor: '#E3F2E9', padding: 12, gap: 4 },
  warn: { borderColor: '#E8C77A', backgroundColor: '#FFF6E0' },
  line: { fontSize: 13, lineHeight: 20, color: colors.ink },
  button: { marginTop: 6, minHeight: 44, flexDirection: 'row', gap: 8, alignSelf: 'flex-start', borderWidth: 1, borderColor: GREEN, borderRadius: 10, paddingHorizontal: 14, alignItems: 'center', justifyContent: 'center', backgroundColor: '#fff' },
});
