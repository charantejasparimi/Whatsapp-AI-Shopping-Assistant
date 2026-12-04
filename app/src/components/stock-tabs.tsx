import { router } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { colors } from '@/theme';

import { Txt } from './txt';

type Tab = 'items' | 'options' | 'requests';
const ROUTES: Record<Tab, '/stock' | '/stock/options' | '/stock/requests'> = {
  items: '/stock',
  options: '/stock/options',
  requests: '/stock/requests',
};
const LABELS: Record<Tab, string> = {
  items: 'catalog.itemsTab',
  options: 'catalog.optionsTab',
  requests: 'stockReq.tab',
};

// Stock items · Dropdowns · Requests (who asked for which product on WhatsApp).
export function StockTabs({ active, newRequests = 0 }: { active: Tab; newRequests?: number }) {
  const { t } = useTranslation();
  return (
    <View style={styles.tabs}>
      {(['items', 'options', 'requests'] as const).map((tab) => {
        const on = tab === active;
        return (
          <Pressable
            key={tab}
            accessibilityRole="tab"
            accessibilityState={{ selected: on }}
            accessibilityLabel={tab === 'requests' && newRequests ? `${t(LABELS[tab])}, ${newRequests}` : undefined}
            onPress={() => !on && router.replace(ROUTES[tab])}
            style={[styles.tab, on && styles.active]}>
            <Txt weight={700} numberOfLines={1} style={{ color: on ? '#fff' : colors.stockDeep, fontSize: 14 }}>
              {t(LABELS[tab])}
            </Txt>
            {tab === 'requests' && newRequests > 0 ? (
              <View style={styles.count}>
                <Txt weight={700} style={{ fontSize: 11, color: colors.onLime }}>{newRequests}</Txt>
              </View>
            ) : null}
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: 'row', gap: 4, padding: 5, borderRadius: 16, backgroundColor: colors.chip },
  tab: { flex: 1, minHeight: 46, flexDirection: 'row', gap: 6, justifyContent: 'center', alignItems: 'center', borderRadius: 12, paddingHorizontal: 6 },
  active: { backgroundColor: colors.stock },
  count: { minWidth: 20, height: 20, borderRadius: 10, paddingHorizontal: 5, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.lime },
});
