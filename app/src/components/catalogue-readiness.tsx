import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { useReadiness } from '@/lib/whatsapp-chats';
import { colors } from '@/theme';

import { ChevronRight } from './icons';
import { Txt } from './txt';

const GREEN = '#117C60';
const PREVIEW = 5;

// "Needs details (N)": stock items the assistant cannot describe or match well. Report only.
export function CatalogueReadiness({ active, ownerKey }: { active: boolean; ownerKey: string }) {
  const { t } = useTranslation();
  const readiness = useReadiness(active, ownerKey);
  const [open, setOpen] = useState(false);
  const data = readiness.data;
  if (readiness.error === 'key' || readiness.error === 'denied') return null;
  const items = data ? (open ? data.items : data.items.slice(0, PREVIEW)) : [];
  return <View style={styles.card}>
    <Txt weight={700} style={{ fontSize: 15 }} accessibilityRole="header">{t('chats.readinessTitle', { count: data?.total ?? 0 })}</Txt>
    {readiness.loading && !data && !readiness.error ? <ActivityIndicator color={GREEN} /> : null}
    {readiness.error ? <View style={{ gap: 6 }}>
      <Txt style={styles.muted}>{t(readiness.error === 'unavailable' ? 'chats.readinessUnavailable' : 'common.networkError')}</Txt>
      <Pressable accessibilityRole="button" onPress={readiness.retry} style={styles.button}><Txt weight={700} style={{ color: GREEN, fontSize: 13 }}>{t('common.tryAgain')}</Txt></Pressable>
    </View> : null}
    {data ? <>
      <Txt style={styles.muted}>{t(data.items.length ? 'chats.readinessHint' : 'chats.readinessNone')}</Txt>
      {items.map((item) => {
        const name = item.title?.trim() || t('chats.untitled', { id: item.id });
        return <Pressable key={item.id} accessibilityRole="link" accessibilityLabel={t('chats.editItem', { name })}
          onPress={() => router.push(`/stock/${item.id}/edit`)} style={({ pressed }) => [styles.row, pressed && { opacity: 0.85 }]}>
          <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
            <Txt weight={600} numberOfLines={1}>{name}</Txt>
            <Txt style={styles.missing}>{t('chats.missingLabel', { list: item.missing.map((code) => t(`chats.missing_${code}`, { defaultValue: code })).join(', ') })}</Txt>
          </View>
          <ChevronRight size={18} color={colors.muted} />
        </Pressable>;
      })}
      {data.items.length > PREVIEW ? <Pressable accessibilityRole="button" onPress={() => setOpen((v) => !v)} style={styles.button}>
        <Txt weight={700} style={{ color: GREEN, fontSize: 13 }}>{t(open ? 'chats.showLess' : 'chats.showAll', { count: data.items.length })}</Txt>
      </Pressable> : null}
      {data.total > data.items.length ? <Txt style={styles.muted}>{t('chats.readinessMore', { shown: data.items.length, total: data.total })}</Txt> : null}
    </> : null}
  </View>;
}

const styles = StyleSheet.create({
  card: { backgroundColor: '#fff', borderRadius: 14, borderWidth: 1, borderColor: colors.line, padding: 14, gap: 8 },
  muted: { fontSize: 13, lineHeight: 20, color: colors.muted },
  missing: { fontSize: 12, lineHeight: 18, color: '#8A5A00' },
  row: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 8, borderTopWidth: 1, borderTopColor: colors.line },
  button: { minHeight: 40, alignSelf: 'flex-start', borderWidth: 1, borderColor: GREEN, borderRadius: 10, paddingHorizontal: 12, justifyContent: 'center' },
});
