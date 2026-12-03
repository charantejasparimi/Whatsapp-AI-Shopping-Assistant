import { Image } from 'expo-image';
import type { ImagePickerAsset } from 'expo-image-picker';
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Linking,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { CloseIcon, PlusIcon } from '@/components/icons-extra';
import { measureLabel } from '@/components/order-form';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { usePhotoPicker } from '@/components/upload-grid';
import { ApiError } from '@/lib/api';
import {
  shortDate,
  showPhone,
  STEPS,
  useAddOrderFiles,
  useAddPayment,
  useOrder,
  useRemoveOrderFile,
  useRemovePayment,
  useSetStatus,
  type OrderDetail,
  type OrderFile,
  type OrderStatus,
} from '@/lib/orders';
import { uploadSource } from '@/lib/photos';
import { rupees } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

type Undo = { kind: 'payment' | 'file'; id: number } | null;

export default function OrderPage() {
  const { t, i18n } = useTranslation();
  const insets = useSafeAreaInsets();
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const order = useOrder(id);
  const [notice, setNotice] = useState<string | null>(null);
  const [undo, setUndo] = useState<Undo>(null);
  const removePayment = useRemovePayment();
  const removeFile = useRemoveOrderFile();

  const o = order.data;
  if (!o) {
    return (
      <SafeAreaView style={styles.screen}>
        <View style={{ paddingHorizontal: 20 }}>
          <TopBar backLabel={t('orders.title')} backTo="/orders" color={colors.orders} />
        </View>
        <View style={styles.center}>
          {order.isError ? (
            <Txt style={styles.muted}>
              {order.error instanceof ApiError && order.error.status === 404 ? t('orders.notFound') : t('common.networkError')}
            </Txt>
          ) : (
            <ActivityIndicator color={colors.orders} />
          )}
        </View>
      </SafeAreaView>
    );
  }

  const lang = i18n.language;
  const due = o.due_date ? shortDate(o.due_date, lang) : null;
  const phone = o.customer.phone;
  const waText =
    t('orders.detail.waMessage', { name: o.customer.name, item: o.title, status: t(`orders.status.${o.status}`) }) +
    (due ? t('orders.detail.waDue', { date: due }) : '') +
    (o.balance > 0 ? t('orders.detail.waBalance', { amount: rupees(o.balance) }) : '');

  const doUndo = () => {
    if (!undo) return;
    if (undo.kind === 'payment') removePayment.mutate({ paymentId: undo.id, restore: true });
    else removeFile.mutate({ fileId: undo.id, restore: true });
    setUndo(null);
  };

  return (
    <SafeAreaView style={styles.screen} edges={['top', 'left', 'right']}>
      <ScrollView contentContainerStyle={[styles.body, { paddingBottom: (phone ? 110 : 40) + insets.bottom }]}>
        <TopBar
          backLabel={t('orders.title')}
          backTo="/orders"
          color={colors.orders}
          right={
            <Pressable accessibilityRole="link" onPress={() => router.push(`/orders/${id}/edit`)} style={styles.edit}>
              <Txt weight={700} style={{ color: colors.orders, fontSize: 15 }}>
                {t('orders.detail.edit')}
              </Txt>
            </Pressable>
          }
        />

        <View>
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {o.customer.name}
          </Txt>
          <Txt weight={500} style={[styles.muted, { color: o.overdue ? colors.danger : colors.muted }]}>
            {due ? t('orders.detail.itemDue', { item: o.title, date: due }) : o.title}
          </Txt>
        </View>

        <Stepper order={o} onError={() => setNotice(t('common.networkError'))} />

        <View style={styles.card}>
          <Row label={t('orders.detail.item')} value={o.title} />
          {o.colour ? <Row label={t('orders.detail.colour')} value={o.colour} /> : null}
          {o.notes ? <Row label={t('orders.detail.notes')} value={o.notes} /> : null}
          <Files order={o} onRemoved={(fileId) => setUndo({ kind: 'file', id: fileId })} onError={setNotice} />
        </View>

        {o.type === 'tailoring' && o.measurements && Object.keys(o.measurements).length ? (
          <View style={styles.card}>
            <View style={styles.head}>
              <Txt weight={700} style={styles.cardTitle}>
                {t('orders.detail.measurements')}
              </Txt>
              <Txt style={styles.muted}>{t(o.measure_unit === 'cm' ? 'orders.form.cm' : 'orders.form.inches')}</Txt>
            </View>
            <View style={styles.grid3}>
              {Object.entries(o.measurements).map(([k, v]) => (
                <View key={k} style={styles.measure}>
                  <Txt style={styles.small} numberOfLines={1}>
                    {measureLabel(k, t)}
                  </Txt>
                  <Txt weight={700} style={{ fontSize: 17 }}>
                    {v}
                  </Txt>
                </View>
              ))}
            </View>
          </View>
        ) : null}

        {o.type === 'printing' && o.items.length ? (
          <View style={styles.card}>
            <View style={styles.head}>
              <Txt weight={700} style={styles.cardTitle}>
                {t('orders.detail.pieces')}
              </Txt>
              <Txt style={styles.muted}>{t('orders.form.totalPieces', { count: o.items.reduce((n, i) => n + i.qty, 0) })}</Txt>
            </View>
            <View style={styles.grid3}>
              {o.items.map((it) => (
                <View key={it.size_label} style={styles.measure}>
                  <Txt style={styles.small}>{it.size_label}</Txt>
                  <Txt weight={700} style={{ fontSize: 17 }}>
                    {it.qty}
                  </Txt>
                </View>
              ))}
            </View>
          </View>
        ) : null}

        {phone || o.customer.address ? (
          <View style={styles.card}>
            <Txt weight={700} style={styles.cardTitle}>
              {t('orders.detail.customer')}
            </Txt>
            {phone ? (
              <Txt weight={600} style={{ fontSize: 15 }}>
                +91 {showPhone(phone)}
              </Txt>
            ) : null}
            {o.customer.address ? <Txt style={{ fontSize: 14, lineHeight: 20 }}>{o.customer.address}</Txt> : null}
          </View>
        ) : null}

        <Money order={o} onRemoved={(paymentId) => setUndo({ kind: 'payment', id: paymentId })} onError={setNotice} />

        {notice ? (
          <View style={styles.error} accessibilityRole="alert">
            <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
              {notice}
            </Txt>
          </View>
        ) : null}
        {undo ? (
          <View style={styles.snack} accessibilityLiveRegion="polite">
            <Txt weight={600} style={{ color: '#fff', flex: 1, fontSize: 14 }}>
              {t(undo.kind === 'payment' ? 'orders.detail.paymentRemoved' : 'orders.detail.photoRemoved')}
            </Txt>
            <Pressable accessibilityRole="button" onPress={doUndo} style={styles.snackBtn}>
              <Txt weight={700} style={{ color: '#9CC3F0' }}>
                {t('orders.undo')}
              </Txt>
            </Pressable>
          </View>
        ) : null}
      </ScrollView>

      {phone ? (
        <View style={[styles.actions, { paddingBottom: 12 + insets.bottom }]}>
          <Pressable accessibilityRole="button" onPress={() => void Linking.openURL(`tel:+91${phone}`)} style={[styles.action, styles.call]}>
            <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
              {t('orders.detail.call')}
            </Txt>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            onPress={() => void Linking.openURL(`https://wa.me/91${phone}?text=${encodeURIComponent(waText)}`)}
            style={[styles.action, styles.wa]}>
            <Txt weight={700} style={{ color: colors.orders, fontSize: 16 }}>
              {t('orders.detail.whatsapp')}
            </Txt>
          </Pressable>
        </View>
      ) : null}
    </SafeAreaView>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.kv}>
      <Txt style={[styles.muted, { flexShrink: 0 }]}>{label}</Txt>
      <Txt weight={600} style={{ fontSize: 14, flexShrink: 1, textAlign: 'right' }}>
        {value}
      </Txt>
    </View>
  );
}

// Five numbered steps; tapping one sets the status. Going back asks first.
function Stepper({ order, onError }: { order: OrderDetail; onError: () => void }) {
  const { t } = useTranslation();
  const setStatus = useSetStatus(order.id);
  const [confirm, setConfirm] = useState<OrderStatus | null>(null);
  const steps = order.steps?.length ? order.steps : STEPS[order.type];
  const current = steps.indexOf(order.status);
  const go = (s: OrderStatus) => setStatus.mutate(s, { onError });

  return (
    <View style={styles.stepper} accessibilityRole="radiogroup" accessibilityLabel={t('orders.detail.stepsLabel')}>
      {steps.map((s, i) => {
        const done = i < current;
        const on = i === current;
        return (
          <Pressable
            key={s}
            accessibilityRole="radio"
            accessibilityState={{ checked: on }}
            accessibilityLabel={t('orders.detail.step', { n: i + 1, status: t(`orders.status.${s}`) })}
            onPress={() => (i === current ? undefined : i < current ? setConfirm(s) : go(s))}
            style={styles.step}>
            <View style={[styles.stepDot, done && styles.stepDone, on && styles.stepOn]}>
              <Txt weight={700} style={{ fontSize: 13, color: done || on ? '#fff' : colors.muted }}>
                {i + 1}
              </Txt>
            </View>
            <Txt weight={on ? 700 : 500} style={{ fontSize: 11, textAlign: 'center', color: on || done ? colors.orders : colors.muted }} numberOfLines={2}>
              {t(`orders.status.${s}`)}
            </Txt>
          </Pressable>
        );
      })}
      <Modal visible={confirm !== null} transparent animationType="fade" onRequestClose={() => setConfirm(null)}>
        <View style={styles.dialogWrap}>
          <View style={styles.dialog}>
            <Txt weight={700} style={{ fontSize: 17 }}>
              {confirm ? t('orders.detail.moveBack', { status: t(`orders.status.${confirm}`) }) : ''}
            </Txt>
            <View style={{ flexDirection: 'row', gap: 10 }}>
              <Pressable accessibilityRole="button" onPress={() => setConfirm(null)} style={[styles.dialogBtn, { borderWidth: 1, borderColor: colors.border }]}>
                <Txt weight={700}>{t('orders.detail.cancel')}</Txt>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                onPress={() => {
                  if (confirm) go(confirm);
                  setConfirm(null);
                }}
                style={[styles.dialogBtn, { backgroundColor: colors.orders }]}>
                <Txt weight={700} style={{ color: '#fff' }}>
                  {t('orders.detail.moveBackYes')}
                </Txt>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

// Reference photos: grid, add more (uploaded then attached in one call), full-size viewer, remove.
function Files({ order, onRemoved, onError }: { order: OrderDetail; onRemoved: (id: number) => void; onError: (m: string) => void }) {
  const { t } = useTranslation();
  const addFiles = useAddOrderFiles(order.id);
  const remove = useRemoveOrderFile();
  const [viewing, setViewing] = useState<OrderFile | null>(null);
  const [busy, setBusy] = useState(false);

  const upload = async (assets: ImagePickerAsset[]) => {
    setBusy(true);
    try {
      const files = [];
      for (const a of assets) {
        const u = await uploadSource(a);
        files.push({ upload_id: u.upload_id, thumb_upload_id: u.thumb_upload_id, width: u.width, height: u.height });
      }
      await addFiles.mutateAsync(files);
    } catch {
      onError(t('orders.form.uploadsFailed'));
    } finally {
      setBusy(false);
    }
  };
  const picker = usePhotoPicker((a) => void upload(a), () => onError(t('stock.permission')));

  return (
    <View style={{ gap: 8 }}>
      <Txt style={styles.muted}>{t('orders.detail.photos')}</Txt>
      <View style={styles.grid3}>
        {order.files.map((f) => (
          <Pressable key={f.id} accessibilityRole="imagebutton" onPress={() => setViewing(f)} style={styles.fileCell}>
            <Image source={{ uri: f.thumb_url, cacheKey: `order-file-${f.id}` }} style={{ width: '100%', height: '100%' }} contentFit="cover" />
          </Pressable>
        ))}
        <Pressable accessibilityRole="button" disabled={busy} onPress={picker.open} style={[styles.fileCell, styles.fileAdd, busy && { opacity: 0.6 }]}>
          {busy ? <ActivityIndicator color={colors.orders} /> : <PlusIcon size={24} color={colors.orders} />}
          <Txt weight={700} style={{ fontSize: 12, color: colors.orders, textAlign: 'center' }}>
            {t('orders.form.addPhoto')}
          </Txt>
        </Pressable>
      </View>
      {picker.sheet}
      <Modal visible={viewing !== null} animationType="fade" onRequestClose={() => setViewing(null)}>
        <SafeAreaView style={styles.viewer}>
          <View style={styles.viewerBar}>
            <Pressable accessibilityRole="button" accessibilityLabel={t('common.close')} onPress={() => setViewing(null)} style={styles.viewerBtn}>
              <CloseIcon size={24} color="#fff" />
            </Pressable>
            <Pressable
              accessibilityRole="button"
              onPress={() => {
                if (!viewing) return;
                const fid = viewing.id;
                setViewing(null);
                remove.mutate({ fileId: fid }, { onSuccess: () => onRemoved(fid), onError: () => onError(t('common.networkError')) });
              }}
              style={styles.viewerBtn}>
              <Txt weight={700} style={{ color: '#FFB4A8', fontSize: 15 }}>
                {t('orders.detail.removePhoto')}
              </Txt>
            </Pressable>
          </View>
          {viewing ? (
            <Image
              source={{ uri: viewing.url, cacheKey: `order-file-full-${viewing.id}` }}
              placeholder={{ uri: viewing.thumb_url, cacheKey: `order-file-${viewing.id}` }}
              style={{ flex: 1 }}
              contentFit="contain"
            />
          ) : null}
        </SafeAreaView>
      </Modal>
    </View>
  );
}

// Total / Advance / Balance, add a payment, and the list of payments.
function Money({ order, onRemoved, onError }: { order: OrderDetail; onRemoved: (id: number) => void; onError: (m: string) => void }) {
  const { t, i18n } = useTranslation();
  const add = useAddPayment(order.id);
  const remove = useRemovePayment();
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const owed = order.balance > 0;

  const save = () => {
    const a = amount.replace(/[₹,\s]/g, '');
    if (!/^\d+(\.\d{1,2})?$/.test(a) || Number(a) <= 0) return setErr(t('orders.form.badAmount'));
    setErr(null);
    add.mutate(
      { amount: Number(a), note: note.trim() || null },
      {
        onSuccess: () => {
          setOpen(false);
          setAmount('');
          setNote('');
        },
        onError: () => setErr(t('common.networkError')),
      },
    );
  };
  const font = { fontFamily: fontFamily(i18n.language, 600) };

  return (
    <View style={{ gap: 10 }}>
      <View style={styles.tiles}>
        <View style={styles.tile}>
          <Txt style={styles.small}>{t('orders.detail.total')}</Txt>
          <Txt weight={700} style={{ fontSize: 16 }}>
            {order.total != null ? rupees(order.total) : t('orders.detail.notSet')}
          </Txt>
        </View>
        <View style={styles.tile}>
          <Txt style={styles.small}>{t('orders.detail.paid')}</Txt>
          <Txt weight={700} style={{ fontSize: 16 }}>
            {rupees(order.paid)}
          </Txt>
        </View>
        <View style={[styles.tile, owed ? { backgroundColor: colors.dangerBg, borderColor: colors.dangerBg } : null]}>
          <Txt style={[styles.small, owed && { color: colors.danger }]}>{t('orders.detail.balance')}</Txt>
          <Txt weight={700} style={{ fontSize: 16, color: owed ? colors.danger : colors.ok }}>
            {rupees(order.balance)}
          </Txt>
        </View>
      </View>

      <View style={styles.card}>
        <View style={styles.head}>
          <Txt weight={700} style={styles.cardTitle}>
            {t('orders.detail.payments')}
          </Txt>
          <Pressable accessibilityRole="button" onPress={() => setOpen(true)} style={styles.addPay}>
            <PlusIcon size={16} color={colors.orders} />
            <Txt weight={700} style={{ color: colors.orders, fontSize: 14 }}>
              {t('orders.detail.addPayment')}
            </Txt>
          </Pressable>
        </View>
        {order.payments.length === 0 ? <Txt style={styles.muted}>{t('orders.detail.noPayments')}</Txt> : null}
        {order.payments.map((p) => (
          <View key={p.id} style={styles.payment}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Txt weight={700} style={{ fontSize: 15 }}>
                {rupees(p.amount)}
              </Txt>
              <Txt style={styles.small} numberOfLines={1}>
                {shortDate(p.paid_at.slice(0, 10), i18n.language)}
                {p.note ? ` · ${p.note}` : ''}
              </Txt>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={t('orders.detail.removePayment', { amount: rupees(p.amount) })}
              onPress={() => remove.mutate({ paymentId: p.id }, { onSuccess: () => onRemoved(p.id), onError: () => onError(t('common.networkError')) })}
              style={styles.iconBtn}>
              <CloseIcon size={16} />
            </Pressable>
          </View>
        ))}
      </View>

      <Modal visible={open} transparent animationType="slide" onRequestClose={() => setOpen(false)}>
        <Pressable style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' }} onPress={() => setOpen(false)} accessibilityLabel={t('common.close')} />
        <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <SafeAreaView edges={['bottom']} style={styles.sheet}>
            <Txt weight={700} style={{ fontSize: 18 }} accessibilityRole="header">
              {t('orders.detail.addPayment')}
            </Txt>
            {owed ? (
              <Pressable accessibilityRole="button" onPress={() => setAmount(String(order.balance))} style={styles.quick}>
                <Txt weight={700} style={{ color: colors.orders }}>
                  {t('orders.detail.fullBalance', { amount: rupees(order.balance) })}
                </Txt>
              </Pressable>
            ) : null}
            <TextInput
              value={amount}
              onChangeText={setAmount}
              placeholder={t('orders.detail.amount')}
              placeholderTextColor="#9A958B"
              accessibilityLabel={t('orders.detail.amount')}
              keyboardType="decimal-pad"
              style={[styles.input, font]}
            />
            <TextInput
              value={note}
              onChangeText={setNote}
              placeholder={t('orders.detail.note')}
              placeholderTextColor="#9A958B"
              accessibilityLabel={t('orders.detail.note')}
              maxLength={120}
              style={[styles.input, font]}
            />
            {err ? (
              <Txt weight={600} style={{ color: colors.danger, fontSize: 13 }}>
                {err}
              </Txt>
            ) : null}
            <Pressable accessibilityRole="button" disabled={add.isPending} onPress={save} style={[styles.paySave, add.isPending && { opacity: 0.7 }]}>
              {add.isPending ? <ActivityIndicator color="#fff" /> : null}
              <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
                {t('orders.detail.savePayment')}
              </Txt>
            </Pressable>
          </SafeAreaView>
        </KeyboardAvoidingView>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, gap: 14, maxWidth: 560, width: '100%', alignSelf: 'center' },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 20 },
  muted: { fontSize: 14, color: colors.muted },
  small: { fontSize: 12, color: colors.muted },
  edit: { minHeight: 48, justifyContent: 'center', paddingLeft: 4 },
  title: { fontSize: 26, letterSpacing: -0.2 },
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 14, gap: 12 },
  cardTitle: { fontSize: 15 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  kv: { flexDirection: 'row', justifyContent: 'space-between', gap: 16 },
  stepper: {
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 16,
    paddingVertical: 12,
    paddingHorizontal: 4,
    flexDirection: 'row',
  },
  step: { flex: 1, minWidth: 0, alignItems: 'center', gap: 6, minHeight: 56, paddingHorizontal: 2 },
  stepDot: {
    width: 30,
    height: 30,
    borderRadius: 999,
    borderWidth: 2,
    borderColor: '#BDB7A8',
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepDone: { backgroundColor: '#7FA9D9', borderColor: '#7FA9D9' },
  stepOn: { backgroundColor: colors.orders, borderColor: colors.orders },
  grid3: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  measure: { width: '31.5%', backgroundColor: colors.ground, borderRadius: 10, paddingVertical: 8, paddingHorizontal: 10 },
  fileCell: { width: '31.5%', aspectRatio: 3 / 4, borderRadius: 10, overflow: 'hidden', backgroundColor: colors.chip },
  fileAdd: { backgroundColor: 'transparent', borderWidth: 2, borderStyle: 'dashed', borderColor: colors.orders, alignItems: 'center', justifyContent: 'center', gap: 4 },
  tiles: { flexDirection: 'row', gap: 8 },
  tile: { flex: 1, minWidth: 0, backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 12, paddingVertical: 10, alignItems: 'center', gap: 2 },
  addPay: {
    minHeight: 44,
    paddingHorizontal: 12,
    borderRadius: 12,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.orders,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  payment: { flexDirection: 'row', alignItems: 'center', gap: 8, borderTopWidth: 1, borderTopColor: '#EFEBE2', paddingTop: 8 },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  error: { backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 },
  snack: { flexDirection: 'row', alignItems: 'center', backgroundColor: colors.ink, borderRadius: 12, paddingLeft: 14, paddingRight: 4 },
  snackBtn: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 12 },
  actions: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: 20,
    paddingTop: 12,
    backgroundColor: colors.ground,
    flexDirection: 'row',
    gap: 10,
  },
  action: { flex: 1, minHeight: 54, borderRadius: 14, alignItems: 'center', justifyContent: 'center' },
  call: { backgroundColor: colors.orders },
  wa: { borderWidth: 1, borderColor: colors.orders, backgroundColor: '#fff' },
  dialogWrap: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)', alignItems: 'center', justifyContent: 'center', padding: 24 },
  dialog: { backgroundColor: '#fff', borderRadius: 18, padding: 18, gap: 16, width: '100%', maxWidth: 420 },
  dialogBtn: { flex: 1, minHeight: 48, borderRadius: 12, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 8 },
  sheet: { backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 20, gap: 12 },
  quick: { minHeight: 44, alignSelf: 'flex-start', paddingHorizontal: 14, borderRadius: 999, backgroundColor: '#E1ECF7', justifyContent: 'center' },
  input: {
    minHeight: 50,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    paddingHorizontal: 14,
    fontSize: 17,
    backgroundColor: '#fff',
    color: colors.ink,
  },
  paySave: { minHeight: 52, borderRadius: 14, backgroundColor: colors.orders, flexDirection: 'row', gap: 8, alignItems: 'center', justifyContent: 'center' },
  viewer: { flex: 1, backgroundColor: '#000' },
  viewerBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 8 },
  viewerBtn: { minHeight: 48, minWidth: 48, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 8 },
});
