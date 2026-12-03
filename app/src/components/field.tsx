import { forwardRef, useId, type ComponentRef } from 'react';
import { StyleSheet, TextInput, View, type TextInputProps } from 'react-native';
import { useTranslation } from 'react-i18next';

import { colors, fontFamily } from '@/theme';

import { Txt } from './txt';

type Props = TextInputProps & { label: string; hint?: string; error?: string | null };

// A labelled text box sized for thumbs (50 px tall).
export const Field = forwardRef<ComponentRef<typeof TextInput>, Props>(function Field(
  { label, hint, error, style, ...rest },
  ref,
) {
  const { i18n } = useTranslation();
  const id = useId();
  return (
    <View style={styles.wrap}>
      <Txt weight={700} style={styles.label} nativeID={id}>
        {label}
      </Txt>
      <TextInput
        ref={ref}
        accessibilityLabel={label}
        accessibilityLabelledBy={id}
        placeholderTextColor="#9A958B"
        {...rest}
        style={[styles.input, { fontFamily: fontFamily(i18n.language, 400) }, error ? styles.inputError : null, style]}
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
  wrap: { gap: 6, flex: 1, minWidth: 0 },
  label: { fontSize: 13 },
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
