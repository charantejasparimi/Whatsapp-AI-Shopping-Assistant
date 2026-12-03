import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import type { ChatContact, LoadError } from '@/lib/whatsapp-chats';
import { colors } from '@/theme';

import { ChevronRight } from '../icons';
import { Txt } from '../txt';
import { GREEN } from './chat-bubble';
import { Notice } from './chat-thread';

// Approved test contacts only. Choosing one opens its thread; nothing is sent.
export function ContactList({ contacts, error, loading, selected, onSelect, onRetry }: {
  contacts: ChatContact[] | null;
  error: LoadError | null;
  loading: boolean;
  selected: number | null;
  onSelect: (id: number) => void;
  onRetry: () => void;
}) {
  const { t } = useTranslation();
  return <View style={{ gap: 8 }}>
    <Txt weight={700} style={{ fontSize: 15 }} accessibilityRole="header">{t('chats.contactsTitle')}</Txt>
    {loading && !contacts && !error ? <ActivityIndicator color={GREEN} /> : null}
    {error && error !== 'key' ? <Notice alert text={t(error === 'denied' ? 'chats.accessDenied' : error === 'unavailable' ? 'chats.unavailable' : 'chats.contactsError')} action={t('common.tryAgain')} onPress={onRetry} /> : null}
    {contacts && !contacts.length ? <Notice text={t('chats.noContacts')} /> : null}
    {contacts?.length ? <View accessibilityRole="radiogroup" accessibilityLabel={t('chats.contactsTitle')} style={{ gap: 8 }}>
      {contacts.map((contact) => {
        const on = selected === contact.id;
        return <Pressable key={contact.id} accessibilityRole="radio" aria-checked={on} accessibilityState={{ checked: on }}
          onPress={() => onSelect(contact.id)} style={({ pressed }) => [styles.row, on && styles.selected, pressed && { opacity: 0.85 }]}>
          <View style={styles.avatar}><Txt weight={700} style={{ color: GREEN }}>{initial(contact)}</Txt></View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Txt weight={700} numberOfLines={1}>{contact.name || contact.phone}</Txt>
            {contact.name ? <Txt style={styles.muted} numberOfLines={1}>{contact.phone}</Txt> : null}
            {!contact.enabled ? <Txt style={[styles.muted, { color: '#8A5A00' }]}>{t('chats.contactDisabled')}</Txt> : null}
          </View>
          <ChevronRight size={20} color={colors.muted} />
        </Pressable>;
      })}
    </View> : null}
  </View>;
}

function initial(contact: ChatContact) {
  const source = (contact.name || '').trim();
  return source ? Array.from(source)[0].toUpperCase() : '#';
}

const styles = StyleSheet.create({
  row: { minHeight: 60, flexDirection: 'row', alignItems: 'center', gap: 12, padding: 12, borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: '#fff' },
  selected: { borderColor: GREEN, backgroundColor: '#F0F9F4' },
  avatar: { width: 40, height: 40, borderRadius: 20, backgroundColor: '#E3F2E9', alignItems: 'center', justifyContent: 'center' },
  muted: { fontSize: 13, lineHeight: 20, color: colors.muted },
});
