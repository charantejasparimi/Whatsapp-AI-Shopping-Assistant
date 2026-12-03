import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ColoursForm, emptyForm, ModelFieldsForm, toFields, type FormValues } from '@/components/model-form';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { ApiError } from '@/lib/api';
import { useCreateModel, type NewColour } from '@/lib/stock';
import { colors } from '@/theme';

export default function NewModel() {
  const { t } = useTranslation();
  const [values, setValues] = useState<FormValues>(emptyForm);
  const [colours, setColours] = useState<NewColour[]>([]);
  const [errors, setErrors] = useState<Partial<Record<keyof FormValues, string>>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const create = useCreateModel();

  const save = () => {
    const { fields, errors: e } = toFields(values, t);
    setErrors(e);
    if (!fields) return;
    setFailure(null);
    create.mutate(
      { ...fields, colours },
      {
        onSuccess: (m) => router.replace(`/stock/${m.id}`),
        onError: (err) =>
          setFailure(err instanceof ApiError && err.status === 409 ? t('stock.form.duplicate') : t('common.networkError')),
      },
    );
  };

  return (
    <SafeAreaView style={styles.screen}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
          <TopBar backLabel={t('stock.title')} backTo="/stock" />
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {t('stock.form.newTitle')}
          </Txt>
          <ModelFieldsForm values={values} errors={errors} onChange={setValues} />
          <ColoursForm value={colours} onChange={setColours} />
          {failure ? (
            <View style={styles.notice} accessibilityRole="alert">
              <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
                {failure}
              </Txt>
            </View>
          ) : null}
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ busy: create.isPending }}
            disabled={create.isPending}
            onPress={save}
            style={({ pressed }) => [styles.save, (pressed || create.isPending) && { opacity: 0.85 }]}>
            {create.isPending ? <ActivityIndicator color="#fff" /> : null}
            <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
              {create.isPending ? t('common.saving') : t('stock.form.save')}
            </Txt>
          </Pressable>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 32, gap: 16, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 26, letterSpacing: -0.2 },
  notice: { backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 },
  save: {
    minHeight: 54,
    borderRadius: 14,
    backgroundColor: colors.stock,
    flexDirection: 'row',
    gap: 10,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 4,
  },
});
