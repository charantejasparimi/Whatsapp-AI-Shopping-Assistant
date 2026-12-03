import { Image } from 'expo-image';
import type { ImagePickerAsset } from 'expo-image-picker';
import { router } from 'expo-router';
import { useRef, useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ChevronRight } from '@/components/icons';
import { CheckIcon, CloseIcon, PlusIcon } from '@/components/icons-extra';
import { emptyForm, ModelFieldsForm, SizesEditor, toFields, type FormValues } from '@/components/model-form';
import { PalettePicker } from '@/components/palette-picker';
import { PhotoSourceSheet } from '@/components/photo-source-sheet';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { ApiError } from '@/lib/api';
import { pickImages, uploadSource } from '@/lib/photos';
import { colourName, UNTAGGED, useCreateModel, usePalette, type NewColour, type PaletteColour } from '@/lib/stock';
import { colors } from '@/theme';

type Uploaded = { upload_id: number; thumb_upload_id: number; width: number; height: number };
type Draft = {
  id: string;
  asset: ImagePickerAsset;
  colourKey: string; // UNTAGGED.key = "No colour"
  status: 'uploading' | 'done' | 'failed';
  uploaded?: Uploaded;
};
type Sizes = NewColour['sizes'];

const MAX_PARALLEL = 2;
let nextId = 0;

// Add a product, photos first: upload photos, give them colours (or not), fill details,
// optionally sizes and pieces, then save everything in one go.
export default function NewModel() {
  const { t, i18n } = useTranslation();
  const insets = useSafeAreaInsets();
  const { data: palette = [] } = usePalette();
  const byKey = new Map<string, PaletteColour>([[UNTAGGED.key, UNTAGGED], ...palette.map((p) => [p.key, p] as const)]);
  const nameOf = (key: string) => {
    const p = byKey.get(key);
    return p ? colourName(p, i18n.language) : key;
  };

  const [photos, setPhotos] = useState<Draft[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [choosingSource, setChoosingSource] = useState(false);
  const [pickingColour, setPickingColour] = useState<'photos' | 'extra' | null>(null);
  const [extraKeys, setExtraKeys] = useState<string[]>([]);
  const [sizes, setSizes] = useState<Record<string, Sizes>>({});
  const [sizesOpen, setSizesOpen] = useState(false);
  const [values, setValues] = useState<FormValues>(emptyForm);
  const [checks, setChecks] = useState<Set<keyof FormValues>>(new Set());
  const [errors, setErrors] = useState<Partial<Record<keyof FormValues, string>>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const create = useCreateModel();

  // --- uploads: start as soon as photos are picked, two at a time -------------------------------
  const queue = useRef<Draft[]>([]);
  const running = useRef(0);
  const patch = (id: string, change: Partial<Draft>) =>
    setPhotos((list) => list.map((p) => (p.id === id ? { ...p, ...change } : p)));
  const pump = () => {
    while (running.current < MAX_PARALLEL && queue.current.length) {
      const d = queue.current.shift()!;
      running.current += 1;
      uploadSource(d.asset)
        .then((u) =>
          patch(d.id, {
            status: 'done',
            uploaded: { upload_id: u.upload_id, thumb_upload_id: u.thumb_upload_id, width: u.width, height: u.height },
          }),
        )
        .catch(() => patch(d.id, { status: 'failed' }))
        .finally(() => {
          running.current -= 1;
          pump();
        });
    }
  };
  const enqueue = (drafts: Draft[]) => {
    queue.current.push(...drafts);
    pump();
  };

  const addAssets = (assets: ImagePickerAsset[]) => {
    const drafts = assets.map<Draft>((asset) => ({ id: `p${nextId++}`, asset, colourKey: UNTAGGED.key, status: 'uploading' }));
    setPhotos((list) => [...list, ...drafts]);
    enqueue(drafts);
  };
  const pick = async (source: 'camera' | 'gallery') => {
    setChoosingSource(false);
    const assets = await pickImages(source);
    if (assets === 'denied') return setFailure(t('stock.permission'));
    if (assets.length) addAssets(assets);
  };
  const onAddPhotos = () => (Platform.OS === 'web' ? void pick('gallery') : setChoosingSource(true));
  const retry = (d: Draft) => {
    patch(d.id, { status: 'uploading' });
    enqueue([d]);
  };
  const removePhoto = (id: string) => {
    queue.current = queue.current.filter((d) => d.id !== id);
    setPhotos((list) => list.filter((p) => p.id !== id));
    setSelected((s) => new Set([...s].filter((x) => x !== id)));
  };
  const toggle = (id: string) =>
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  // --- colour groups, Flipkart style: White 3, Green 2, No colour 1 -----------------------------
  const groups: { key: string; ids: string[] }[] = [];
  for (const p of photos) {
    const g = groups.find((x) => x.key === p.colourKey);
    if (g) g.ids.push(p.id);
    else groups.push({ key: p.colourKey, ids: [p.id] });
  }
  // Untagged first, like the product page.
  groups.sort((a, b) => Number(b.key === UNTAGGED.key) - Number(a.key === UNTAGGED.key));

  const sizeKeys = [...new Set([...groups.map((g) => g.key), ...extraKeys])];
  if (!sizeKeys.length) sizeKeys.push(UNTAGGED.key);

  const uploading = photos.filter((p) => p.status === 'uploading').length;
  const failed = photos.filter((p) => p.status === 'failed').length;
  const done = photos.length - uploading - failed;

  const save = () => {
    const { fields, errors: e } = toFields(values, t);
    setErrors(e);
    if (!fields || uploading || failed) return;
    setFailure(null);
    const colourList: NewColour[] = sizeKeys
      .filter((k) => (sizes[k]?.length ?? 0) > 0 || extraKeys.includes(k))
      .map((k) => ({ key: k, sizes: sizes[k] ?? [] }));
    create.mutate(
      {
        ...fields,
        colours: colourList,
        photos: photos.map((p) => ({ ...p.uploaded!, colour_key: p.colourKey === UNTAGGED.key ? null : p.colourKey })),
      },
      {
        onSuccess: (m) => router.replace(`/stock/${m.id}`),
        onError: (err) =>
          setFailure(err instanceof ApiError && err.status === 409 ? t('stock.form.duplicate') : t('common.networkError')),
      },
    );
  };

  const canSave = !create.isPending && !uploading && !failed;

  return (
    <SafeAreaView style={styles.screen}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView
          contentContainerStyle={[styles.body, selected.size ? { paddingBottom: 120 + insets.bottom } : null]}
          keyboardShouldPersistTaps="handled">
          <TopBar backLabel={t('stock.title')} backTo="/stock" />
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {t('stock.form.newTitle')}
          </Txt>

          {/* 1. Photos */}
          <View style={styles.card}>
            <View style={styles.cardHead}>
              <Txt weight={700} style={{ fontSize: 17 }} accessibilityRole="header">
                {t('newItem.photos')}
              </Txt>
              {photos.length ? (
                <Txt style={styles.muted}>{t('stock.photosCount', { count: photos.length })}</Txt>
              ) : null}
            </View>

            {photos.length === 0 ? (
              <Pressable accessibilityRole="button" onPress={onAddPhotos} style={({ pressed }) => [styles.bigAdd, pressed && { opacity: 0.85 }]}>
                <View style={styles.bigAddIcon}>
                  <PlusIcon size={30} color="#fff" />
                </View>
                <Txt weight={700} style={{ fontSize: 18, color: colors.stock }}>
                  {t('newItem.addPhotos')}
                </Txt>
                <Txt style={[styles.muted, { textAlign: 'center' }]}>{t('newItem.addPhotosHint')}</Txt>
              </Pressable>
            ) : (
              <>
                {groups.length ? (
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                    {groups.map((g) => {
                      const all = g.ids.every((id) => selected.has(id));
                      return (
                        <Pressable
                          key={g.key}
                          accessibilityRole="button"
                          accessibilityState={{ selected: all }}
                          onPress={() => setSelected(all ? new Set() : new Set(g.ids))}
                          style={[styles.groupChip, all && styles.groupChipOn]}>
                          <View style={[styles.dot, { backgroundColor: byKey.get(g.key)?.hex ?? '#999' }, g.key === UNTAGGED.key && styles.noneDot]} />
                          <Txt weight={600} style={{ fontSize: 14 }}>
                            {nameOf(g.key)}
                          </Txt>
                          <Txt weight={700} style={{ fontSize: 13, color: colors.muted }}>
                            {g.ids.length}
                          </Txt>
                        </Pressable>
                      );
                    })}
                  </ScrollView>
                ) : null}

                <Txt style={styles.muted}>{t('newItem.selectHint')}</Txt>

                <View style={styles.grid}>
                  {photos.map((p, i) => {
                    const on = selected.has(p.id);
                    const colour = byKey.get(p.colourKey);
                    return (
                      <View key={p.id} style={styles.cell}>
                        <Pressable
                          accessibilityRole="checkbox"
                          accessibilityState={{ checked: on }}
                          accessibilityLabel={t('newItem.photoN', { n: i + 1, colour: nameOf(p.colourKey) })}
                          onPress={() => (p.status === 'failed' ? retry(p) : toggle(p.id))}
                          style={[styles.tile, on && styles.tileOn]}>
                          <Image source={{ uri: p.asset.uri }} style={styles.img} contentFit="cover" />
                          <View style={[styles.check, on && styles.checkOn]}>{on ? <CheckIcon size={14} color="#fff" /> : null}</View>
                          {p.status === 'uploading' ? (
                            <View style={styles.badge} accessibilityLabel={t('newItem.uploadingTile')}>
                              <ActivityIndicator size="small" color="#fff" />
                            </View>
                          ) : p.status === 'done' ? (
                            <View style={[styles.badge, { backgroundColor: colors.ok }]}>
                              <CheckIcon size={12} color="#fff" />
                            </View>
                          ) : (
                            <View style={styles.failed}>
                              <Txt weight={700} style={{ color: '#fff', fontSize: 12, textAlign: 'center' }}>
                                {t('newItem.failedTile')}
                              </Txt>
                            </View>
                          )}
                          <View style={styles.colourPill}>
                            <View style={[styles.dotSmall, { backgroundColor: colour?.hex ?? '#999' }, p.colourKey === UNTAGGED.key && styles.noneDot]} />
                            <Txt weight={600} style={{ fontSize: 11, flexShrink: 1 }} numberOfLines={1}>
                              {nameOf(p.colourKey)}
                            </Txt>
                          </View>
                        </Pressable>
                        <Pressable
                          accessibilityRole="button"
                          accessibilityLabel={t('newItem.removePhoto', { n: i + 1 })}
                          onPress={() => removePhoto(p.id)}
                          hitSlop={6}
                          style={styles.remove}>
                          <CloseIcon size={14} color="#fff" />
                        </Pressable>
                      </View>
                    );
                  })}
                  <Pressable accessibilityRole="button" onPress={onAddPhotos} style={[styles.cell, styles.addTile]}>
                    <PlusIcon size={26} color={colors.stock} />
                    <Txt weight={700} style={{ fontSize: 13, color: colors.stock, textAlign: 'center' }}>
                      {t('newItem.addMore')}
                    </Txt>
                  </Pressable>
                </View>
                {uploading ? (
                  <Txt weight={600} style={styles.muted} accessibilityLiveRegion="polite">
                    {t('newItem.waitUploads', { done, total: photos.length })}
                  </Txt>
                ) : null}
                {failed ? (
                  <View style={styles.error} accessibilityRole="alert">
                    <Txt weight={600} style={{ fontSize: 13, color: colors.danger }}>
                      {t('newItem.failedBlock')}
                    </Txt>
                  </View>
                ) : null}
              </>
            )}
          </View>

          {/* 2. Details */}
          <Txt weight={700} style={styles.section} accessibilityRole="header">
            {t('newItem.details')}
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

          {/* 3. Sizes and pieces (optional) */}
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ expanded: sizesOpen }}
            onPress={() => setSizesOpen((o) => !o)}
            style={styles.sizesHead}>
            <View style={{ flex: 1, gap: 2 }}>
              <Txt weight={700} style={{ fontSize: 17 }}>
                {t('newItem.sizes')}
              </Txt>
              <Txt style={styles.muted}>{t('newItem.sizesOptional')}</Txt>
            </View>
            <View style={{ transform: [{ rotate: sizesOpen ? '90deg' : '0deg' }] }}>
              <ChevronRight color={colors.stock} size={22} />
            </View>
          </Pressable>
          {sizesOpen ? (
            <View style={{ gap: 10 }}>
              {sizeKeys.map((k) => {
                const p = byKey.get(k);
                const count = groups.find((g) => g.key === k)?.ids.length ?? 0;
                return (
                  <View key={k} style={styles.sizeCard}>
                    <View style={styles.sizeCardHead}>
                      <View style={[styles.dot, { backgroundColor: p?.hex ?? '#999' }, k === UNTAGGED.key && styles.noneDot]} />
                      <Txt weight={700} style={{ flex: 1, fontSize: 15 }}>
                        {nameOf(k)}
                      </Txt>
                      {count ? <Txt style={styles.muted}>{t('stock.photosCount', { count })}</Txt> : null}
                      {extraKeys.includes(k) && !count ? (
                        <Pressable
                          accessibilityRole="button"
                          accessibilityLabel={t('newItem.removeColour', { colour: nameOf(k) })}
                          onPress={() => setExtraKeys((x) => x.filter((y) => y !== k))}
                          style={styles.iconBtn}>
                          <CloseIcon />
                        </Pressable>
                      ) : null}
                    </View>
                    <SizesEditor
                      colour={{ key: k, sizes: sizes[k] ?? [] }}
                      onChange={(c) => setSizes((s) => ({ ...s, [k]: c.sizes }))}
                    />
                  </View>
                );
              })}
              <Pressable accessibilityRole="button" onPress={() => setPickingColour('extra')} style={styles.addColour}>
                <PlusIcon size={18} color={colors.stock} />
                <Txt weight={700} style={{ color: colors.stock, fontSize: 15 }}>
                  {t('newItem.addColourOnly')}
                </Txt>
              </Pressable>
            </View>
          ) : null}

          {failure ? (
            <View style={styles.error} accessibilityRole="alert">
              <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
                {failure}
              </Txt>
            </View>
          ) : null}
          {!photos.length ? <Txt style={styles.muted}>{t('newItem.noPhotosYet')}</Txt> : null}
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ busy: create.isPending, disabled: !canSave }}
            disabled={!canSave}
            onPress={save}
            style={({ pressed }) => [styles.save, (pressed || !canSave) && { opacity: 0.6 }]}>
            {create.isPending || uploading ? <ActivityIndicator color="#fff" /> : null}
            <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
              {create.isPending
                ? t('common.saving')
                : uploading
                  ? t('newItem.waitUploads', { done, total: photos.length })
                  : t('stock.form.save')}
            </Txt>
          </Pressable>
        </ScrollView>
      </KeyboardAvoidingView>

      {selected.size ? (
        <View style={[styles.actionBar, { paddingBottom: 12 + insets.bottom }]} accessibilityLiveRegion="polite">
          <Txt weight={700} style={{ color: '#fff', flex: 1, fontSize: 15 }}>
            {t('newItem.selected', { count: selected.size })}
          </Txt>
          <Pressable accessibilityRole="button" onPress={() => setSelected(new Set())} style={styles.barGhost}>
            <Txt weight={700} style={{ color: '#fff' }}>
              {t('newItem.clear')}
            </Txt>
          </Pressable>
          <Pressable accessibilityRole="button" onPress={() => setPickingColour('photos')} style={styles.barMain}>
            <Txt weight={700} style={{ color: colors.stockDeep }}>
              {t('newItem.giveColour')}
            </Txt>
          </Pressable>
        </View>
      ) : null}

      <PhotoSourceSheet visible={choosingSource} onPick={(s) => void pick(s)} onClose={() => setChoosingSource(false)} />
      <PalettePicker
        visible={pickingColour !== null}
        allowNone={pickingColour === 'photos'}
        title={pickingColour === 'photos' ? t('newItem.colourFor', { count: selected.size }) : undefined}
        exclude={pickingColour === 'extra' ? [...sizeKeys] : []}
        onClose={() => setPickingColour(null)}
        onPick={(c) => {
          if (pickingColour === 'photos') {
            setPhotos((list) => list.map((p) => (selected.has(p.id) ? { ...p, colourKey: c.key } : p)));
            setSelected(new Set());
          } else {
            // A colour without photos starts with the same sizes as the last colour, at zero.
            const last = sizeKeys.at(-1);
            setExtraKeys((x) => [...x, c.key]);
            setSizes((s) => ({ ...s, [c.key]: (last ? s[last] ?? [] : []).map((z) => ({ label: z.label, qty: 0 })) }));
            setSizesOpen(true);
          }
          setPickingColour(null);
        }}
      />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 40, gap: 16, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 26, letterSpacing: -0.2 },
  section: { fontSize: 17, marginTop: 4 },
  muted: { fontSize: 13, color: colors.muted },
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 18, padding: 14, gap: 12 },
  cardHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 },
  bigAdd: {
    minHeight: 200,
    borderRadius: 16,
    borderWidth: 2,
    borderStyle: 'dashed',
    borderColor: colors.stock,
    backgroundColor: '#FFF8F0',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 10,
    padding: 20,
  },
  bigAddIcon: { width: 64, height: 64, borderRadius: 999, backgroundColor: colors.stock, alignItems: 'center', justifyContent: 'center' },
  groupChip: {
    minHeight: 44,
    paddingHorizontal: 12,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: '#fff',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  groupChipOn: { borderWidth: 2, borderColor: colors.stock, backgroundColor: '#FBE9DB' },
  dot: { width: 18, height: 18, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(0,0,0,0.2)' },
  dotSmall: { width: 10, height: 10, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(0,0,0,0.25)' },
  noneDot: { borderStyle: 'dashed', borderColor: colors.muted, borderWidth: 1.5 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  cell: { width: '31.5%', aspectRatio: 3 / 4 },
  tile: { flex: 1, borderRadius: 12, overflow: 'hidden', backgroundColor: colors.chip, borderWidth: 2, borderColor: 'transparent' },
  tileOn: { borderColor: colors.stock },
  img: { width: '100%', height: '100%' },
  check: {
    position: 'absolute',
    top: 6,
    left: 6,
    width: 24,
    height: 24,
    borderRadius: 999,
    borderWidth: 2,
    borderColor: '#fff',
    backgroundColor: 'rgba(0,0,0,0.25)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  checkOn: { backgroundColor: colors.stock, borderColor: colors.stock },
  badge: {
    position: 'absolute',
    bottom: 34,
    right: 6,
    width: 24,
    height: 24,
    borderRadius: 999,
    backgroundColor: 'rgba(0,0,0,0.45)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  failed: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(142,42,33,0.75)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 6,
  },
  colourPill: {
    position: 'absolute',
    left: 4,
    right: 4,
    bottom: 4,
    minHeight: 24,
    borderRadius: 999,
    backgroundColor: 'rgba(255,255,255,0.92)',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 8,
  },
  remove: {
    position: 'absolute',
    top: 4,
    right: 4,
    width: 28,
    height: 28,
    borderRadius: 999,
    backgroundColor: 'rgba(0,0,0,0.55)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  addTile: {
    borderRadius: 12,
    borderWidth: 2,
    borderStyle: 'dashed',
    borderColor: colors.stock,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    padding: 4,
  },
  error: { backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 },
  sizesHead: {
    minHeight: 64,
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 16,
    padding: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  sizeCard: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 12, gap: 10 },
  sizeCardHead: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 32 },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -8 },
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
  save: {
    minHeight: 56,
    borderRadius: 14,
    backgroundColor: colors.stock,
    flexDirection: 'row',
    gap: 10,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 4,
  },
  actionBar: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: colors.ink,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingTop: 12,
    paddingHorizontal: 16,
    borderTopLeftRadius: 18,
    borderTopRightRadius: 18,
  },
  barGhost: { minHeight: 48, paddingHorizontal: 12, justifyContent: 'center' },
  barMain: { minHeight: 48, paddingHorizontal: 18, borderRadius: 12, backgroundColor: '#fff', justifyContent: 'center' },
});
