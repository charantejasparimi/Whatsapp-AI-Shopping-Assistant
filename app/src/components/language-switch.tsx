import { Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { setLanguage, type Language } from '@/i18n';
import { colors } from '@/theme';

import { Txt } from './txt';

type Props = {
  // "light" sits on the cream ground; "onColor" sits on a coloured header; "soft" is a white
  // active pill on a pale grey track (home screen).
  variant?: 'light' | 'onColor' | 'soft';
  activeColor?: string;
};

const OPTIONS: { lang: Language; label: string; family: string }[] = [
  { lang: 'en', label: 'English', family: 'Inter_700Bold' },
  { lang: 'te', label: 'తెలుగు', family: 'NotoSansTelugu_700Bold' },
];

export function LanguageSwitch({ variant = 'light', activeColor = colors.ink }: Props) {
  const { i18n, t } = useTranslation();
  const onColor = variant === 'onColor';
  const soft = variant === 'soft';

  return (
    <View
      accessibilityRole="radiogroup"
      accessibilityLabel={t('language.label')}
      style={[styles.group, { backgroundColor: onColor ? 'rgba(255,255,255,0.22)' : soft ? '#E7E8EF' : colors.chip }]}>
      {OPTIONS.map(({ lang, label, family }) => {
        const on = i18n.language === lang;
        const bg = on ? (onColor || soft ? '#fff' : colors.ink) : 'transparent';
        const fg = on ? (onColor ? activeColor : soft ? colors.ink : '#fff') : onColor ? '#fff' : soft ? '#6B7080' : colors.ink;
        return (
          <Pressable
            key={lang}
            accessibilityRole="radio"
            accessibilityState={{ checked: on }}
            onPress={() => void setLanguage(lang)}
            style={[styles.option, { backgroundColor: bg }]}>
            {/* Each label stays in its own script, whatever the current language. */}
            <Txt style={{ color: fg, fontFamily: family, fontSize: 14 }}>{label}</Txt>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  group: { flexDirection: 'row', borderRadius: 999, padding: 2, gap: 2 },
  option: { minHeight: 44, paddingHorizontal: 16, borderRadius: 999, alignItems: 'center', justifyContent: 'center' },
});
