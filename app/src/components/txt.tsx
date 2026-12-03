import { Platform, StyleSheet, Text, type TextProps } from 'react-native';
import { useTranslation } from 'react-i18next';

import { colors, fontFamily, type Weight } from '@/theme';

type Props = TextProps & { weight?: Weight };

// Text in the current language's font. Telugu uses Noto Sans Telugu, English uses Inter.
// On web, Inter follows as a fallback so English names inside Telugu text still look right.
export function Txt({ weight = 400, style, ...rest }: Props) {
  const { i18n } = useTranslation();
  const family = fontFamily(i18n.language, weight);
  const fallback = Platform.OS === 'web' && i18n.language === 'te' ? `${family}, ${fontFamily('en', weight)}` : family;
  return <Text {...rest} style={[styles.base, { fontFamily: fallback }, style]} />;
}

const styles = StyleSheet.create({
  base: { color: colors.ink, fontSize: 16 },
});
