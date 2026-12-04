import { Image } from 'expo-image';
import type { ImagePickerAsset } from 'expo-image-picker';
import { router, useNavigation } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ChevronRight } from '@/components/icons';
import { CheckIcon, CloseIcon, PlusIcon } from '@/components/icons-extra';
import { emptyForm, ModelFieldsForm, toFields, type FormValues } from '@/components/model-form';
import { PalettePicker } from '@/components/palette-picker';
import { PhotoSourceSheet } from '@/components/photo-source-sheet';
import { quickSizesFor, StockSizesGrid, type GridRow } from '@/components/stock-sizes-grid';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { ApiError } from '@/lib/api';
import { clearDraft, loadDraft, previewUploads, saveDraft, type GroupDraft, type StockDraft } from '@/lib/draft';
import { pickImages, uploadSource } from '@/lib/photos';
import { colourName, UNTAGGED, useCreateModel, usePalette, useStockOptions, type NewColour, type PaletteColour } from '@/lib/stock';
import { colors } from '@/theme';

type Uploaded = { upload_id: number; thumb_upload_id: number; width: number; height: number };
type Draft = {
  id: string;
  asset?: ImagePickerAsset; // missing for photos restored from a saved draft (already uploaded)
  uri: string;
  colourKey: string; // UNTAGGED.key = "No colour"
  status: 'uploading' | 'done' | 'failed';
  uploaded?: Uploaded;
};
type Confirm = { title: string; body?: string; yes: string; onYes: () => void };
// The bit of the stack navigator used to ask before leaving with unsaved work.
type LeaveEvent = { preventDefault: () => void; data: { action: object } };
type StackNav = {
  addListener: (name: 'beforeRemove', cb: (e: LeaveEvent) => void) => () => void;
  dispatch: (action: object) => void;
};

const MAX_PARALLEL = 2;
let nextId = 0;

// Add a product, photos first: upload photos, give them colours (or not), fill details,
// optionally sizes and pieces, then save everything in one go.
//
// Stock quantities live in `groups`, apart from the photos: giving a photo another colour or
// removing it never drops or moves pieces the owner typed. The unfinished item is kept as a
// draft on the device, so a refresh or going back loses nothing.
export default function NewModel() {
  const { t, i18n } = useTranslation();
  const insets = useSafeAreaInsets();
  const navigation = useNavigation() as unknown as StackNav;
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
  const [groups, setGroups] = useState<GroupDraft[]>([]);
  const [sizesOpen, setSizesOpen] = useState(false);
  const [values, setValues] = useState<FormValues>(emptyForm);
  const stockOptions = useStockOptions();
  const category = stockOptions.data?.find((o) => o.id === values.category_id);
  const [checks, setChecks] = useState<Set<keyof FormValues>>(new Set());
  const [errors, setErrors] = useState<Partial<Record<keyof FormValues, string>>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const create = useCreateModel();

  // --- the draft ------------------------------------------------------------------------------
  const [offer, setOffer] = useState<StockDraft | null>(null);
  const [checkedDraft, setCheckedDraft] = useState(false);
  const [resuming, setResuming] = useState(false);
  const [lostNote, setLostNote] = useState<number>(0);
  const touched = useRef(false); // the owner changed something since opening (or resumed a draft)
  const finished = useRef(false); // saved: stop autosaving and let navigation go
  const allowLeave = useRef(false);
  const saving = useRef(false); // blocks a second Save while the first is on its way
  const touch = () => {
    touched.current = true;
  };

  useEffect(() => {
    let live = true;
    void loadDraft().then((d) => {
      if (!live) return;
      const typed = Object.entries(d?.values ?? {}).some(([k, v]) => v && v !== emptyForm[k as keyof FormValues]);
      if (d && (d.photos.length || d.groups.length || typed)) setOffer(d);
      setCheckedDraft(true);
    });
    return () => {
      live = false;
    };
  }, []);

  const snapshot = useCallback((): Omit<StockDraft, 'v' | 'savedAt'> => {
    return {
      values: values as unknown as Record<string, string>,
      checks: [...checks],
      groups,
      photos: photos
        .filter((p) => p.status === 'done' && p.uploaded)
        .map((p) => ({ ...p.uploaded!, colour_key: p.colourKey === UNTAGGED.key ? null : p.colourKey })),
    };
  }, [values, checks, groups, photos]);

  const isEmpty =
    photos.length === 0 && groups.length === 0 && JSON.stringify(values) === JSON.stringify(emptyForm);

  // Save the draft half a second after the last change. An emptied form removes the draft.
  useEffect(() => {
    if (!checkedDraft || offer || !touched.current || finished.current) return;
    const timer = setTimeout(() => {
      if (finished.current) return;
      if (isEmpty) void clearDraft();
      else void saveDraft(snapshot());
    }, 500);
    return () => clearTimeout(timer);
  }, [checkedDraft, offer, isEmpty, snapshot]);

  const flushDraft = () => {
    if (!finished.current && touched.current && !offer && !isEmpty) void saveDraft(snapshot());
  };

  const resume = async (d: StockDraft) => {
    setResuming(true);
    setFailure(null);
    const restored: Draft[] = [];
    let lost = 0;
    if (d.photos.length) {
      try {
        const ids = d.photos.flatMap((p) => [p.upload_id, p.thumb_upload_id]);
        const found = new Map((await previewUploads(ids)).map((u) => [u.upload_id, u]));
        for (const p of d.photos) {
          const main = found.get(p.upload_id);
          const thumb = found.get(p.thumb_upload_id);
          if (!main?.exists || !thumb?.exists) {
            lost += 1;
            continue;
          }
          restored.push({
            id: `p${nextId++}`,
            uri: thumb.url,
            colourKey: p.colour_key ?? UNTAGGED.key,
            status: 'done',
            uploaded: { upload_id: p.upload_id, thumb_upload_id: p.thumb_upload_id, width: p.width, height: p.height },
          });
        }
      } catch {
        // Keep the draft untouched so the owner can try again.
        setResuming(false);
        setFailure(t('draft.resumeFailed'));
        return;
      }
    }
    setValues({ ...emptyForm, ...(d.values as Partial<FormValues>) });
    setChecks(new Set((d.checks ?? []) as (keyof FormValues)[]));
    setGroups(d.groups);
    if (d.groups.some((g) => g.sizes.length)) setSizesOpen(true);
    setPhotos(restored);
    setLostNote(lost);
    touched.current = true;
    setOffer(null);
    setResuming(false);
  };
  const discard = () => {
    void clearDraft();
    setOffer(null);
  };

  // Leaving with unsaved work asks first. The draft is kept either way, so it can be resumed.
  useEffect(() => {
    const unsub = navigation.addListener('beforeRemove', (e) => {
      if (allowLeave.current || finished.current || !touched.current || isEmpty) return;
      e.preventDefault();
      flushDraft();
      setConfirm({
        title: t('draft.leaveTitle'),
        body: t('draft.leaveBody'),
        yes: t('draft.leave'),
        onYes: () => {
          allowLeave.current = true;
          navigation.dispatch(e.data.action);
        },
      });
    });
    return unsub;
  });
  useEffect(() => {
    if (Platform.OS !== 'web' || typeof window === 'undefined') return;
    const onUnload = (e: BeforeUnloadEvent) => {
      if (finished.current || !touched.current || isEmpty) return;
      flushDraft();
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onUnload);
    return () => window.removeEventListener('beforeunload', onUnload);
  });

  // --- uploads: start as soon as photos are picked, two at a time -------------------------------
  const queue = useRef<Draft[]>([]);
  const running = useRef(0);
  const patch = (id: string, change: Partial<Draft>) =>
    setPhotos((list) => list.map((p) => (p.id === id ? { ...p, ...change } : p)));
  const pump = () => {
    while (running.current < MAX_PARALLEL && queue.current.length) {
      const d = queue.current.shift()!;
      if (!d.asset) continue;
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
    touch();
    const drafts = assets.map<Draft>((asset) => ({
      id: `p${nextId++}`,
      asset,
      uri: asset.uri,
      colourKey: UNTAGGED.key,
      status: 'uploading',
    }));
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
  // Removing a photo never touches the pieces typed for its colour.
  const removePhoto = (id: string) => {
    touch();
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
  const photoGroups: { key: string; ids: string[] }[] = [];
  for (const p of photos) {
    const g = photoGroups.find((x) => x.key === p.colourKey);
    if (g) g.ids.push(p.id);
    else photoGroups.push({ key: p.colourKey, ids: [p.id] });
  }
  photoGroups.sort((a, b) => Number(b.key === UNTAGGED.key) - Number(a.key === UNTAGGED.key));
  const photoCount = (key: string) => photoGroups.find((g) => g.key === key)?.ids.length ?? 0;

  // Rows in Sizes and pieces: every colour with photos, plus every group holding sizes or added
  // on its own. With nothing yet, one "No colour" row.
  const rowKeys = [...new Set([...photoGroups.map((g) => g.key), ...groups.map((g) => g.key)])];
  rowKeys.sort((a, b) => Number(b === UNTAGGED.key) - Number(a === UNTAGGED.key));
  if (!rowKeys.length) rowKeys.push(UNTAGGED.key);
  const sizesBy: Record<string, NewColour['sizes']> = Object.fromEntries(groups.map((g) => [g.key, g.sizes]));
  const rows: GridRow[] = rowKeys.map((k) => ({
    key: k,
    name: nameOf(k),
    hex: byKey.get(k)?.hex ?? '#999',
    untagged: k === UNTAGGED.key,
    photoCount: photoCount(k),
    removable: photoCount(k) === 0 && groups.some((g) => g.key === k),
  }));

  const upsertGroups = (fn: (list: GroupDraft[]) => GroupDraft[]) => {
    touch();
    setGroups(fn);
  };
  const ensure = (list: GroupDraft[], key: string) => (list.some((g) => g.key === key) ? list : [...list, { key, sizes: [] }]);
  const addLabel = (label: string) =>
    upsertGroups((list) => {
      let next = list;
      for (const k of rowKeys) next = ensure(next, k);
      return next.map((g) =>
        rowKeys.includes(g.key) && !g.sizes.some((s) => s.label === label) ? { ...g, sizes: [...g.sizes, { label, qty: 0 }] } : g,
      );
    });
  const setQty = (key: string, label: string, qty: number) =>
    upsertGroups((list) =>
      ensure(list, key).map((g) =>
        g.key !== key
          ? g
          : g.sizes.some((s) => s.label === label)
            ? { ...g, sizes: g.sizes.map((s) => (s.label === label ? { ...s, qty } : s)) }
            : { ...g, sizes: [...g.sizes, { label, qty }] },
      ),
    );
  const removeLabel = (label: string) => {
    const pieces = groups.reduce((n, g) => n + (g.sizes.find((s) => s.label === label)?.qty ?? 0), 0);
    const doIt = () => upsertGroups((list) => list.map((g) => ({ ...g, sizes: g.sizes.filter((s) => s.label !== label) })));
    if (!pieces) return doIt();
    setConfirm({ title: t('newItem.removeSizeConfirm', { size: label, count: pieces }), yes: t('newItem.remove'), onYes: doIt });
  };
  const removeRow = (key: string) => {
    const pieces = (sizesBy[key] ?? []).reduce((n, s) => n + s.qty, 0);
    const doIt = () => upsertGroups((list) => list.filter((g) => g.key !== key));
    if (!pieces) return doIt();
    setConfirm({ title: t('newItem.removeGroupConfirm', { colour: nameOf(key), count: pieces }), yes: t('newItem.remove'), onYes: doIt });
  };

  const uploading = photos.filter((p) => p.status === 'uploading').length;
  const failed = photos.filter((p) => p.status === 'failed').length;
  const done = photos.length - uploading - failed;
  const pending = create.isPending;

  const save = () => {
    if (saving.current || create.isPending) return;
    const { fields, errors: e } = toFields(values, t);
    setErrors(e);
    if (!fields || uploading || failed) return;
    setFailure(null);
    saving.current = true;
    // Every group the owner gave sizes to, or added on its own, is sent; photos keep their colour.
    const colourList: NewColour[] = groups
      .filter((g) => g.sizes.length > 0 || photoCount(g.key) === 0)
      .map((g) => ({ key: g.key, sizes: g.sizes }));
    create.mutate(
      {
        ...fields,
        colours: colourList,
        photos: photos.map((p) => ({ ...p.uploaded!, colour_key: p.colourKey === UNTAGGED.key ? null : p.colourKey })),
      },
      {
        onSuccess: (m) => {
          finished.current = true;
          allowLeave.current = true;
          void clearDraft().finally(() => router.replace(`/stock/${m.id}`));
        },
        onError: (err) => {
          saving.current = false;
          setFailure(err instanceof ApiError && err.status === 409 ? t('stock.form.duplicate') : t('common.networkError'));
        },
      },
    );
  };

  const canSave = !pending && !uploading && !failed;
  const savedAtText = offer
    ? new Intl.DateTimeFormat(i18n.language === 'te' ? 'te-IN' : 'en-IN', {
        day: 'numeric',
        month: 'short',
        hour: 'numeric',
        minute: '2-digit',
      }).format(new Date(offer.savedAt))
    : '';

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

          {offer ? (
            <View style={styles.draftBanner} accessibilityRole="alert">
              <Txt weight={700} style={{ fontSize: 15, color: '#5C4400' }}>
                {t('draft.found', { time: savedAtText })}
              </Txt>
              <Txt style={{ fontSize: 13, color: '#5C4400' }}>{t('draft.foundHint')}</Txt>
              <View style={{ flexDirection: 'row', gap: 8 }}>
                <Pressable
                  accessibilityRole="button"
                  disabled={resuming}
                  onPress={() => void resume(offer)}
                  style={[styles.draftBtn, { backgroundColor: colors.stock }]}>
                  {resuming ? <ActivityIndicator color="#fff" /> : null}
                  <Txt weight={700} style={{ color: '#fff' }}>
                    {t('draft.resume')}
                  </Txt>
                </Pressable>
                <Pressable
                  accessibilityRole="button"
                  disabled={resuming}
                  onPress={discard}
                  style={[styles.draftBtn, { borderWidth: 1, borderColor: '#B89B3E' }]}>
                  <Txt weight={700} style={{ color: '#5C4400' }}>
                    {t('draft.discard')}
                  </Txt>
                </Pressable>
              </View>
            </View>
          ) : null}
          {lostNote ? (
            <View style={styles.error} accessibilityRole="alert">
              <Txt weight={600} style={{ fontSize: 13, color: colors.danger }}>
                {t('draft.photosLost', { count: lostNote })}
              </Txt>
            </View>
          ) : null}

          {/* Everything below is frozen while saving, so no change is accepted and then lost. */}
          <View pointerEvents={pending ? 'none' : 'auto'} style={[{ gap: 16 }, pending && { opacity: 0.55 }]}>
            {/* 1. Photos */}
            <View style={styles.card}>
              <View style={styles.cardHead}>
                <Txt weight={700} style={{ fontSize: 17 }} accessibilityRole="header">
                  {t('newItem.photos')}
                </Txt>
                {photos.length ? <Txt style={styles.muted}>{t('stock.photosCount', { count: photos.length })}</Txt> : null}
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
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                    {photoGroups.map((g) => {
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
                            <Image source={{ uri: p.uri }} style={styles.img} contentFit="cover" />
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
                touch();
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
              <View style={[styles.card, { gap: 12 }]}>
                <StockSizesGrid
                  quick={category?.sizes?.length ? category.sizes : quickSizesFor(category?.name_en)}
                  rows={rows}
                  sizes={sizesBy}
                  onSetQty={setQty}
                  onAddLabel={addLabel}
                  onRemoveLabel={removeLabel}
                  onRemoveRow={removeRow}
                />
                <Pressable accessibilityRole="button" onPress={() => setPickingColour('extra')} style={styles.addColour}>
                  <PlusIcon size={18} color={colors.stock} />
                  <Txt weight={700} style={{ color: colors.stock, fontSize: 15 }}>
                    {t('newItem.addColourOnly')}
                  </Txt>
                </Pressable>
              </View>
            ) : null}
          </View>

          {failure ? (
            <View style={styles.error} accessibilityRole="alert">
              <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
                {failure}
              </Txt>
            </View>
          ) : null}
          {!photos.length ? <Txt style={styles.muted}>{t('newItem.noPhotosYet')}</Txt> : null}
          {pending ? (
            <Txt weight={600} style={[styles.muted, { textAlign: 'center' }]} accessibilityLiveRegion="polite">
              {t('newItem.savingFrozen')}
            </Txt>
          ) : null}
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ busy: pending, disabled: !canSave }}
            disabled={!canSave}
            onPress={save}
            style={({ pressed }) => [styles.save, (pressed || !canSave) && { opacity: 0.6 }]}>
            {pending || uploading ? <ActivityIndicator color="#fff" /> : null}
            <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
              {pending
                ? t('common.saving')
                : uploading
                  ? t('newItem.waitUploads', { done, total: photos.length })
                  : t('stock.form.save')}
            </Txt>
          </Pressable>
        </ScrollView>
      </KeyboardAvoidingView>

      {selected.size && !pending ? (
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

      <PhotoSourceSheet visible={choosingSource} onPick={(src) => void pick(src)} onClose={() => setChoosingSource(false)} />
      <PalettePicker
        visible={pickingColour !== null}
        allowNone={pickingColour === 'photos'}
        title={pickingColour === 'photos' ? t('newItem.colourFor', { count: selected.size }) : undefined}
        exclude={pickingColour === 'extra' ? [...rowKeys] : []}
        onClose={() => setPickingColour(null)}
        onPick={(c) => {
          if (pickingColour === 'photos') {
            // Only the photos move; pieces typed for any colour stay where they are.
            touch();
            setPhotos((list) => list.map((p) => (selected.has(p.id) ? { ...p, colourKey: c.key } : p)));
            setSelected(new Set());
          } else {
            // A colour without photos gets the size labels already chosen, with no pieces.
            const labels = [...new Set(groups.flatMap((g) => g.sizes.map((s) => s.label)))];
            upsertGroups((list) => [...list.filter((g) => g.key !== c.key), { key: c.key, sizes: labels.map((label) => ({ label, qty: 0 })) }]);
            setSizesOpen(true);
          }
          setPickingColour(null);
        }}
      />

      <Modal visible={confirm !== null} transparent animationType="fade" onRequestClose={() => setConfirm(null)}>
        <View style={styles.dialogWrap}>
          <View style={styles.dialog} accessibilityRole="alert">
            <Txt weight={700} style={{ fontSize: 17 }}>
              {confirm?.title}
            </Txt>
            {confirm?.body ? <Txt style={{ fontSize: 14, color: colors.muted }}>{confirm.body}</Txt> : null}
            <View style={{ flexDirection: 'row', gap: 10 }}>
              <Pressable
                accessibilityRole="button"
                onPress={() => setConfirm(null)}
                style={[styles.dialogBtn, { borderWidth: 1, borderColor: colors.border }]}>
                <Txt weight={700}>{t('newItem.cancel')}</Txt>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                onPress={() => {
                  const c = confirm;
                  setConfirm(null);
                  c?.onYes();
                }}
                style={[styles.dialogBtn, { backgroundColor: colors.danger }]}>
                <Txt weight={700} style={{ color: '#fff' }}>
                  {confirm?.yes}
                </Txt>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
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
    backgroundColor: '#F9FBF3',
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
  groupChipOn: { borderWidth: 2, borderColor: colors.stock, backgroundColor: colors.stockTint },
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
  draftBanner: { backgroundColor: '#FFF3C4', borderRadius: 14, padding: 14, gap: 8 },
  draftBtn: { flex: 1, minHeight: 48, borderRadius: 12, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8 },
  dialogWrap: { flex: 1, backgroundColor: 'rgba(0,0,0,0.4)', alignItems: 'center', justifyContent: 'center', padding: 24 },
  dialog: { width: '100%', maxWidth: 420, backgroundColor: '#fff', borderRadius: 18, padding: 18, gap: 14 },
  dialogBtn: { flex: 1, minHeight: 48, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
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
