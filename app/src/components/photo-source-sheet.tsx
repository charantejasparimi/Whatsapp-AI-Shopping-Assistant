import { Modal, Pressable, StyleSheet } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { colors } from '@/theme';

import { Txt } from './txt';

// Camera or gallery, as a small sheet from the bottom (phones only; web opens files directly).
export function PhotoSourceSheet({
  visible,
  onPick,
  onClose,
}: {
  visible: boolean;
  onPick: (source: 'camera' | 'gallery') => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <Pressable style={styles.backdrop} onPress={onClose} accessibilityLabel={t('common.close')} />
      <SafeAreaView edges={['bottom']} style={styles.sheet}>
        {(['camera', 'gallery'] as const).map((s) => (
          <Pressable key={s} accessibilityRole="button" onPress={() => onPick(s)} style={styles.btn}>
            <Txt weight={700} style={{ fontSize: 17 }}>
              {t(`stock.${s}`)}
            </Txt>
          </Pressable>
        ))}
        <Pressable accessibilityRole="button" onPress={onClose} style={styles.btn}>
          <Txt weight={600} style={{ fontSize: 16, color: colors.muted }}>
            {t('common.close')}
          </Txt>
        </Pressable>
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 12, gap: 8 },
  btn: { minHeight: 56, borderRadius: 14, backgroundColor: '#fff', alignItems: 'center', justifyContent: 'center' },
});
