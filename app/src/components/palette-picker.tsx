import { Modal, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { colourName, UNTAGGED, usePalette, type PaletteColour } from '@/lib/stock';
import { colors } from '@/theme';

import { Txt } from './txt';

// Pick a colour from the shop's fixed list. Colours in `exclude` are left out.
// `allowNone` adds "No colour" first, for photos the owner doesn't want to tag yet.
export function PalettePicker({
  visible,
  exclude,
  onPick,
  onClose,
  allowNone = false,
  title,
}: {
  visible: boolean;
  exclude: string[];
  onPick: (c: PaletteColour) => void;
  onClose: () => void;
  allowNone?: boolean;
  title?: string;
}) {
  const { t, i18n } = useTranslation();
  const { data = [] } = usePalette();
  const options = [...(allowNone ? [UNTAGGED] : []), ...data].filter((c) => !exclude.includes(c.key));

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <Pressable style={styles.backdrop} onPress={onClose} accessibilityLabel={t('common.close')} />
      <SafeAreaView edges={['bottom']} style={styles.sheet}>
        <View style={styles.head}>
          <Txt weight={700} style={{ fontSize: 18 }} accessibilityRole="header">
            {title ?? t('stock.pickColour')}
          </Txt>
          <Pressable accessibilityRole="button" onPress={onClose} style={styles.close}>
            <Txt weight={700} style={{ color: colors.stock }}>
              {t('common.close')}
            </Txt>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={styles.grid}>
          {options.map((c) => (
            <Pressable
              key={c.key}
              accessibilityRole="button"
              onPress={() => onPick(c)}
              style={({ pressed }) => [styles.option, pressed && { backgroundColor: colors.stockTint }]}>
              <View style={[styles.swatch, { backgroundColor: c.hex }, c.key === UNTAGGED.key && styles.noneSwatch]} />
              <Txt weight={600} style={{ fontSize: 14, flexShrink: 1 }} numberOfLines={2}>
                {colourName(c, i18n.language)}
              </Txt>
            </Pressable>
          ))}
        </ScrollView>
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, maxHeight: '75%' },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 20, paddingTop: 16 },
  close: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 4 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, padding: 20, paddingTop: 8 },
  noneSwatch: { borderStyle: 'dashed', borderColor: colors.muted, borderWidth: 2 },
  option: {
    width: '48%',
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: 12,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
  },
  swatch: { width: 24, height: 24, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(0,0,0,0.2)' },
});
