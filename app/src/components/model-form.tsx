import { useRef, useState, type ComponentRef } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { translate } from '@/lib/ai';
import { colourName, SIZE_PRESETS, stockOptionName, useBrands, usePalette, useStockOptions, type ModelFields, type NewColour } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

import { CatalogSelect } from './catalog-select';
import { Field } from './field';
import { CloseIcon, PlusIcon } from './icons-extra';
import { PalettePicker } from './palette-picker';
import { Txt } from './txt';

export type FormValues = {
  brand: string;
  audience_id: number | null;
  category_id: number | null;
  code: string;
  title_en: string;
  title_te: string;
  fabric: string;
  price: string;
  low_stock_threshold: string;
};

export const emptyForm: FormValues = {
  brand: '',
  audience_id: null,
  category_id: null,
  code: '',
  title_en: '',
  title_te: '',
  fabric: '',
  price: '',
  low_stock_threshold: '2',
};

type Errors = Partial<Record<keyof FormValues, string>>;

// Check the form and turn it into what the API takes. Returns errors keyed by field.
export function toFields(v: FormValues, t: (k: string) => string): { fields?: ModelFields; errors: Errors } {
  const errors: Errors = {};
  if (!v.title_en.trim()) errors.title_en = t('stock.form.required');
  const price = v.price.replace(/[₹,\s]/g, '');
  if (price && !/^\d+(\.\d{1,2})?$/.test(price)) errors.price = t('stock.form.badPrice');
  if (!/^\d{1,4}$/.test(v.low_stock_threshold.trim())) errors.low_stock_threshold = t('stock.form.badNumber');
  if (Object.keys(errors).length) return { errors };
  const opt = (s: string) => s.trim() || null;
  return {
    errors,
    fields: {
      brand: opt(v.brand),
      audience_id: v.audience_id,
      category_id: v.category_id,
      code: opt(v.code),
      title_en: v.title_en.trim(),
      title_te: opt(v.title_te),
      fabric: opt(v.fabric),
      price: price || null,
      low_stock_threshold: Number(v.low_stock_threshold.trim()),
    },
  };
}

export type Checks = ReadonlySet<keyof FormValues>;

// `checks` are fields the AI filled in; editing a field clears its mark through onChange's second argument.
export function ModelFieldsForm({
  values,
  errors,
  onChange,
  checks = new Set(),
  onTranslated,
}: {
  values: FormValues;
  errors: Errors;
  onChange: (v: FormValues, edited?: keyof FormValues) => void;
  checks?: Checks;
  onTranslated?: (field: keyof FormValues) => void;
}) {
  const { t, i18n } = useTranslation();
  const brands = useBrands();
  const options = useStockOptions();
  const allOptions = options.data ?? [];
  const audiences = allOptions.filter((o) => o.kind === 'audience' && (o.active || o.id === values.audience_id));
  const categories = allOptions.filter((o) => o.kind === 'category' && o.active && (o.audience_id == null || o.audience_id === values.audience_id));
  const fabrics = allOptions.filter((o) => o.kind === 'fabric' && o.active);
  const category = allOptions.find((o) => o.id === values.category_id);
  const fabric = allOptions.find((o) => o.kind === 'fabric' && o.name_en.toLowerCase() === values.fabric.trim().toLowerCase());
  const [customFabric, setCustomFabric] = useState(false);
  const showCustomFabric = customFabric || (!!values.fabric && !fabric);
  const pickAudience = (audienceId: number | null) => {
    const incompatible = category && category.audience_id != null && category.audience_id !== audienceId;
    onChange({ ...values, audience_id: audienceId, category_id: incompatible ? null : values.category_id }, 'audience_id');
  };
  const set = (k: keyof FormValues) => (text: string) => onChange({ ...values, [k]: text }, k);
  const [translating, setTranslating] = useState(false);
  const [translateError, setTranslateError] = useState<string | null>(null);
  // Translate from whichever name is filled in; English wins when both are.
  const to: 'te' | 'en' = values.title_en.trim() ? 'te' : 'en';
  const source = to === 'te' ? values.title_en.trim() : values.title_te.trim();
  const doTranslate = async () => {
    setTranslating(true);
    setTranslateError(null);
    try {
      const { text } = await translate(source, to);
      onChange({ ...values, [to === 'te' ? 'title_te' : 'title_en']: text }, undefined);
      onTranslated?.(to === 'te' ? 'title_te' : 'title_en');
    } catch {
      setTranslateError(t('stock.translateFailed'));
    } finally {
      setTranslating(false);
    }
  };
  const known = (brands.data ?? []).filter(
    (b) => b.name_en.toLowerCase() !== values.brand.trim().toLowerCase() && b.name_en.toLowerCase().includes(values.brand.trim().toLowerCase()),
  );

  return (
    <View style={{ gap: 14 }}>
      <View style={styles.catalogCard}>
        <Txt weight={700} style={{ fontSize: 13 }}>{t('catalog.audience')}</Txt>
        <View style={styles.audienceRow}>
          {[null, ...audiences].map((option) => {
            const selected = values.audience_id === (option?.id ?? null);
            return <Pressable key={option?.id ?? 'none'} accessibilityRole="button" accessibilityState={{ selected }}
              onPress={() => pickAudience(option?.id ?? null)} style={[styles.audienceChip, selected && styles.audienceOn]}>
              <Txt weight={700} style={{ color: selected ? '#fff' : colors.stockDeep }}>{option ? stockOptionName(option, i18n.language) : t('catalog.notSet')}</Txt>
              {option && !option.active ? <Txt style={{ color: selected ? '#fff' : colors.muted, fontSize: 11 }}>{t('catalog.hiddenOption')}</Txt> : null}
            </Pressable>;
          })}
        </View>
        <CatalogSelect label={t('catalog.category')} options={categories} selectedId={values.category_id}
          selectedLabel={category ? stockOptionName(category, i18n.language) : undefined}
          createKind="category" audienceId={values.audience_id}
          onSelect={(option) => onChange({ ...values, category_id: option?.id ?? null,
            title_en: values.title_en.trim() ? values.title_en : option?.name_en ?? '',
            title_te: values.title_te.trim() ? values.title_te : option?.name_te ?? '',
          }, 'category_id')} />
        <Txt style={styles.hint}>{t('catalog.categoryHint')}</Txt>
        {options.isPending ? <ActivityIndicator color={colors.stock} size="small" /> : null}
        {options.isError ? <Pressable accessibilityRole="button" onPress={() => void options.refetch()} style={{ minHeight: 44, justifyContent: 'center' }}>
          <Txt style={{ color: colors.danger }}>{t('catalog.loadFailed')}</Txt>
        </Pressable> : null}
      </View>
      <View style={styles.pair}>
        <Field label={t('catalog.brandOptional')} value={values.brand} onChangeText={set('brand')} autoCapitalize="characters" error={errors.brand} maxLength={80} check={checks.has('brand')} />
        <View style={{ width: 130 }}>
          <Field label={t('catalog.codeOptional')} value={values.code} onChangeText={set('code')} autoCapitalize="characters" maxLength={40} check={checks.has('code')} />
        </View>
      </View>
      {known.length ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }} keyboardShouldPersistTaps="handled">
          {known.slice(0, 8).map((b) => (
            <Pressable key={b.id} accessibilityRole="button" onPress={() => onChange({ ...values, brand: b.name_en }, 'brand')} style={styles.suggest}>
              <Txt weight={600} style={{ fontSize: 14 }}>
                {b.name_en}
              </Txt>
            </Pressable>
          ))}
        </ScrollView>
      ) : null}
      <Txt style={styles.hint}>{t('catalog.brandCodeHint')}</Txt>

      <Field
        label={t('stock.form.titleEn')}
        hint={t('catalog.titleHint')}
        value={values.title_en}
        onChangeText={set('title_en')}
        error={errors.title_en}
        maxLength={120}
        check={checks.has('title_en')}
      />
      <View style={styles.translateRow}>
        <Pressable
          accessibilityRole="button"
          disabled={!source || translating}
          onPress={() => void doTranslate()}
          style={[styles.translate, (!source || translating) && { opacity: 0.5 }]}>
          {translating ? <ActivityIndicator size="small" color={colors.stockDeep} /> : null}
          <Txt weight={700} style={{ color: colors.stockDeep, fontSize: 14 }}>
            {translating ? t('stock.translating') : t('stock.translateTo', { lang: t(to === 'te' ? 'stock.telugu' : 'stock.english') })}
          </Txt>
        </Pressable>
        <Txt style={styles.hint}>{t('stock.bothWays')}</Txt>
      </View>
      {translateError ? (
        <Txt weight={600} style={{ fontSize: 13, color: colors.danger }} accessibilityLiveRegion="polite">
          {translateError}
        </Txt>
      ) : null}
      <Field
        label={t('stock.form.titleTe')}
        value={values.title_te}
        onChangeText={set('title_te')}
        hint={t('stock.form.titleTeHint')}
        maxLength={120}
        check={checks.has('title_te')}
      />

      <View style={styles.pair}>
        <CatalogSelect label={t('stock.form.fabric')} options={fabrics} selectedId={fabric?.id}
          selectedLabel={fabric ? stockOptionName(fabric, i18n.language) : showCustomFabric ? t('catalog.other') : undefined}
          check={checks.has('fabric')} createKind="fabric"
          onSelect={(option) => { setCustomFabric(false); set('fabric')(option?.name_en ?? ''); }}
          onOther={() => { setCustomFabric(true); set('fabric')(''); }} />
        <View style={{ width: 130 }}>
          <Field
            label={t('stock.form.price')}
            value={values.price}
            onChangeText={set('price')}
            keyboardType="decimal-pad"
            error={errors.price}
            maxLength={12}
            check={checks.has('price')}
          />
        </View>
      </View>
      {!errors.price ? <Txt style={[styles.hint, { marginTop: -8, textAlign: 'right' }]}>{t('stock.form.priceHint')}</Txt> : null}
      {showCustomFabric ? <Field label={t('catalog.fabricName')} value={values.fabric} onChangeText={set('fabric')}
        maxLength={80} placeholder={t('catalog.fabricPlaceholder')} hint={t('catalog.fabricCustomHint')} check={checks.has('fabric')} /> : null}

      <View style={{ width: 180 }}>
        <Field
          label={t('stock.form.lowAt')}
          value={values.low_stock_threshold}
          onChangeText={set('low_stock_threshold')}
          keyboardType="number-pad"
          error={errors.low_stock_threshold}
          maxLength={4}
        />
      </View>
      {!errors.low_stock_threshold ? <Txt style={[styles.hint, { marginTop: -8 }]}>{t('stock.form.lowAtHint')}</Txt> : null}
    </View>
  );
}

// Colours with their sizes and starting quantities, for a new model.
export function ColoursForm({ value, onChange }: { value: NewColour[]; onChange: (v: NewColour[]) => void }) {
  const { t, i18n } = useTranslation();
  const { data: palette = [] } = usePalette();
  const [picking, setPicking] = useState(false);
  const byKey = new Map(palette.map((p) => [p.key, p]));

  const update = (i: number, c: NewColour) => onChange(value.map((x, j) => (j === i ? c : x)));

  return (
    <View style={{ gap: 10 }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
        <Txt weight={700} style={{ fontSize: 16 }} accessibilityRole="header">
          {t('stock.form.colours')}
        </Txt>
        <Txt style={styles.hint}>{t('stock.form.photosLater')}</Txt>
      </View>

      {value.map((c, i) => {
        const p = byKey.get(c.key);
        const name = p ? colourName(p, i18n.language) : c.key;
        return (
          <View key={c.key} style={styles.colourCard}>
            <View style={styles.colourHead}>
              <View style={[styles.swatch, { backgroundColor: p?.hex ?? '#999' }]} />
              <Txt weight={700} style={{ flex: 1, fontSize: 15 }}>
                {name}
              </Txt>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={t('stock.form.removeColour', { colour: name })}
                onPress={() => onChange(value.filter((_, j) => j !== i))}
                style={styles.iconBtn}>
                <CloseIcon />
              </Pressable>
            </View>
            <SizesEditor colour={c} onChange={(next) => update(i, next)} />
          </View>
        );
      })}

      <Pressable accessibilityRole="button" onPress={() => setPicking(true)} style={styles.addColour}>
        <PlusIcon size={18} color={colors.stock} />
        <Txt weight={700} style={{ color: colors.stock, fontSize: 15 }}>
          {t('stock.addColour')}
        </Txt>
      </Pressable>

      <PalettePicker
        visible={picking}
        exclude={value.map((c) => c.key)}
        onClose={() => setPicking(false)}
        onPick={(p) => {
          setPicking(false);
          // A new colour starts with the same sizes as the previous one, at zero.
          const sizes = (value.at(-1)?.sizes ?? []).map((s) => ({ label: s.label, qty: 0 }));
          onChange([...value, { key: p.key, sizes }]);
        }}
      />
    </View>
  );
}

function SizesEditor({ colour, onChange }: { colour: NewColour; onChange: (c: NewColour) => void }) {
  const { t, i18n } = useTranslation();
  const [custom, setCustom] = useState('');
  const customRef = useRef<ComponentRef<typeof TextInput>>(null);
  const has = (l: string) => colour.sizes.some((s) => s.label === l);
  const norm = (l: string) => {
    const s = l.trim().toUpperCase().replace(/\s+/g, ' ');
    const m = /^(X{2,6})L$/.exec(s);
    return m ? `${m[1].length}XL` : s;
  };
  const add = (raw: string) => {
    const label = norm(raw);
    if (!label || has(label)) return;
    onChange({ ...colour, sizes: [...colour.sizes, { label, qty: 0 }] });
  };
  const setQty = (label: string, text: string) => {
    const qty = Math.min(Number(text.replace(/\D/g, '') || 0), 99999);
    onChange({ ...colour, sizes: colour.sizes.map((s) => (s.label === label ? { ...s, qty } : s)) });
  };

  return (
    <View style={{ gap: 10 }}>
      {colour.sizes.length ? (
        <View style={styles.sizeGrid}>
          {colour.sizes.map((s) => (
            <View key={s.label} style={styles.sizeCell}>
              <Txt weight={700} style={{ fontSize: 13, color: colors.muted }}>
                {s.label}
              </Txt>
              <TextInput
                value={String(s.qty)}
                onChangeText={(v) => setQty(s.label, v)}
                keyboardType="number-pad"
                selectTextOnFocus
                accessibilityLabel={`${t('stock.sizeLabel')} ${s.label}`}
                style={[styles.qtyInput, { fontFamily: fontFamily(i18n.language, 700) }]}
              />
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={t('stock.form.removeSize', { size: s.label })}
                onPress={() => onChange({ ...colour, sizes: colour.sizes.filter((x) => x.label !== s.label) })}
                style={styles.iconBtn}>
                <CloseIcon size={14} />
              </Pressable>
            </View>
          ))}
        </View>
      ) : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
        {SIZE_PRESETS.filter((l) => !has(l)).map((l) => (
          <Pressable key={l} accessibilityRole="button" accessibilityLabel={`${t('stock.addSize')} ${l}`} onPress={() => add(l)} style={styles.preset}>
            <Txt weight={600} style={{ fontSize: 14 }}>
              + {l}
            </Txt>
          </Pressable>
        ))}
      </View>
      <View style={{ flexDirection: 'row', gap: 8 }}>
        <TextInput
          ref={customRef}
          value={custom}
          onChangeText={setCustom}
          placeholder={t('stock.form.customSize')}
          placeholderTextColor="#9A958B"
          accessibilityLabel={t('stock.form.customSize')}
          autoCapitalize="characters"
          maxLength={12}
          onSubmitEditing={() => (add(custom), setCustom(''))}
          style={[styles.customInput, { fontFamily: fontFamily(i18n.language, 600) }]}
        />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={t('stock.addSize')}
          disabled={!custom.trim()}
          onPress={() => (add(custom), setCustom(''), customRef.current?.focus())}
          style={[styles.preset, { minWidth: 48, alignItems: 'center' }, !custom.trim() && { opacity: 0.5 }]}>
          <PlusIcon size={18} color={colors.stock} />
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  catalogCard: { backgroundColor: '#FFF8F0', borderRadius: 16, borderWidth: 1, borderColor: '#F1D6BE', padding: 14, gap: 10 },
  audienceRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  audienceChip: { minHeight: 46, paddingHorizontal: 18, paddingVertical: 10, borderWidth: 1, borderColor: '#E8C3A8', borderRadius: 999, backgroundColor: '#fff', justifyContent: 'center' },
  audienceOn: { backgroundColor: colors.stock, borderColor: colors.stock },
  pair: { flexDirection: 'row', gap: 12 },
  translateRow: { flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginTop: -4 },
  translate: {
    minHeight: 44,
    paddingHorizontal: 14,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.stock,
    backgroundColor: '#FBE9DB',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  hint: { fontSize: 12, color: colors.muted },
  suggest: { minHeight: 40, paddingHorizontal: 14, borderRadius: 999, backgroundColor: colors.chip, justifyContent: 'center' },
  colourCard: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 12, gap: 10 },
  colourHead: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  swatch: { width: 20, height: 20, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(0,0,0,0.2)' },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -8 },
  sizeGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  sizeCell: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingLeft: 12,
    paddingRight: 6,
    borderRadius: 12,
    backgroundColor: colors.ground,
  },
  qtyInput: {
    width: 56,
    minHeight: 44,
    textAlign: 'center',
    fontSize: 18,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    backgroundColor: '#fff',
    color: colors.ink,
  },
  preset: {
    minHeight: 44,
    paddingHorizontal: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
    justifyContent: 'center',
  },
  customInput: {
    flex: 1,
    minWidth: 0,
    minHeight: 44,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingHorizontal: 12,
    fontSize: 15,
    backgroundColor: '#fff',
    color: colors.ink,
  },
  addColour: {
    minHeight: 48,
    borderRadius: 14,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.muted,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
});
