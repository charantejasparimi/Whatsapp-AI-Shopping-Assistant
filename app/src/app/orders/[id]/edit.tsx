import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { OrderForm, orderToValues, toOrderInput, type OrderErrors, type OrderFormValues } from '@/components/order-form';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { useArchiveOrder, useOrder, useUpdateOrder, type OrderDetail } from '@/lib/orders';
import { colors } from '@/theme';

export default function EditOrder() {
  const { t } = useTranslation();
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const order = useOrder(id);
  return (
    <SafeAreaView style={styles.screen}>
      {order.data ? (
        <EditForm key={order.data.id} order={order.data} />
      ) : (
        <View style={{ paddingHorizontal: 20 }}>
          <TopBar backLabel={t('orders.title')} backTo={`/orders/${id}`} color={colors.orders} />
          {order.isError ? <Txt style={{ color: colors.muted }}>{t('common.networkError')}</Txt> : <ActivityIndicator color={colors.orders} />}
        </View>
      )}
    </SafeAreaView>
  );
}

function EditForm({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const [values, setValues] = useState<OrderFormValues>(() => orderToValues(order));
  const [errors, setErrors] = useState<OrderErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const update = useUpdateOrder(order.id);
  const archive = useArchiveOrder();
  const busy = update.isPending || archive.isPending;

  const save = () => {
    const { input, errors: e } = toOrderInput(values, t);
    setErrors(e);
    if (!input) return;
    setFailure(null);
    const { type: _type, advance: _advance, files: _files, ...patch } = input;
    // Clear measurements or sizes the owner emptied, so the saved order matches the form.
    const body = order.type === 'tailoring' ? { ...patch, measurements: patch.measurements ?? {} } : { ...patch, items: patch.items ?? [] };
    update.mutate(body, { onSuccess: () => router.back(), onError: () => setFailure(t('common.networkError')) });
  };

  const doArchive = () =>
    archive.mutate(
      { id: order.id },
      {
        onSuccess: () => router.dismissTo({ pathname: '/orders', params: { archived: String(order.id), type: order.type } }),
        onError: () => setFailure(t('common.networkError')),
      },
    );

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
        <TopBar backLabel={t('orders.title')} backTo={`/orders/${order.id}`} color={colors.orders} />
        <Txt weight={700} style={styles.title} accessibilityRole="header">
          {t('orders.form.editTitle')}
        </Txt>
        <OrderForm values={values} onChange={setValues} errors={errors} isNew={false} />
        {failure ? (
          <View style={styles.error} accessibilityRole="alert">
            <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
              {failure}
            </Txt>
          </View>
        ) : null}
        <Pressable accessibilityRole="button" disabled={busy} onPress={save} style={({ pressed }) => [styles.save, (pressed || busy) && { opacity: 0.8 }]}>
          {update.isPending ? <ActivityIndicator color="#fff" /> : null}
          <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
            {update.isPending ? t('common.saving') : t('orders.form.saveChanges')}
          </Txt>
        </Pressable>
        <View style={{ gap: 4, marginTop: 8 }}>
          <Pressable accessibilityRole="button" disabled={busy} onPress={doArchive} style={styles.archive}>
            <Txt weight={700} style={{ color: colors.danger, fontSize: 15 }}>
              {t('orders.form.archive')}
            </Txt>
          </Pressable>
          <Txt style={{ fontSize: 12, color: colors.muted, textAlign: 'center' }}>{t('orders.form.archiveHint')}</Txt>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 40, gap: 16, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 26, letterSpacing: -0.2 },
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
  archive: { minHeight: 50, borderRadius: 14, borderWidth: 1, borderColor: colors.danger, alignItems: 'center', justifyContent: 'center' },
});
