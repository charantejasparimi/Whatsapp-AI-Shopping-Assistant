import { useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import {
  addDays,
  fromDisplay,
  showPhone,
  tenDigits,
  toDisplay,
  useCustomers,
  type OrderDetail,
  type OrderInput,
  type OrderType,
  type SizeItem,
} from '@/lib/orders';
import { rupees } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

import { Field } from './field';
import { CloseIcon, PlusIcon } from './icons-extra';
import { Txt } from './txt';

export const DEFAULT_MEASURES = ['chest', 'waist', 'length', 'shoulder', 'sleeve', 'neck'] as const;
const TAILORING_CHIPS = ['shirt', 'pant', 'suit', 'sherwani', 'blouse', 'kurta', 'weddingDress', 'alteration'] as const;
const PRINTING_CHIPS = ['tshirt', 'jerseys', 'polo', 'weddingShirt'] as const;
const PRINT_SIZES = ['S', 'M', 'L', 'XL', '2XL', '3XL'];

export type Measure = { key: string; value: string };
export type OrderFormValues = {
  type: OrderType;
  customerId: number | null;
  name: string;
  phone: string;
  address: string;
  title: string;
  colour: string;
  due: string; // DD/MM/YYYY as typed
  notes: string;
  unit: 'in' | 'cm';
  measures: Measure[];
  items: SizeItem[];
  total: string;
  advance: string;
};
export type OrderErrors = Partial<Record<'name' | 'phone' | 'title' | 'due' | 'total' | 'advance', string>>;

export function emptyOrder(type: OrderType): OrderFormValues {
  return {
    type,
    customerId: null,
    name: '',
    phone: '',
    address: '',
    title: '',
    colour: '',
    due: '',
    notes: '',
    unit: 'in',
    measures: DEFAULT_MEASURES.map((key) => ({ key, value: '' })),
    items: [],
    total: '',
    advance: '',
  };
}

export function orderToValues(o: OrderDetail): OrderFormValues {
  const saved = o.measurements ?? {};
  const measures: Measure[] = DEFAULT_MEASURES.map((key) => ({ key, value: saved[key] ?? '' }));
  for (const [key, value] of Object.entries(saved)) if (!(DEFAULT_MEASURES as readonly string[]).includes(key)) measures.push({ key, value });
  return {
    type: o.type,
    customerId: o.customer.id,
    name: o.customer.name,
    phone: o.customer.phone ?? '',
    address: o.customer.address ?? '',
    title: o.title,
    colour: o.colour ?? '',
    due: toDisplay(o.due_date),
    notes: o.notes ?? '',
    unit: o.measure_unit ?? 'in',
    measures,
    items: o.items,
    total: o.total != null ? String(o.total) : '',
    advance: '',
  };
}

const money = (s: string) => s.replace(/[₹,\s]/g, '');
const isMoney = (s: string) => /^\d+(\.\d{1,2})?$/.test(s);

// Check the form and turn it into what the API takes.
export function toOrderInput(v: OrderFormValues, t: (k: string) => string): { input?: OrderInput; errors: OrderErrors } {
  const errors: OrderErrors = {};
  if (!v.name.trim()) errors.name = t('orders.form.required');
  if (!v.title.trim()) errors.title = t('orders.form.required');
  const phone = tenDigits(v.phone);
  if (v.phone.trim() && !/^[6-9]\d{9}$/.test(phone)) errors.phone = t('orders.form.badPhone');
  const due = v.due.trim() ? fromDisplay(v.due) : null;
  if (v.due.trim() && !due) errors.due = t('orders.form.badDate');
  const total = money(v.total);
  const advance = money(v.advance);
  if (total && !isMoney(total)) errors.total = t('orders.form.badAmount');
  if (advance && !isMoney(advance)) errors.advance = t('orders.form.badAmount');
  if (!errors.total && !errors.advance && total && advance && Number(advance) > Number(total)) errors.advance = t('orders.form.advanceTooBig');
  if (Object.keys(errors).length) return { errors };

  const measurements: Record<string, string> = {};
  for (const m of v.measures) if (m.key.trim() && m.value.trim()) measurements[m.key.trim()] = m.value.trim();
  const opt = (s: string) => s.trim() || null;
  return {
    errors,
    input: {
      type: v.type,
      customer: { ...(v.customerId ? { id: v.customerId } : {}), name: v.name.trim(), phone: phone || null, address: opt(v.address) },
      title: v.title.trim(),
      due_date: due,
      total: total ? Number(total) : null,
      colour: opt(v.colour),
      notes: opt(v.notes),
      ...(v.type === 'tailoring'
        ? { measurements: Object.keys(measurements).length ? measurements : null, measure_unit: v.unit }
        : { items: v.items.filter((i) => i.qty > 0) }),
      advance: advance ? Number(advance) : null,
    },
  };
}

export const measureLabel = (key: string, t: (k: string) => string) =>
  (DEFAULT_MEASURES as readonly string[]).includes(key) ? t(`orders.measure.${key}`) : key;

export function OrderForm({
  values,
  onChange,
  errors,
  isNew,
}: {
  values: OrderFormValues;
  onChange: (v: OrderFormValues) => void;
  errors: OrderErrors;
  isNew: boolean;
}) {
  const { t, i18n } = useTranslation();
  const set = <K extends keyof OrderFormValues>(k: K, val: OrderFormValues[K]) => onChange({ ...values, [k]: val });
  const [lookup, setLookup] = useState('');
  const matches = useCustomers(lookup).data ?? [];
  const chips = values.type === 'tailoring' ? TAILORING_CHIPS : PRINTING_CHIPS;
  const total = Number(money(values.total)) || 0;
  const advance = Number(money(values.advance)) || 0;
  const pieces = values.items.reduce((n, i) => n + i.qty, 0);
  const [newMeasure, setNewMeasure] = useState('');
  const [customSize, setCustomSize] = useState('');
  const font = { fontFamily: fontFamily(i18n.language, 600) };

  const addSize = (raw: string) => {
    const label = raw.trim().toUpperCase().replace(/^XXL$/, '2XL').replace(/^XXXL$/, '3XL');
    if (!label || values.items.some((i) => i.size_label === label)) return;
    set('items', [...values.items, { size_label: label, qty: 0 }]);
  };

  return (
    <View style={{ gap: 16 }}>
      {isNew ? (
        <View style={styles.segment} accessibilityRole="radiogroup" accessibilityLabel={t('orders.form.type')}>
          {(['tailoring', 'printing'] as const).map((k) => {
            const on = values.type === k;
            return (
              <Pressable
                key={k}
                accessibilityRole="radio"
                accessibilityState={{ checked: on }}
                onPress={() => set('type', k)}
                style={[styles.segBtn, on && { backgroundColor: colors.orders }]}>
                <Txt weight={700} style={{ fontSize: 15, color: on ? '#fff' : colors.ink }}>
                  {t(`orders.${k}`)}
                </Txt>
              </Pressable>
            );
          })}
        </View>
      ) : null}

      {/* Customer */}
      <View style={styles.card}>
        <Txt weight={700} style={styles.cardTitle} accessibilityRole="header">
          {t('orders.form.customer')}
        </Txt>
        <Field
          label={t('orders.form.name')}
          value={values.name}
          onChangeText={(v) => {
            onChange({ ...values, name: v, customerId: null });
            setLookup(v);
          }}
          error={errors.name}
          maxLength={80}
          autoCapitalize="words"
        />
        <View style={styles.row}>
          <Txt weight={600} style={styles.prefix}>
            +91
          </Txt>
          <View style={styles.grow}>
            <Field
              label={t('orders.form.phone')}
              value={values.phone}
              onChangeText={(v) => {
                const clean = v.replace(/[^\d +-]/g, '').slice(0, 16);
                onChange({ ...values, phone: clean, customerId: null });
                if (clean.replace(/\D/g, '').length >= 3) setLookup(clean.replace(/\D/g, ''));
              }}
              keyboardType="phone-pad"
              hint={t('orders.form.phoneHint')}
              error={errors.phone}
            />
          </View>
        </View>
        {matches.length && !values.customerId ? (
          <View style={{ gap: 6 }}>
            <Txt weight={600} style={styles.muted}>
              {t('orders.form.matches')}
            </Txt>
            {matches.slice(0, 5).map((c) => (
              <Pressable
                key={c.id}
                accessibilityRole="button"
                accessibilityLabel={t('orders.form.pickCustomer', { name: c.name })}
                onPress={() => {
                  onChange({ ...values, customerId: c.id, name: c.name, phone: c.phone ?? '', address: c.address ?? values.address });
                  setLookup('');
                }}
                style={styles.match}>
                <Txt weight={700} style={{ fontSize: 15, flexShrink: 1 }} numberOfLines={1}>
                  {c.name}
                </Txt>
                <Txt style={[styles.muted, { flexShrink: 0 }]}>{showPhone(c.phone)}</Txt>
              </Pressable>
            ))}
          </View>
        ) : null}
        <Field label={t('orders.form.address')} value={values.address} onChangeText={(v) => set('address', v)} maxLength={200} multiline />
      </View>

      {/* Order */}
      <View style={styles.card}>
        <Txt weight={700} style={styles.cardTitle} accessibilityRole="header">
          {t('orders.form.order')}
        </Txt>
        <Field label={t('orders.form.what')} value={values.title} onChangeText={(v) => set('title', v)} error={errors.title} maxLength={120} />
        <View style={styles.wrap}>
          {chips.map((c) => {
            const label = t(`orders.chips.${c}`);
            const on = values.title === label;
            return (
              <Pressable key={c} accessibilityRole="button" onPress={() => set('title', label)} style={[styles.chip, on && styles.chipOn]}>
                <Txt weight={600} style={{ fontSize: 14, color: on ? '#fff' : colors.ink }}>
                  {label}
                </Txt>
              </Pressable>
            );
          })}
        </View>
        <Field label={t('orders.form.colour')} value={values.colour} onChangeText={(v) => set('colour', v)} maxLength={120} />
        <Field
          label={t('orders.form.due')}
          value={values.due}
          onChangeText={(v) => set('due', v.replace(/[^\d/.-]/g, '').slice(0, 10))}
          placeholder={t('orders.form.dueHint')}
          keyboardType="numbers-and-punctuation"
          error={errors.due}
        />
        <View style={styles.wrap}>
          {([['today', 0], ['days3', 3], ['week1', 7], ['week2', 14]] as const).map(([k, n]) => {
            const value = toDisplay(addDays(n));
            const on = values.due === value;
            return (
              <Pressable key={k} accessibilityRole="button" onPress={() => set('due', value)} style={[styles.chip, on && styles.chipOn]}>
                <Txt weight={600} style={{ fontSize: 14, color: on ? '#fff' : colors.ink }}>
                  {t(`orders.form.${k}`)}
                </Txt>
              </Pressable>
            );
          })}
        </View>
        <Field label={t('orders.form.notes')} value={values.notes} onChangeText={(v) => set('notes', v)} maxLength={1000} multiline />
      </View>

      {/* Measurements (tailoring) or pieces by size (printing) */}
      {values.type === 'tailoring' ? (
        <View style={styles.card}>
          <View style={styles.head}>
            <Txt weight={700} style={styles.cardTitle} accessibilityRole="header">
              {t('orders.form.measurements')}
            </Txt>
            <View style={styles.unit} accessibilityRole="radiogroup">
              {(['in', 'cm'] as const).map((u) => {
                const on = values.unit === u;
                return (
                  <Pressable
                    key={u}
                    accessibilityRole="radio"
                    accessibilityState={{ checked: on }}
                    onPress={() => set('unit', u)}
                    style={[styles.unitBtn, on && { backgroundColor: colors.ink }]}>
                    <Txt weight={700} style={{ fontSize: 13, color: on ? '#fff' : colors.ink }}>
                      {t(u === 'in' ? 'orders.form.inches' : 'orders.form.cm')}
                    </Txt>
                  </Pressable>
                );
              })}
            </View>
          </View>
          <View style={styles.measureGrid}>
            {values.measures.map((m, i) => (
              <View key={`${m.key}-${i}`} style={styles.measure}>
                <Txt weight={600} style={styles.muted} numberOfLines={1}>
                  {measureLabel(m.key, t)}
                </Txt>
                <TextInput
                  value={m.value}
                  onChangeText={(v) =>
                    set('measures', values.measures.map((x, j) => (j === i ? { ...x, value: v.replace(/[^\d.]/g, '').slice(0, 6) } : x)))
                  }
                  keyboardType="decimal-pad"
                  accessibilityLabel={measureLabel(m.key, t)}
                  style={[styles.measureInput, font]}
                />
              </View>
            ))}
          </View>
          <View style={styles.row}>
            <TextInput
              value={newMeasure}
              onChangeText={setNewMeasure}
              placeholder={t('orders.form.measurementName')}
              placeholderTextColor="#9A958B"
              accessibilityLabel={t('orders.form.measurementName')}
              maxLength={30}
              style={[styles.smallInput, font, styles.grow]}
            />
            <Pressable
              accessibilityRole="button"
              disabled={!newMeasure.trim()}
              onPress={() => {
                set('measures', [...values.measures, { key: newMeasure.trim(), value: '' }]);
                setNewMeasure('');
              }}
              style={[styles.addBtn, !newMeasure.trim() && { opacity: 0.5 }]}>
              <PlusIcon size={18} color={colors.orders} />
              <Txt weight={700} style={{ fontSize: 14, color: colors.orders }}>
                {t('orders.form.addMeasurement')}
              </Txt>
            </Pressable>
          </View>
        </View>
      ) : (
        <View style={styles.card}>
          <View style={styles.head}>
            <Txt weight={700} style={styles.cardTitle} accessibilityRole="header">
              {t('orders.form.piecesBySize')}
            </Txt>
            {pieces ? <Txt style={styles.muted}>{t('orders.form.totalPieces', { count: pieces })}</Txt> : null}
          </View>
          {values.items.length ? (
            <View style={styles.wrap}>
              {values.items.map((it) => (
                <View key={it.size_label} style={styles.sizeCell}>
                  <Txt weight={700} style={{ fontSize: 13, color: colors.muted }}>
                    {it.size_label}
                  </Txt>
                  <TextInput
                    value={String(it.qty)}
                    onChangeText={(v) =>
                      set(
                        'items',
                        values.items.map((x) => (x.size_label === it.size_label ? { ...x, qty: Math.min(Number(v.replace(/\D/g, '') || 0), 99999) } : x)),
                      )
                    }
                    keyboardType="number-pad"
                    selectTextOnFocus
                    accessibilityLabel={t('orders.form.qtyFor', { size: it.size_label })}
                    style={[styles.qty, font]}
                  />
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={t('orders.form.removeSize', { size: it.size_label })}
                    onPress={() => set('items', values.items.filter((x) => x.size_label !== it.size_label))}
                    style={styles.iconBtn}>
                    <CloseIcon size={14} />
                  </Pressable>
                </View>
              ))}
            </View>
          ) : null}
          <View style={styles.wrap}>
            {PRINT_SIZES.filter((s) => !values.items.some((i) => i.size_label === s)).map((s) => (
              <Pressable key={s} accessibilityRole="button" accessibilityLabel={t('orders.form.addSize', { size: s })} onPress={() => addSize(s)} style={styles.chip}>
                <Txt weight={600} style={{ fontSize: 14 }}>
                  + {s}
                </Txt>
              </Pressable>
            ))}
          </View>
          <View style={styles.row}>
            <TextInput
              value={customSize}
              onChangeText={setCustomSize}
              placeholder={t('orders.form.otherSize')}
              placeholderTextColor="#9A958B"
              accessibilityLabel={t('orders.form.otherSize')}
              autoCapitalize="characters"
              maxLength={12}
              style={[styles.smallInput, font, styles.grow]}
            />
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={t('orders.form.addSize', { size: customSize })}
              disabled={!customSize.trim()}
              onPress={() => {
                addSize(customSize);
                setCustomSize('');
              }}
              style={[styles.addBtn, { minWidth: 48, justifyContent: 'center' }, !customSize.trim() && { opacity: 0.5 }]}>
              <PlusIcon size={18} color={colors.orders} />
            </Pressable>
          </View>
        </View>
      )}

      {/* Money */}
      <View style={styles.card}>
        <Txt weight={700} style={styles.cardTitle} accessibilityRole="header">
          {t('orders.form.money')}
        </Txt>
        <View style={styles.row}>
          <View style={styles.grow}>
            <Field label={t('orders.form.total')} value={values.total} onChangeText={(v) => set('total', v)} keyboardType="decimal-pad" error={errors.total} maxLength={12} />
          </View>
          {isNew ? (
            <View style={styles.grow}>
              <Field
                label={t('orders.form.advance')}
                value={values.advance}
                onChangeText={(v) => set('advance', v)}
                keyboardType="decimal-pad"
                error={errors.advance}
                maxLength={12}
              />
            </View>
          ) : null}
        </View>
        {isNew && total > 0 ? (
          <Txt weight={700} style={{ fontSize: 15, color: total - advance > 0 ? colors.danger : colors.ok }} accessibilityLiveRegion="polite">
            {t('orders.form.balance', { amount: rupees(Math.max(total - advance, 0)) })}
          </Txt>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  segment: { flexDirection: 'row', backgroundColor: colors.chip, borderRadius: 14, padding: 4, gap: 4 },
  segBtn: { flex: 1, minHeight: 46, borderRadius: 11, alignItems: 'center', justifyContent: 'center' },
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 18, padding: 14, gap: 12 },
  cardTitle: { fontSize: 17 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  muted: { fontSize: 13, color: colors.muted },
  row: { flexDirection: 'row', alignItems: 'flex-end', gap: 10, width: '100%' },
  grow: { flex: 1, minWidth: 0 },
  prefix: { fontSize: 16, color: colors.muted, paddingBottom: 34 },
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    minHeight: 44,
    paddingHorizontal: 14,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
    justifyContent: 'center',
  },
  chipOn: { backgroundColor: colors.orders, borderColor: colors.orders },
  match: {
    minHeight: 48,
    borderRadius: 12,
    backgroundColor: '#EEF4FB',
    paddingHorizontal: 12,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  unit: { flexDirection: 'row', backgroundColor: colors.chip, borderRadius: 999, padding: 2, gap: 2 },
  unitBtn: { minHeight: 40, paddingHorizontal: 14, borderRadius: 999, justifyContent: 'center' },
  measureGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  measure: { width: '31.5%', backgroundColor: colors.ground, borderRadius: 10, padding: 8, gap: 4 },
  measureInput: {
    minHeight: 44,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    backgroundColor: '#fff',
    paddingHorizontal: 8,
    fontSize: 17,
    color: colors.ink,
    width: '100%',
    minWidth: 0,
  },
  smallInput: {
    minHeight: 46,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingHorizontal: 12,
    fontSize: 15,
    backgroundColor: '#fff',
    color: colors.ink,
  },
  addBtn: {
    minHeight: 46,
    paddingHorizontal: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.orders,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    flexShrink: 0,
  },
  sizeCell: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingLeft: 12, paddingRight: 4, borderRadius: 12, backgroundColor: colors.ground },
  qty: {
    width: 60,
    minHeight: 44,
    textAlign: 'center',
    fontSize: 18,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    backgroundColor: '#fff',
    color: colors.ink,
  },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
