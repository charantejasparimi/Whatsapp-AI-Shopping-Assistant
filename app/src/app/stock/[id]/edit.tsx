import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ModelFieldsForm, toFields, type FormValues } from '@/components/model-form';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { ApiError } from '@/lib/api';
import { useArchive, useModel, useUpdateModel, type StockModel } from '@/lib/stock';
import { colors } from '@/theme';

const toValues = (m: StockModel): FormValues => ({
  brand: m.brand?.name_en ?? '',
  audience_id: m.audience_id ?? null,
  category_id: m.category_id ?? null,
  code: m.code ?? '',
  title_en: m.title_en,
  title_te: m.title_te ?? '',
  fabric: m.fabric ?? '',
  price: m.price != null ? String(m.price) : '',
  low_stock_threshold: String(m.low_stock_threshold),
});

export default function EditModel() {
  const { t } = useTranslation();
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const model = useModel(id);

  return (
    <SafeAreaView style={styles.screen}>
      {model.data ? (
        <EditForm key={model.data.id} model={model.data} />
      ) : (
        <View style={{ paddingHorizontal: 20 }}>
          <TopBar backLabel={t('stock.title')} backTo={`/stock/${id}`} />
          <ActivityIndicator color={colors.stock} />
        </View>
      )}
    </SafeAreaView>
  );
}

function EditForm({ model }: { model: StockModel }) {
  const { t } = useTranslation();
  const [values, setValues] = useState<FormValues>(() => toValues(model));
  const [checks, setChecks] = useState<Set<keyof FormValues>>(new Set());
  const [errors, setErrors] = useState<Partial<Record<keyof FormValues, string>>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const update = useUpdateModel(model.id);
  const archive = useArchive();
  const busy = update.isPending || archive.isPending;

  const save = () => {
    const { fields, errors: e } = toFields(values, t);
    setErrors(e);
    if (!fields) return;
    setFailure(null);
    update.mutate(fields, {
      onSuccess: () => router.back(),
      onError: (err) =>
        setFailure(err instanceof ApiError && err.status === 409 ? t('stock.form.duplicate') : t('common.networkError')),
    });
  };

  const doArchive = () =>
    archive.mutate(
      { id: model.id },
      {
        onSuccess: () => router.dismissTo({ pathname: '/stock', params: { archived: String(model.id) } }),
        onError: () => setFailure(t('common.networkError')),
      },
    );

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
        <TopBar backLabel={t('stock.title')} backTo={`/stock/${model.id}`} />
        <Txt weight={700} style={styles.title} accessibilityRole="header">
          {t('stock.form.editTitle')}
        </Txt>
        <ModelFieldsForm
          values={values}
          errors={errors}
          onChange={(v, edited) => {
            setValues(v);
            if (edited) setChecks((c) => new Set([...c].filter((k) => k !== edited)));
          }}
          checks={checks}
          onTranslated={(f) => setChecks((c) => new Set([...c, f]))}
        />
        {failure ? (
          <View style={styles.notice} accessibilityRole="alert">
            <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
              {failure}
            </Txt>
          </View>
        ) : null}
        <Pressable
          accessibilityRole="button"
          disabled={busy}
          onPress={save}
          style={({ pressed }) => [styles.save, (pressed || busy) && { opacity: 0.85 }]}>
          {update.isPending ? <ActivityIndicator color="#fff" /> : null}
          <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
            {update.isPending ? t('common.saving') : t('stock.form.saveChanges')}
          </Txt>
        </Pressable>
        <View style={styles.archiveBox}>
          <Pressable accessibilityRole="button" disabled={busy} onPress={doArchive} style={styles.archive}>
            <Txt weight={700} style={{ color: colors.danger, fontSize: 15 }}>
              {t('stock.form.archive')}
            </Txt>
          </Pressable>
          <Txt style={{ fontSize: 12, color: colors.muted, textAlign: 'center' }}>{t('stock.form.archiveHint')}</Txt>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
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
  },
  archiveBox: { gap: 4, marginTop: 8 },
  archive: {
    minHeight: 50,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.danger,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
