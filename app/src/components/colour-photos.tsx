import { Image } from 'expo-image';
import * as ImagePicker from 'expo-image-picker';
import { useState } from 'react';
import { ActivityIndicator, Modal, Platform, Pressable, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { request } from '@/lib/api';
import { useRemovePhoto, useUploadPhotos } from '@/lib/photos';
import { colourName, type Colour, type Photo } from '@/lib/stock';
import { colors } from '@/theme';

import { CloseIcon, PlusIcon } from './icons-extra';
import { Txt } from './txt';

// Photos of one colour: a grid of thumbnails, an add tile, and a full-size viewer.
export function ColourPhotos({ modelId, colour }: { modelId: number; colour: Colour }) {
  const { t, i18n } = useTranslation();
  const name = colourName(colour, i18n.language);
  const upload = useUploadPhotos(modelId);
  const remove = useRemovePhoto(modelId);
  const [choosing, setChoosing] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [viewing, setViewing] = useState<{ photo: Photo; n: number } | null>(null);
  const [originalUri, setOriginalUri] = useState<string | null>(null);
  const [removed, setRemoved] = useState<number | null>(null);
  const count = colour.photos.length;

  const pick = async (source: 'camera' | 'gallery') => {
    setChoosing(false);
    setError(null);
    const perm =
      source === 'camera' ? await ImagePicker.requestCameraPermissionsAsync() : { granted: true as const };
    if (!perm.granted) return setError(t('stock.permission'));
    const opts: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 1, exif: false };
    const result =
      source === 'camera'
        ? await ImagePicker.launchCameraAsync(opts)
        : await ImagePicker.launchImageLibraryAsync({ ...opts, allowsMultipleSelection: true, selectionLimit: 10 });
    if (result.canceled || !result.assets.length) return;
    setProgress({ done: 0, total: result.assets.length });
    upload.mutate(
      { colourId: colour.id, assets: result.assets, onEach: (done) => setProgress({ done, total: result.assets.length }) },
      { onError: () => setError(t('stock.uploadFailed')), onSettled: () => setProgress(null) },
    );
  };

  // The browser has no separate camera picker, so web goes straight to choosing files.
  const onAdd = () => (Platform.OS === 'web' ? void pick('gallery') : setChoosing(true));

  return (
    <View style={styles.card}>
      <View style={styles.head}>
        <Txt weight={700} style={{ fontSize: 16, flexShrink: 1 }} accessibilityRole="header">
          {t('stock.photos', { colour: name })}
        </Txt>
        <Txt style={{ fontSize: 13, color: colors.muted }}>
          {count ? t('stock.photosCount', { count }) : t('stock.noneYet')}
        </Txt>
      </View>

      <View style={styles.grid}>
        {colour.photos.map((p, i) => (
          <Pressable
            key={p.id}
            accessibilityRole="imagebutton"
            accessibilityLabel={t('stock.photoOf', { colour: name, n: i + 1 })}
            onPress={() => { setOriginalUri(null); setViewing({ photo: p, n: i + 1 }); }}
            style={styles.cell}>
            <Image source={{ uri: p.thumb_url, cacheKey: `thumb-${p.id}` }} style={styles.img} contentFit="cover" transition={150} />
          </Pressable>
        ))}
        <Pressable
          accessibilityRole="button"
          disabled={upload.isPending}
          onPress={onAdd}
          style={[styles.cell, styles.add, upload.isPending && { opacity: 0.6 }]}>
          {upload.isPending ? <ActivityIndicator color={colors.stock} /> : <PlusIcon size={26} color={colors.stock} />}
          <Txt weight={700} style={{ fontSize: 13, color: colors.stock, textAlign: 'center' }}>
            {t('stock.addPhoto')}
          </Txt>
        </Pressable>
      </View>

      {progress ? (
        <Txt weight={600} style={styles.info} accessibilityLiveRegion="polite">
          {t('stock.uploading', { done: Math.min(progress.done + 1, progress.total), total: progress.total })}
        </Txt>
      ) : null}
      {!count && !progress ? (
        <View style={styles.empty}>
          <Txt weight={600} style={{ fontSize: 13, color: '#5C4400' }}>
            {t('stock.noPhotoFor', { colour: name })}
          </Txt>
        </View>
      ) : null}
      {error ? (
        <View style={styles.error} accessibilityRole="alert">
          <Txt weight={600} style={{ fontSize: 13, color: colors.danger }}>
            {error}
          </Txt>
        </View>
      ) : null}
      {removed ? (
        <View style={styles.snack} accessibilityLiveRegion="polite">
          <Txt weight={600} style={{ color: '#fff', flex: 1, fontSize: 14 }}>
            {t('stock.photoRemoved')}
          </Txt>
          <Pressable
            accessibilityRole="button"
            onPress={() => (remove.mutate({ photoId: removed, restore: true }), setRemoved(null))}
            style={{ minHeight: 44, justifyContent: 'center', paddingHorizontal: 12 }}>
            <Txt weight={700} style={{ color: '#FFB98A' }}>
              {t('stock.undo')}
            </Txt>
          </Pressable>
        </View>
      ) : null}

      <Modal visible={choosing} transparent animationType="fade" onRequestClose={() => setChoosing(false)}>
        <Pressable style={styles.backdrop} onPress={() => setChoosing(false)} accessibilityLabel={t('common.close')} />
        <SafeAreaView edges={['bottom']} style={styles.sheet}>
          {(['camera', 'gallery'] as const).map((s) => (
            <Pressable key={s} accessibilityRole="button" onPress={() => void pick(s)} style={styles.sheetBtn}>
              <Txt weight={700} style={{ fontSize: 17 }}>
                {t(`stock.${s}`)}
              </Txt>
            </Pressable>
          ))}
          <Pressable accessibilityRole="button" onPress={() => setChoosing(false)} style={styles.sheetBtn}>
            <Txt weight={600} style={{ fontSize: 16, color: colors.muted }}>
              {t('common.close')}
            </Txt>
          </Pressable>
        </SafeAreaView>
      </Modal>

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
                const id = viewing.photo.id;
                setViewing(null);
                remove.mutate({ photoId: id }, { onSuccess: () => setRemoved(id), onError: () => setError(t('common.networkError')) });
              }}
              style={styles.viewerBtn}>
              <Txt weight={700} style={{ color: '#FFB4A8', fontSize: 15 }}>
                {t('stock.removePhoto')}
              </Txt>
            </Pressable>
          </View>
          {viewing?.photo.source_collage_id && !originalUri ? (
            <Pressable accessibilityRole="button" style={styles.viewerBtn} onPress={() => {
              void request<{ url: string }>(`/collages/sources/${viewing.photo.source_collage_id}`)
                .then((r) => setOriginalUri(r.url)).catch(() => { setViewing(null); setError(t('common.networkError')); });
            }}><Txt weight={700} style={{ color: '#fff' }}>{t('collage.original')}</Txt></Pressable>
          ) : null}
          {viewing ? (
            <Image
              source={{ uri: originalUri ?? viewing.photo.url, cacheKey: originalUri ? `original-${viewing.photo.source_collage_id}` : `photo-${viewing.photo.id}` }}
              placeholder={{ uri: viewing.photo.thumb_url, cacheKey: `thumb-${viewing.photo.id}` }}
              style={{ flex: 1 }}
              contentFit="contain"
              accessibilityLabel={t('stock.photoOf', { colour: name, n: viewing.n })}
            />
          ) : null}
        </SafeAreaView>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 18, padding: 12, gap: 10 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  cell: { width: '31.5%', aspectRatio: 3 / 4, borderRadius: 12, overflow: 'hidden', backgroundColor: colors.chip },
  img: { width: '100%', height: '100%' },
  add: {
    backgroundColor: 'transparent',
    borderWidth: 2,
    borderStyle: 'dashed',
    borderColor: colors.stock,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingHorizontal: 4,
  },
  info: { fontSize: 13, color: colors.muted },
  empty: { backgroundColor: '#FFF3C4', borderRadius: 10, padding: 12 },
  error: { backgroundColor: colors.dangerBg, borderRadius: 10, padding: 12 },
  snack: { flexDirection: 'row', alignItems: 'center', backgroundColor: colors.ink, borderRadius: 12, paddingLeft: 14, paddingRight: 4 },
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 12, gap: 8 },
  sheetBtn: { minHeight: 56, borderRadius: 14, backgroundColor: '#fff', alignItems: 'center', justifyContent: 'center' },
  viewer: { flex: 1, backgroundColor: '#000' },
  viewerBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 8 },
  viewerBtn: { minHeight: 48, minWidth: 48, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 8 },
});
