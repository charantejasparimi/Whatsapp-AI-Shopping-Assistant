import { router } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { colors } from '@/theme';

import { Txt } from './txt';

export function StockTabs({ active }: { active: 'items' | 'options' }) {
  const { t } = useTranslation();
  return (
    <View style={styles.tabs}>
      {(['items', 'options'] as const).map((tab) => (
        <Pressable
          key={tab}
          accessibilityRole="tab"
          accessibilityState={{ selected: tab === active }}
          onPress={() => tab !== active && router.replace(tab === 'items' ? '/stock' : '/stock/options')}
          style={[styles.tab, tab === active && styles.active]}>
          <Txt weight={700} style={{ color: tab === active ? '#fff' : colors.stockDeep, fontSize: 15 }}>
            {t(tab === 'items' ? 'catalog.itemsTab' : 'catalog.optionsTab')}
          </Txt>
        </Pressable>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: 'row', gap: 6, padding: 5, borderRadius: 16, backgroundColor: colors.chip },
  tab: { flex: 1, minHeight: 46, justifyContent: 'center', alignItems: 'center', borderRadius: 12, paddingHorizontal: 8 },
  active: { backgroundColor: colors.stock },
});
