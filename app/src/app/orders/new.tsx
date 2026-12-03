import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { emptyOrder, OrderForm, toOrderInput, type OrderErrors, type OrderFormValues } from '@/components/order-form';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { UploadGrid, useDraftUploads, usePhotoPicker } from '@/components/upload-grid';
import { useCreateOrder } from '@/lib/orders';
import { colors } from '@/theme';

export default function NewOrder() {
  const { t } = useTranslation();
  const params = useLocalSearchParams<{ type?: string }>();
  const [values, setValues] = useState<OrderFormValues>(() => emptyOrder(params.type === 'printing' ? 'printing' : 'tailoring'));
  const [errors, setErrors] = useState<OrderErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const uploads = useDraftUploads();
  const picker = usePhotoPicker(uploads.add, () => setFailure(t('stock.permission')));
  const create = useCreateOrder();

  const save = () => {
    const { input, errors: e } = toOrderInput(values, t);
    setErrors(e);
    if (!input || uploads.uploading || uploads.failed) return;
    setFailure(null);
    create.mutate(
      { ...input, files: uploads.files },
      {
        onSuccess: (o) => router.replace(`/orders/${o.id}`),
        onError: () => setFailure(t('common.networkError')),
      },
    );
  };

  const busy = create.isPending || uploads.uploading > 0;
  const done = uploads.items.length - uploads.uploading - uploads.failed;

  return (
    <SafeAreaView style={styles.screen}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
          <TopBar backLabel={t('orders.title')} backTo="/orders" color={colors.orders} />
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {t('orders.form.newTitle')}
          </Txt>

          <OrderForm values={values} onChange={setValues} errors={errors} isNew />

          <View style={styles.card}>
            <Txt weight={700} style={{ fontSize: 17 }} accessibilityRole="header">
              {t('orders.form.photos')}
            </Txt>
            <UploadGrid uploads={uploads} onAdd={picker.open} addLabel={t('orders.form.addPhoto')} />
          </View>

          {uploads.uploading ? (
            <Txt weight={600} style={styles.info} accessibilityLiveRegion="polite">
              {t('orders.form.uploading', { done, total: uploads.items.length })}
            </Txt>
          ) : null}
          {uploads.failed ? (
            <View style={styles.error} accessibilityRole="alert">
              <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
                {t('orders.form.uploadsFailed')}
              </Txt>
            </View>
          ) : null}
          {failure ? (
            <View style={styles.error} accessibilityRole="alert">
              <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
                {failure}
              </Txt>
            </View>
          ) : null}

          <Pressable
            accessibilityRole="button"
            accessibilityState={{ busy, disabled: busy || uploads.failed > 0 }}
            disabled={busy || uploads.failed > 0}
            onPress={save}
            style={({ pressed }) => [styles.save, (pressed || busy || uploads.failed > 0) && { opacity: 0.7 }]}>
            {busy ? <ActivityIndicator color="#fff" /> : null}
            <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
              {create.isPending ? t('common.saving') : t('orders.form.save')}
            </Txt>
          </Pressable>
        </ScrollView>
      </KeyboardAvoidingView>
      {picker.sheet}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 40, gap: 16, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 26, letterSpacing: -0.2 },
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 18, padding: 14, gap: 12 },
  info: { fontSize: 13, color: colors.muted },
  error: { backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 },
  save: {
    minHeight: 54,
    borderRadius: 14,
    backgroundColor: colors.orders,
    flexDirection: 'row',
    gap: 10,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
