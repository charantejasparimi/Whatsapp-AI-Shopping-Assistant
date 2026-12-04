import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Alert, Platform, Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { useArchive } from '@/lib/stock';
import { colors } from '@/theme';

import { Txt } from './txt';

// Asks first, then removes the item from stock, downloads and the WhatsApp assistant.
// It is kept in the database (archived), so the stock list can offer "Undo" for a few seconds.
function confirm(title: string, message: string, ok: string, cancel: string): Promise<boolean> {
  if (Platform.OS === 'web') {
    return Promise.resolve(typeof window !== 'undefined' && window.confirm(`${title}\n\n${message}`));
  }
  return new Promise((resolve) =>
    Alert.alert(title, message, [
      { text: cancel, style: 'cancel', onPress: () => resolve(false) },
      { text: ok, style: 'destructive', onPress: () => resolve(true) },
    ]),
  );
}

export function DeleteItemButton({ id, name }: { id: number; name: string }) {
  const { t } = useTranslation();
  const archive = useArchive();
  const [failed, setFailed] = useState(false);

  const onPress = async () => {
    const yes = await confirm(
      t('stock.delete.confirmTitle', { name }),
      t('stock.delete.confirmBody'),
      t('stock.delete.confirm'),
      t('common.cancel'),
    );
    if (!yes) return;
    setFailed(false);
    archive.mutate(
      { id },
      {
        onSuccess: () => router.dismissTo({ pathname: '/stock', params: { archived: String(id) } }),
        onError: () => setFailed(true),
      },
    );
  };

  return (
    <View style={{ gap: 4, marginTop: 8 }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={t('stock.delete.button')}
        disabled={archive.isPending}
        onPress={() => void onPress()}
        style={({ pressed }) => [styles.button, (pressed || archive.isPending) && { opacity: 0.7 }]}>
        {archive.isPending ? <ActivityIndicator color={colors.danger} /> : null}
        <Txt weight={700} style={{ color: colors.danger, fontSize: 15 }}>
          {t('stock.delete.button')}
        </Txt>
      </Pressable>
      <Txt style={{ fontSize: 12, color: colors.muted, textAlign: 'center' }}>{t('stock.delete.hint')}</Txt>
      {failed ? (
        <Txt accessibilityRole="alert" style={{ fontSize: 13, color: colors.danger, textAlign: 'center' }}>
          {t('common.networkError')}
        </Txt>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  button: {
    minHeight: 48,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.danger,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: '#fff',
  },
});
