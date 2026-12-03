import { forwardRef, useId, type ComponentRef } from 'react';
import { StyleSheet, TextInput, View, type TextInputProps } from 'react-native';
import { useTranslation } from 'react-i18next';

import { colors, fontFamily } from '@/theme';

import { Txt } from './txt';

// `check` marks a value the AI filled in: yellow box plus "check this" until the owner edits it.
type Props = TextInputProps & { label: string; hint?: string; error?: string | null; check?: boolean };

// A labelled text box sized for thumbs (50 px tall).
export const Field = forwardRef<ComponentRef<typeof TextInput>, Props>(function Field(
  { label, hint, error, check, style, ...rest },
  ref,
) {
  const { t, i18n } = useTranslation();
  const id = useId();
  return (
    <View style={styles.wrap}>
      <View style={styles.labelRow}>
        <Txt weight={700} style={styles.label} nativeID={id}>
          {label}
        </Txt>
        {check ? (
          <Txt weight={700} style={styles.check}>
            {t('stock.check')}
          </Txt>
        ) : null}
      </View>
      <TextInput
        ref={ref}
        accessibilityLabel={label}
        accessibilityLabelledBy={id}
        placeholderTextColor="#9A958B"
        {...rest}
        style={[styles.input, { fontFamily: fontFamily(i18n.language, 400) }, check ? styles.inputCheck : null, error ? styles.inputError : null, style]}
      />
      {error ? (
        <Txt weight={600} style={styles.error} accessibilityLiveRegion="polite">
          {error}
        </Txt>
      ) : hint ? (
        <Txt style={styles.hint}>{hint}</Txt>
      ) : null}
    </View>
  );
});

const styles = StyleSheet.create({
  wrap: { gap: 6, flexGrow: 1, minWidth: 0 },
  labelRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 6 },
  label: { fontSize: 13, flexShrink: 1 },
  check: { fontSize: 11, color: '#5C4400', backgroundColor: '#FFE38A', paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, overflow: 'hidden' },
  inputCheck: { backgroundColor: '#FFF3C4', borderColor: '#E0B800' },
  input: {
    minHeight: 50,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    paddingHorizontal: 14,
    fontSize: 16,
    backgroundColor: '#fff',
    color: colors.ink,
    minWidth: 0,
    width: '100%',
  },
  inputError: { borderColor: colors.danger },
  hint: { fontSize: 12, color: colors.muted },
  error: { fontSize: 13, color: colors.danger },
});
