import { Image } from 'expo-image';
import { useState } from 'react';
import { ActivityIndicator, Modal, Platform, Pressable, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { pickImages, uploadSource, useRemovePhoto } from '@/lib/photos';
import { colourName, useAddModelPhotos, useMovePhoto, type Colour, type Photo } from '@/lib/stock';
import { colors } from '@/theme';

import { CloseIcon, PlusIcon } from './icons-extra';
import { PalettePicker } from './palette-picker';
import { PhotoSourceSheet } from './photo-source-sheet';
import { Txt } from './txt';

// Photos of one colour: a grid of thumbnails, an add tile, and a full-size viewer.
export function ColourPhotos({ modelId, colour }: { modelId: number; colour: Colour }) {
  const { t, i18n } = useTranslation();
  const name = colourName(colour, i18n.language);
  const attach = useAddModelPhotos(modelId);
  const remove = useRemovePhoto(modelId);
  const move = useMovePhoto(modelId);
  const [busy, setBusy] = useState(false);
  const [choosing, setChoosing] = useState(false);
  const [moving, setMoving] = useState<Photo | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [viewing, setViewing] = useState<{ photo: Photo; n: number } | null>(null);
  const [removed, setRemoved] = useState<number | null>(null);
  const count = colour.photos.length;

  // Upload each photo straight to the bucket, then attach them all to this colour in one call.
  const pick = async (source: 'camera' | 'gallery') => {
    setChoosing(false);
    setError(null);
    const assets = await pickImages(source);
    if (assets === 'denied') return setError(t('stock.permission'));
    if (!assets.length) return;
    setBusy(true);
    setProgress({ done: 0, total: assets.length });
    try {
      const uploaded = [];
      for (let i = 0; i < assets.length; i++) {
        const u = await uploadSource(assets[i]);
        uploaded.push({
          upload_id: u.upload_id,
          thumb_upload_id: u.thumb_upload_id,
          width: u.width,
          height: u.height,
          colour_key: colour.untagged ? null : colour.key,
        });
        setProgress({ done: i + 1, total: assets.length });
      }
      await attach.mutateAsync(uploaded);
    } catch {
      setError(t('stock.uploadFailed'));
    } finally {
      setBusy(false);
      setProgress(null);
    }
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
            onPress={() => setViewing({ photo: p, n: i + 1 })}
            style={styles.cell}>
            <Image source={{ uri: p.thumb_url, cacheKey: `thumb-${p.id}` }} style={styles.img} contentFit="cover" transition={150} />
          </Pressable>
        ))}
        <Pressable
          accessibilityRole="button"
          disabled={busy}
          onPress={onAdd}
          style={[styles.cell, styles.add, busy && { opacity: 0.6 }]}>
          {busy ? <ActivityIndicator color={colors.stock} /> : <PlusIcon size={26} color={colors.stock} />}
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
            <Txt weight={700} style={{ color: colors.lime }}>
              {t('stock.undo')}
            </Txt>
          </Pressable>
        </View>
      ) : null}

      <PhotoSourceSheet visible={choosing} onPick={(src) => void pick(src)} onClose={() => setChoosing(false)} />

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
                setMoving(viewing.photo);
                setViewing(null);
              }}
              style={styles.viewerBtn}>
              <Txt weight={700} style={{ color: '#fff', fontSize: 15 }}>
                {t('stock.changeColour')}
              </Txt>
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
          {viewing ? (
            <Image
              source={{ uri: viewing.photo.url, cacheKey: `photo-${viewing.photo.id}` }}
              placeholder={{ uri: viewing.photo.thumb_url, cacheKey: `thumb-${viewing.photo.id}` }}
              style={{ flex: 1 }}
              contentFit="contain"
              accessibilityLabel={t('stock.photoOf', { colour: name, n: viewing.n })}
            />
          ) : null}
        </SafeAreaView>
      </Modal>

      <PalettePicker
        visible={moving !== null}
        allowNone
        title={t('stock.moveTo')}
        exclude={[colour.key]}
        onClose={() => setMoving(null)}
        onPick={(c) => {
          if (moving) move.mutate({ photoId: moving.id, key: c.key }, { onError: () => setError(t('common.networkError')) });
          setMoving(null);
        }}
      />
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
  viewer: { flex: 1, backgroundColor: '#000' },
  viewerBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 8 },
  viewerBtn: { minHeight: 48, minWidth: 48, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 8 },
});
