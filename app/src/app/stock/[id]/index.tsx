import { useIsMutating } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ColourPhotos } from '@/components/colour-photos';
import { CheckIcon, PlusIcon } from '@/components/icons-extra';
import { PalettePicker } from '@/components/palette-picker';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { ApiError } from '@/lib/api';
import {
  colourName,
  stockOptionName,
  rupees,
  titleOf,
  useAddColour,
  useAddSize,
  useAdjust,
  useModel,
  type Colour,
  type Size,
} from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

export default function ModelDetail() {
  const { t, i18n } = useTranslation();
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const model = useModel(id);
  const [pickedKey, setPickedKey] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const saving = useIsMutating({ mutationKey: ['stock', 'adjust', id] }) > 0;
  const addColour = useAddColour(id);

  const m = model.data;
  if (!m) {
    return (
      <SafeAreaView style={styles.screen}>
        <TopBar backLabel={t('stock.title')} backTo="/stock" />
        <View style={styles.center}>
          {model.isError ? (
            <Txt style={styles.muted}>
              {model.error instanceof ApiError && model.error.status === 404 ? t('stock.notFound') : t('common.networkError')}
            </Txt>
          ) : (
            <ActivityIndicator color={colors.stock} />
          )}
        </View>
      </SafeAreaView>
    );
  }

  const lang = i18n.language;
  const selected = m.colours.find((c) => c.key === pickedKey) ?? m.colours[0];
  const meta = [m.brand?.name_en, m.code, m.fabric].filter(Boolean).join(' · ');

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView contentContainerStyle={styles.body}>
        <TopBar
          backLabel={t('stock.title')}
          backTo="/stock"
          right={
            <Pressable accessibilityRole="link" onPress={() => router.push(`/stock/${id}/edit`)} style={styles.edit}>
              <Txt weight={700} style={{ color: colors.stock, fontSize: 15 }}>
                {t('stock.edit')}
              </Txt>
            </Pressable>
          }
        />

        <View>
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {titleOf(m, lang)}
          </Txt>
          {m.audience || m.category ? <Txt weight={600} style={{ color: colors.stockDeep, marginTop: 6 }}>
            {[m.audience && stockOptionName(m.audience, lang), m.category && stockOptionName(m.category, lang)].filter(Boolean).join(' · ')}
          </Txt> : null}
          <Txt style={styles.meta}>
            {meta}
            {meta ? ' · ' : ''}
            <Txt weight={700} style={{ fontSize: 13 }}>
              {m.price != null ? rupees(m.price) : t('stock.marketPrice')}
            </Txt>
          </Txt>
        </View>

        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.colourRow}>
          {m.colours.map((c) => {
            const on = c.id === selected?.id;
            return (
              <Pressable
                key={c.id}
                accessibilityRole="button"
                accessibilityState={{ selected: on }}
                onPress={() => setPickedKey(c.key)}
                style={[styles.colourChip, on ? styles.colourChipOn : null]}>
                <View style={[styles.swatch, { backgroundColor: c.hex }, c.untagged && styles.noneSwatch]} />
                <View>
                  <Txt weight={600} style={{ fontSize: 14 }}>
                    {colourName(c, lang)}
                  </Txt>
                  <Txt weight={600} style={{ fontSize: 11, color: colors.muted }}>
                    {t('stock.photosCount', { count: c.photos.length })} · {t('stock.pcs', { count: c.pieces })}
                  </Txt>
                </View>
              </Pressable>
            );
          })}
          <Pressable accessibilityRole="button" onPress={() => setPicking(true)} style={styles.addChip}>
            <PlusIcon size={18} color={colors.stock} />
            <Txt weight={700} style={{ fontSize: 14, color: colors.stock }}>
              {t('stock.addColour')}
            </Txt>
          </Pressable>
        </ScrollView>

        {selected ? <ColourPhotos key={`photos-${selected.id}`} modelId={id} colour={selected} /> : null}

        {selected ? (
          <SizeGrid key={selected.id} modelId={id} colour={selected} onError={setNotice} />
        ) : (
          <Txt style={styles.muted}>{t('stock.noColours')}</Txt>
        )}

        {notice ? (
          <View style={styles.notice} accessibilityRole="alert">
            <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
              {notice}
            </Txt>
          </View>
        ) : null}
      </ScrollView>

      <View style={styles.status} accessibilityLiveRegion="polite">
        {saving ? (
          <>
            <ActivityIndicator size="small" color={colors.muted} />
            <Txt weight={600} style={{ fontSize: 13, color: colors.muted }}>
              {t('common.saving')}
            </Txt>
          </>
        ) : (
          <>
            <CheckIcon />
            <Txt weight={600} style={{ fontSize: 13, color: colors.ok }}>
              {t('common.saved')}
            </Txt>
          </>
        )}
      </View>

      <PalettePicker
        visible={picking}
        exclude={m.colours.filter((c) => !c.untagged).map((c) => c.key)}
        onClose={() => setPicking(false)}
        onPick={(c) => {
          setPicking(false);
          setNotice(null);
          addColour.mutate(
            { key: c.key, sizes: (selected?.sizes ?? []).map((s) => ({ label: s.label, qty: 0 })) },
            { onSuccess: () => setPickedKey(c.key), onError: () => setNotice(t('common.networkError')) },
          );
        }}
      />
    </SafeAreaView>
  );
}

function SizeGrid({ modelId, colour, onError }: { modelId: number; colour: Colour; onError: (msg: string | null) => void }) {
  const { t, i18n } = useTranslation();
  const adjust = useAdjust(modelId);
  const addSize = useAddSize(modelId);
  const [newSize, setNewSize] = useState('');

  const tap = (s: Size, delta: number) => {
    if (s.qty + delta < 0) return onError(t('stock.belowZero'));
    onError(null);
    adjust.mutate(
      { colourId: colour.id, label: s.label, delta },
      {
        onError: (e) => onError(e instanceof ApiError && e.status === 409 ? t('stock.belowZero') : t('common.networkError')),
      },
    );
  };

  const submitSize = () => {
    const label = newSize.trim();
    if (!label) return;
    addSize.mutate(
      { colourId: colour.id, label },
      {
        onSuccess: () => setNewSize(''),
        onError: (e) => onError(e instanceof ApiError && e.status === 409 ? e.message : t('common.networkError')),
      },
    );
  };

  return (
    <View style={{ gap: 10 }}>
      <Txt weight={700} style={{ fontSize: 16 }} accessibilityRole="header">
        {t('stock.piecesBySize', { colour: colourName(colour, i18n.language) })}
      </Txt>
      {colour.sizes.length === 0 ? <Txt style={styles.muted}>{t('stock.noSizes')}</Txt> : null}
      <View style={styles.grid}>
        {colour.sizes.map((s) => (
          <View key={s.label} style={[styles.tile, s.low ? styles.tileLow : null]}>
            <Txt weight={700} style={{ fontSize: 13, color: colors.muted }}>
              {s.label}
            </Txt>
            <Txt weight={700} style={{ fontSize: 28, lineHeight: 32, color: s.low ? '#7A4300' : colors.ink }}>
              {s.qty}
            </Txt>
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={t('stock.decrease', { size: s.label })}
                onPress={() => tap(s, -1)}
                style={({ pressed }) => [styles.minus, pressed && { backgroundColor: colors.chip }]}>
                <Txt weight={700} style={{ fontSize: 22, lineHeight: 24 }}>
                  −
                </Txt>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={t('stock.increase', { size: s.label })}
                onPress={() => tap(s, 1)}
                style={({ pressed }) => [styles.plus, pressed && { opacity: 0.85 }]}>
                <Txt weight={700} style={{ fontSize: 22, lineHeight: 24, color: '#fff' }}>
                  +
                </Txt>
              </Pressable>
            </View>
          </View>
        ))}
      </View>

      <View style={styles.addSize}>
        <TextInput
          value={newSize}
          onChangeText={setNewSize}
          placeholder={t('stock.sizeLabel')}
          placeholderTextColor="#9A958B"
          accessibilityLabel={t('stock.sizeLabel')}
          autoCapitalize="characters"
          maxLength={12}
          onSubmitEditing={submitSize}
          style={[styles.sizeInput, { fontFamily: fontFamily(i18n.language, 600) }]}
        />
        <Pressable
          accessibilityRole="button"
          disabled={!newSize.trim() || addSize.isPending}
          onPress={submitSize}
          style={[styles.addSizeBtn, (!newSize.trim() || addSize.isPending) && { opacity: 0.5 }]}>
          <PlusIcon size={18} color={colors.stock} />
          <Txt weight={700} style={{ color: colors.stock, fontSize: 14 }}>
            {t('stock.addSize')}
          </Txt>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 72, gap: 14, maxWidth: 560, width: '100%', alignSelf: 'center' },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 20 },
  muted: { color: colors.muted, fontSize: 14 },
  edit: { minHeight: 48, justifyContent: 'center', paddingLeft: 4 },
  title: { fontSize: 24, letterSpacing: -0.2 },
  meta: { fontSize: 13, color: colors.muted, marginTop: 4 },
  colourRow: { gap: 8, paddingBottom: 2 },
  colourChip: {
    minHeight: 48,
    paddingHorizontal: 14,
    borderRadius: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.border,
  },
  colourChipOn: { backgroundColor: '#FBE9DB', borderWidth: 2, borderColor: colors.stock },
  noneSwatch: { borderStyle: 'dashed', borderColor: colors.muted, borderWidth: 1.5 },
  swatch: { width: 18, height: 18, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(0,0,0,0.25)' },
  addChip: {
    minHeight: 48,
    paddingHorizontal: 14,
    borderRadius: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.stock,
  },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  tile: {
    width: '31.5%',
    minWidth: 104,
    flexGrow: 1,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 14,
    paddingVertical: 10,
    paddingHorizontal: 8,
    alignItems: 'center',
    gap: 6,
    backgroundColor: '#fff',
  },
  tileLow: { backgroundColor: '#FCEBCB' },
  minus: {
    width: 44,
    height: 44,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
    alignItems: 'center',
    justifyContent: 'center',
  },
  plus: { width: 44, height: 44, borderRadius: 999, backgroundColor: colors.stock, alignItems: 'center', justifyContent: 'center' },
  addSize: { flexDirection: 'row', gap: 8 },
  sizeInput: {
    flex: 1,
    minWidth: 0,
    minHeight: 48,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    paddingHorizontal: 14,
    fontSize: 16,
    backgroundColor: '#fff',
    color: colors.ink,
  },
  addSizeBtn: {
    minHeight: 48,
    paddingHorizontal: 14,
    borderRadius: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.stock,
  },
  notice: { backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 },
  status: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingVertical: 12,
    flexDirection: 'row',
    gap: 6,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.ground,
  },
});
