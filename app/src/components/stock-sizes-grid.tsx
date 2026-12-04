import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { colors, fontFamily } from '@/theme';

import { CloseIcon, PlusIcon } from './icons-extra';
import { Txt } from './txt';

export type GridRow = {
  key: string;
  name: string;
  hex: string;
  untagged: boolean;
  photoCount: number;
  // Only groups the owner added without photos can be removed here; photo groups follow the photos.
  removable: boolean;
};
export type GridSizes = Record<string, { label: string; qty: number }[]>;

const QUICK = ['S', 'M', 'L', 'XL', '2XL', '3XL'];
// Pants are sold by waist size, not S/M/L.
const WAIST = ['28', '30', '32', '34', '36', '38', '40'];
const WAIST_CATEGORY = /trouser|pant|jean|track|cargo|chino|short|ప్యాంట్|ట్రాక్|జీన్స్|షార్ట్/i;

/** The quick size buttons for a clothing type: waist numbers for trousers, jeans, tracks and shorts. */
export function quickSizesFor(categoryName: string | null | undefined): string[] {
  return categoryName && WAIST_CATEGORY.test(categoryName) ? WAIST : QUICK;
}
const LETTERS = ['XXS', 'XS', 'S', 'M', 'L', 'XL', '2XL', '3XL', '4XL', '5XL', '6XL'];

// Same rules as the server: "xxl" = "2XL", letters in wearing order, then waist numbers.
export function normSize(raw: string): string {
  const s = raw.trim().toUpperCase().replace(/\s+/g, ' ');
  const m = /^(X{2,6})L$/.exec(s);
  return m ? `${m[1].length}XL` : s;
}
export function sizeSort(label: string): number {
  const i = LETTERS.indexOf(label);
  if (i >= 0) return i;
  if (/^\d+$/.test(label)) return 100 + Number(label);
  return 1000;
}

// Colour × size table. Size labels are chosen once for every colour; quantities are typed per colour
// and are never copied from one colour to another.
export function StockSizesGrid({
  rows,
  sizes,
  onSetQty,
  onAddLabel,
  onRemoveLabel,
  onRemoveRow,
  quick = QUICK,
}: {
  quick?: string[];
  rows: GridRow[];
  sizes: GridSizes;
  onSetQty: (key: string, label: string, qty: number) => void;
  onAddLabel: (label: string) => void;
  onRemoveLabel: (label: string) => void;
  onRemoveRow: (key: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const [custom, setCustom] = useState('');
  const labels = [...new Set(rows.flatMap((r) => (sizes[r.key] ?? []).map((s) => s.label)))].sort(
    (a, b) => sizeSort(a) - sizeSort(b) || a.localeCompare(b),
  );
  const qtyOf = (key: string, label: string) => sizes[key]?.find((s) => s.label === label)?.qty;
  const addCustom = () => {
    const l = normSize(custom);
    if (l) onAddLabel(l);
    setCustom('');
  };
  const font = { fontFamily: fontFamily(i18n.language, 700) };

  return (
    <View style={{ gap: 12 }}>
      <View style={{ gap: 8 }}>
        <Txt weight={700} style={{ fontSize: 14 }}>
          {t('newItem.sizesQuick')}
        </Txt>
        <View style={styles.chips}>
          {quick.filter((l) => !labels.includes(l)).map((l) => (
            <Pressable
              key={l}
              accessibilityRole="button"
              accessibilityLabel={t('newItem.addSizeAll', { size: l })}
              onPress={() => onAddLabel(l)}
              style={styles.chip}>
              <Txt weight={600} style={{ fontSize: 14 }}>
                + {l}
              </Txt>
            </Pressable>
          ))}
        </View>
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <TextInput
            value={custom}
            onChangeText={setCustom}
            placeholder={t('newItem.customSize')}
            placeholderTextColor="#9A958B"
            accessibilityLabel={t('newItem.customSize')}
            autoCapitalize="characters"
            maxLength={12}
            onSubmitEditing={addCustom}
            style={[styles.customInput, { fontFamily: fontFamily(i18n.language, 600) }]}
          />
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={t('newItem.addSizeAll', { size: normSize(custom) || '…' })}
            disabled={!custom.trim()}
            onPress={addCustom}
            style={[styles.chip, styles.addBtn, !custom.trim() && { opacity: 0.5 }]}>
            <PlusIcon size={18} color={colors.stock} />
          </Pressable>
        </View>
      </View>

      {labels.length === 0 ? (
        <Txt style={styles.muted}>{t('newItem.sizesEmpty')}</Txt>
      ) : (
        <ScrollView horizontal showsHorizontalScrollIndicator contentContainerStyle={{ paddingBottom: 4 }}>
          <View style={styles.table}>
            <View style={styles.tr}>
              <View style={[styles.nameCell, styles.head]}>
                <Txt weight={700} style={styles.headText}>
                  {t('newItem.colourCol')}
                </Txt>
              </View>
              {labels.map((l) => (
                <View key={l} style={[styles.qtyCell, styles.head]}>
                  <Txt weight={700} style={styles.headText}>
                    {l}
                  </Txt>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={t('newItem.removeSize', { size: l })}
                    onPress={() => onRemoveLabel(l)}
                    hitSlop={6}
                    style={styles.colX}>
                    <CloseIcon size={12} />
                  </Pressable>
                </View>
              ))}
              <View style={[styles.totalCell, styles.head]}>
                <Txt weight={700} style={styles.headText}>
                  {t('newItem.totalCol')}
                </Txt>
              </View>
            </View>
            {rows.map((r) => {
              const total = (sizes[r.key] ?? []).reduce((n, s) => n + s.qty, 0);
              return (
                <View key={r.key} style={styles.tr}>
                  <View style={styles.nameCell}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                      <View style={[styles.dot, { backgroundColor: r.hex }, r.untagged && styles.noneDot]} />
                      <Txt weight={700} style={{ fontSize: 13, flexShrink: 1 }} numberOfLines={2}>
                        {r.name}
                      </Txt>
                    </View>
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
                      <Txt style={[styles.muted, { fontSize: 11, flexShrink: 1 }]} numberOfLines={1}>
                        {r.photoCount ? t('stock.photosCount', { count: r.photoCount }) : t('newItem.noPhotosNote')}
                      </Txt>
                      {r.removable ? (
                        <Pressable
                          accessibilityRole="button"
                          accessibilityLabel={t('newItem.removeColour', { colour: r.name })}
                          onPress={() => onRemoveRow(r.key)}
                          hitSlop={6}
                          style={styles.rowX}>
                          <CloseIcon size={12} />
                        </Pressable>
                      ) : null}
                    </View>
                  </View>
                  {labels.map((l) => {
                    const q = qtyOf(r.key, l);
                    return (
                      <View key={l} style={styles.qtyCell}>
                        <TextInput
                          value={q === undefined ? '' : String(q)}
                          placeholder="–"
                          placeholderTextColor="#B5AFA3"
                          onChangeText={(v) => onSetQty(r.key, l, Math.min(Number(v.replace(/\D/g, '') || 0), 99999))}
                          keyboardType="number-pad"
                          selectTextOnFocus
                          accessibilityLabel={t('newItem.qtyFor', { colour: r.name, size: l })}
                          style={[styles.qtyInput, font]}
                        />
                      </View>
                    );
                  })}
                  <View style={styles.totalCell}>
                    <Txt weight={700} style={{ fontSize: 14 }}>
                      {total}
                    </Txt>
                  </View>
                </View>
              );
            })}
          </View>
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.muted },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  chip: {
    minHeight: 44,
    minWidth: 52,
    paddingHorizontal: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
    justifyContent: 'center',
    alignItems: 'center',
  },
  addBtn: { minWidth: 48, borderStyle: 'dashed', borderColor: colors.stock },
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
  table: { borderWidth: 1, borderColor: colors.line, borderRadius: 12, overflow: 'hidden', backgroundColor: '#fff' },
  tr: { flexDirection: 'row', borderBottomWidth: 1, borderBottomColor: colors.line },
  head: { backgroundColor: colors.ground, minHeight: 40 },
  headText: { fontSize: 13, color: colors.muted },
  nameCell: { width: 112, paddingHorizontal: 8, paddingVertical: 6, justifyContent: 'center', gap: 2 },
  qtyCell: { width: 64, alignItems: 'center', justifyContent: 'center', paddingVertical: 6, borderLeftWidth: 1, borderLeftColor: colors.line, flexDirection: 'row', gap: 2 },
  totalCell: { width: 56, alignItems: 'center', justifyContent: 'center', borderLeftWidth: 1, borderLeftColor: colors.line },
  qtyInput: {
    width: 52,
    minHeight: 44,
    textAlign: 'center',
    fontSize: 17,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    backgroundColor: '#fff',
    color: colors.ink,
  },
  colX: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center' },
  rowX: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center' },
  dot: { width: 14, height: 14, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(0,0,0,0.2)' },
  noneDot: { borderStyle: 'dashed', borderColor: colors.muted, borderWidth: 1.5 },
});
