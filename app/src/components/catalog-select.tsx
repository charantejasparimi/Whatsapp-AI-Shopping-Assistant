import { useState } from 'react';
import { ActivityIndicator, Modal, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { stockOptionName, useCreateStockOption, type StockOption } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

import { Txt } from './txt';

type Props = {
  label: string;
  options: StockOption[];
  selectedLabel?: string;
  selectedId?: number | null;
  onSelect: (option: StockOption | null) => void;
  onOther?: () => void;
  createKind?: 'category' | 'fabric';
  audienceId?: number | null;
  check?: boolean;
  /** Text of the first row (choose nothing). Filters pass e.g. "All brands". */
  noneLabel?: string;
};

// A searchable sheet gives long lists a generous touch target on phones and web.
export function CatalogSelect({ label, options, selectedLabel, selectedId, onSelect, onOther, createKind, audienceId, check, noneLabel }: Props) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const create = useCreateStockOption();
  const selected = options.find((option) => option.id === selectedId);
  const chosenLabel = selectedLabel ?? (selected ? stockOptionName(selected, i18n.language) : undefined);
  const filtered = options.filter((o) => `${o.name_en} ${o.name_te ?? ''}`.toLowerCase().includes(search.trim().toLowerCase()));
  const close = () => { if (!create.isPending) setOpen(false); };
  const choose = (option: StockOption | null) => { onSelect(option); setOpen(false); };
  const add = async () => {
    if (!createKind || !search.trim()) return;
    try {
      const option = await create.mutateAsync({ kind: createKind, name_en: search.trim(), audience_id: createKind === 'category' ? audienceId ?? null : null });
      choose(option);
    } catch { /* The sheet shows the error and keeps the entered name. */ }
  };
  return (
    <View style={{ gap: 6, flexGrow: 1, minWidth: 0 }}>
      <View style={styles.row}>
        <Txt weight={700} style={{ fontSize: 13, flex: 1 }}>{label}</Txt>
        {check ? <Txt weight={700} style={styles.check}>{t('stock.check')}</Txt> : null}
      </View>
      <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityValue={{ text: chosenLabel ?? t('catalog.choose') }}
        onPress={() => { setSearch(''); create.reset(); setOpen(true); }} style={[styles.trigger, check && { backgroundColor: '#FFF3C4', borderColor: '#E0B800' }]}>
        <Txt style={{ flex: 1, color: chosenLabel ? colors.ink : colors.muted }} numberOfLines={2}>{chosenLabel || t('catalog.choose')}</Txt>
        <Txt style={{ color: colors.muted }}>⌄</Txt>
      </Pressable>
      <Modal visible={open} transparent animationType="slide" onRequestClose={close}>
        <Pressable style={styles.backdrop} onPress={close} accessibilityLabel={t('common.close')} />
        <SafeAreaView edges={['bottom']} style={styles.sheet}>
          <View style={[styles.row, { justifyContent: 'space-between' }]}>
            <Txt weight={700} style={{ fontSize: 19, flex: 1 }} accessibilityRole="header">{label}</Txt>
            <Pressable accessibilityRole="button" onPress={close} disabled={create.isPending} style={styles.close}>
              <Txt weight={700} style={{ color: colors.stock }}>{t('common.close')}</Txt>
            </Pressable>
          </View>
          <TextInput value={search} onChangeText={(v) => { setSearch(v); create.reset(); }} placeholder={t('catalog.searchOrAdd')}
            placeholderTextColor={colors.muted} accessibilityLabel={t('catalog.searchOrAdd')} maxLength={80}
            editable={!create.isPending} style={[styles.search, { fontFamily: fontFamily(i18n.language, 400) }]} />
          <ScrollView style={{ maxHeight: 300 }} contentContainerStyle={{ gap: 6 }} keyboardShouldPersistTaps="handled">
            <Pressable accessibilityRole="button" disabled={create.isPending} onPress={() => choose(null)} style={styles.option}>
              <Txt style={{ color: colors.muted }}>{noneLabel ?? t('catalog.notSet')}</Txt>
            </Pressable>
            {filtered.map((option) => <Pressable key={option.id} accessibilityRole="button" accessibilityState={{ selected: selectedId === option.id }}
              disabled={create.isPending} onPress={() => choose(option)} style={[styles.option, selectedId === option.id && styles.selected]}>
              <Txt weight={selectedId === option.id ? 700 : 500}>{stockOptionName(option, i18n.language)}</Txt>
            </Pressable>)}
            {!filtered.length ? <Txt style={{ color: colors.muted, padding: 12 }}>{t('catalog.noMatches')}</Txt> : null}
            {onOther ? <Pressable accessibilityRole="button" disabled={create.isPending} onPress={() => { onOther(); setOpen(false); }} style={styles.option}>
              <Txt weight={700} style={{ color: colors.stock }}>{t('catalog.other')}</Txt>
            </Pressable> : null}
          </ScrollView>
          {createKind ? <View style={{ gap: 6 }}>
            <Pressable accessibilityRole="button" disabled={!search.trim() || create.isPending || options.some((o) => o.name_en.toLowerCase() === search.trim().toLowerCase())}
              onPress={() => void add()} style={[styles.add, (!search.trim() || create.isPending) && { opacity: 0.5 }]}>
              {create.isPending ? <ActivityIndicator color="#fff" /> : null}
              <Txt weight={700} style={{ color: '#fff', flexShrink: 1 }}>{search.trim() ? t('catalog.addNamed', { name: search.trim() }) : t('catalog.addNew')}</Txt>
            </Pressable>
            <Txt style={{ color: colors.muted, fontSize: 12 }}>{t('catalog.savedForNextTime')}</Txt>
            {create.isError ? <Txt accessibilityRole="alert" style={{ color: colors.danger, fontSize: 13 }}>{t('catalog.addFailed')}</Txt> : null}
          </View> : null}
        </SafeAreaView>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  trigger: { minHeight: 50, borderWidth: 1, borderColor: colors.border, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 10, flexDirection: 'row', gap: 8, alignItems: 'center', backgroundColor: '#fff' },
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { maxHeight: '85%', backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 20, gap: 12 },
  close: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 8 },
  search: { minHeight: 50, borderWidth: 1, borderColor: colors.border, borderRadius: 12, paddingHorizontal: 14, fontSize: 16, color: colors.ink, backgroundColor: '#fff' },
  option: { minHeight: 48, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 12, backgroundColor: '#fff', justifyContent: 'center' },
  selected: { backgroundColor: colors.stockTint, borderWidth: 1, borderColor: colors.stock },
  add: { minHeight: 50, backgroundColor: colors.stock, borderRadius: 12, padding: 12, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8 },
  check: { fontSize: 11, color: '#5C4400', backgroundColor: '#FFE38A', paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, overflow: 'hidden' },
});
