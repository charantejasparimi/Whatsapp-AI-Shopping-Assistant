import { router, type Href } from 'expo-router';
import { Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ChevronRight } from '@/components/icons';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { colors } from '@/theme';

// "How do you want to add it?" — the three ways from the design.
export default function AddStock() {
  const { t } = useTranslation();
  const options: { key: 'a' | 'b' | 'c'; href: Href | null; best?: boolean }[] = [
    { key: 'a', href: '/stock/new', best: true },
    { key: 'b', href: null }, // collage split arrives in the next phase
    { key: 'c', href: '/stock/new?paste=1' },
  ];

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView contentContainerStyle={styles.body}>
        <TopBar backLabel={t('stock.title')} backTo="/stock" />
        <Txt weight={700} style={styles.title} accessibilityRole="header">
          {t('stock.chooser.title')}
        </Txt>
        <Txt weight={600} style={{ fontSize: 16 }}>
          {t('stock.chooser.how')}
        </Txt>
        {options.map((o) => {
          const disabled = !o.href;
          return (
            <Pressable
              key={o.key}
              accessibilityRole="link"
              accessibilityState={{ disabled }}
              disabled={disabled}
              onPress={() => o.href && router.push(o.href)}
              style={({ pressed }) => [styles.card, o.best && styles.best, disabled && { opacity: 0.55 }, pressed && { opacity: 0.85 }]}>
              <View style={{ flex: 1, gap: 6 }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <Txt weight={700} style={{ fontSize: 17 }}>
                    {t(`stock.chooser.${o.key}`)}
                  </Txt>
                  {o.best ? <Badge label={t('stock.chooser.best')} bg={colors.stock} fg="#fff" /> : null}
                  {disabled ? <Badge label={t('stock.chooser.soon')} bg={colors.chip} fg={colors.muted} /> : null}
                </View>
                <Txt style={{ fontSize: 14, color: colors.muted, lineHeight: 20 }}>{t(`stock.chooser.${o.key}d`)}</Txt>
              </View>
              {!disabled ? <ChevronRight color={colors.stock} size={22} /> : null}
            </Pressable>
          );
        })}
        <View style={styles.note}>
          <Txt weight={600} style={{ fontSize: 13, color: '#5C4400' }}>
            {t('stock.chooser.note')}
          </Txt>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

function Badge({ label, bg, fg }: { label: string; bg: string; fg: string }) {
  return (
    <View style={{ backgroundColor: bg, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3 }}>
      <Txt weight={700} style={{ fontSize: 11, color: fg }}>
        {label}
      </Txt>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 32, gap: 14, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 26, letterSpacing: -0.2 },
  card: {
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 18,
    padding: 16,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  best: { borderWidth: 2, borderColor: colors.stock },
  note: { backgroundColor: '#FFF3C4', borderRadius: 12, padding: 12 },
});
