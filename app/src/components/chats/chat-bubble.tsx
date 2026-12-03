import { Image } from 'expo-image';
import { Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import type { ChatImage, ChatMessage, ChatProduct } from '@/lib/whatsapp-chats';
import { messageTime } from '@/lib/whatsapp-chats';
import { colors } from '@/theme';

import { Txt } from '../txt';

export const GREEN = '#117C60';
export const GREEN_DEEP = '#0B5A45';

type Role = 'customer' | 'test' | 'bot' | 'owner';

export function roleOf(message: Pick<ChatMessage, 'direction' | 'self_chat'>): Role {
  if (message.direction === 'out') return 'bot';
  if (message.direction === 'owner') return 'owner';
  return message.self_chat ? 'test' : 'customer';
}

// One message. Delivery is plain text from recorded evidence only; there are no read ticks.
export function ChatBubble({
  message,
  products,
  quote,
  simulated = false,
  selected = false,
  onPress,
}: {
  message: ChatMessage;
  products?: Record<string, ChatProduct>;
  // Quoted text, when the message replies to another one.
  quote?: string | null;
  simulated?: boolean;
  selected?: boolean;
  // Simulator only: tap a bot bubble to reply to it.
  onPress?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const role = roleOf(message);
  const right = role === 'bot' || role === 'owner';
  const thumbs = thumbnails(message.image, message.product_ids, products);
  const delivery = simulated
    ? role === 'bot' ? t('chats.delivery_simulated') : null
    : right && message.delivery ? t(`chats.delivery_${message.delivery}`) : null;
  const body = <>
    <View style={styles.metaRow}>
      <Txt weight={700} style={[styles.role, { color: roleColor[role] }]}>{t(`chats.role_${role === 'test' ? 'customer' : role}`)}</Txt>
      {role === 'test' ? <View style={styles.tag}><Txt weight={600} style={styles.tagText}>{t('chats.role_test')}</Txt></View> : null}
    </View>
    {message.is_forwarded ? <Txt style={styles.forwarded}>↪ {t('chats.forwarded')}</Txt> : null}
    {quote ? <View style={styles.quote} accessibilityLabel={`${t('chats.quoted')}: ${quote}`}>
      <Txt numberOfLines={3} style={styles.quoteText}>{quote}</Txt>
    </View> : null}
    {thumbs.map((thumb) => <View key={thumb.key} style={{ gap: 4 }}>
      <Image source={{ uri: thumb.url }} style={styles.photo} contentFit="cover" cachePolicy="none" accessibilityLabel={thumb.label ?? t('chats.photo')} />
      {thumb.label ? <Txt style={styles.caption}>{thumb.label}</Txt> : null}
    </View>)}
    {message.text ? <Txt selectable style={styles.text}>{message.text}</Txt> : null}
    <View style={styles.footer}>
      {message.source === 'history' ? <Txt style={styles.meta}>{t('chats.historical')}</Txt> : null}
      {delivery ? <Txt style={[styles.meta, message.delivery === 'failed' && !simulated && { color: colors.danger }]}>{delivery}</Txt> : null}
      <Txt style={styles.meta}>{messageTime(message.created_at, i18n.language)}</Txt>
    </View>
  </>;
  const style = [styles.bubble, bubbleStyle[role], right ? styles.right : styles.left, selected && styles.selected];
  if (onPress) {
    return <Pressable accessibilityRole="button" accessibilityHint={t('chats.replyTo')} accessibilityState={{ selected }} onPress={onPress} style={style}>{body}</Pressable>;
  }
  return <View style={style}>{body}</View>;
}

function thumbnails(image: ChatImage | null | undefined, ids: number[] | undefined, products: Record<string, ChatProduct> | undefined) {
  if (image?.url) return [{ key: image.url, url: image.url, label: image.caption ?? null }];
  if (!products || !ids?.length) return [];
  return ids.flatMap((id) => {
    const product = products[String(id)];
    return product?.thumb_url ? [{ key: `p${id}`, url: product.thumb_url, label: product.title }] : [];
  });
}

const roleColor: Record<Role, string> = { customer: colors.muted, test: '#8A5A00', bot: GREEN_DEEP, owner: colors.ordersDeep };
const bubbleStyle = StyleSheet.create({
  customer: { backgroundColor: '#fff', borderColor: colors.line },
  test: { backgroundColor: '#fff', borderColor: '#E8C77A', borderStyle: 'dashed' },
  bot: { backgroundColor: '#DCF3E5', borderColor: '#B7DACC' },
  owner: { backgroundColor: '#E3ECF8', borderColor: '#BFD1EA' },
});
const styles = StyleSheet.create({
  bubble: { maxWidth: '86%', borderRadius: 14, borderWidth: 1, paddingHorizontal: 12, paddingVertical: 9, gap: 5 },
  left: { alignSelf: 'flex-start', borderTopLeftRadius: 4 },
  right: { alignSelf: 'flex-end', borderTopRightRadius: 4 },
  selected: { borderColor: GREEN, borderWidth: 2 },
  metaRow: { flexDirection: 'row', alignItems: 'center', gap: 6, flexWrap: 'wrap' },
  role: { fontSize: 12, lineHeight: 18 },
  tag: { backgroundColor: '#FFF1CC', borderRadius: 999, paddingHorizontal: 8, paddingVertical: 1 },
  tagText: { fontSize: 11, lineHeight: 17, color: '#8A5A00' },
  forwarded: { fontSize: 12, lineHeight: 18, color: colors.muted, fontStyle: 'italic' },
  quote: { borderLeftWidth: 3, borderLeftColor: GREEN, backgroundColor: 'rgba(0,0,0,0.04)', borderRadius: 6, paddingHorizontal: 8, paddingVertical: 5 },
  quoteText: { fontSize: 13, lineHeight: 20, color: colors.muted },
  photo: { width: 200, maxWidth: '100%', aspectRatio: 1, borderRadius: 10, backgroundColor: colors.chip },
  caption: { fontSize: 12, lineHeight: 18, color: colors.muted },
  text: { fontSize: 15, lineHeight: 23 },
  footer: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'flex-end', gap: 8 },
  meta: { fontSize: 11, lineHeight: 17, color: colors.muted },
});
