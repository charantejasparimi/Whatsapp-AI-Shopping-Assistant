import { Image } from 'expo-image';
import type { ImagePickerAsset } from 'expo-image-picker';
import { useRef, useState } from 'react';
import { ActivityIndicator, Platform, Pressable, StyleSheet, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { pickImages, uploadSource } from '@/lib/photos';
import { colors } from '@/theme';

import { CheckIcon, CloseIcon, PlusIcon } from './icons-extra';
import { PhotoSourceSheet } from './photo-source-sheet';
import { Txt } from './txt';

export type UploadedFile = { upload_id: number; thumb_upload_id: number; width: number; height: number };
export type DraftUpload = { id: string; asset: ImagePickerAsset; status: 'uploading' | 'done' | 'failed'; uploaded?: UploadedFile };

const MAX_PARALLEL = 2;
let nextId = 0;

// Photos start uploading the moment they are picked, two at a time, so saving is quick later.
export function useDraftUploads() {
  const [items, setItems] = useState<DraftUpload[]>([]);
  const queue = useRef<DraftUpload[]>([]);
  const running = useRef(0);
  const patch = (id: string, change: Partial<DraftUpload>) =>
    setItems((list) => list.map((p) => (p.id === id ? { ...p, ...change } : p)));
  const pump = () => {
    while (running.current < MAX_PARALLEL && queue.current.length) {
      const d = queue.current.shift()!;
      running.current += 1;
      uploadSource(d.asset)
        .then((u) =>
          patch(d.id, { status: 'done', uploaded: { upload_id: u.upload_id, thumb_upload_id: u.thumb_upload_id, width: u.width, height: u.height } }),
        )
        .catch(() => patch(d.id, { status: 'failed' }))
        .finally(() => {
          running.current -= 1;
          pump();
        });
    }
  };
  const add = (assets: ImagePickerAsset[]) => {
    const drafts = assets.map<DraftUpload>((asset) => ({ id: `u${nextId++}`, asset, status: 'uploading' }));
    setItems((list) => [...list, ...drafts]);
    queue.current.push(...drafts);
    pump();
  };
  const retry = (d: DraftUpload) => {
    patch(d.id, { status: 'uploading' });
    queue.current.push(d);
    pump();
  };
  const remove = (id: string) => {
    queue.current = queue.current.filter((d) => d.id !== id);
    setItems((list) => list.filter((p) => p.id !== id));
  };
  const clear = () => setItems([]);
  const uploading = items.filter((p) => p.status === 'uploading').length;
  const failed = items.filter((p) => p.status === 'failed').length;
  const files = items.filter((p) => p.status === 'done' && p.uploaded).map((p) => p.uploaded!);
  return { items, add, retry, remove, clear, uploading, failed, files };
}

// The camera/gallery choice (phones) or the file picker (web), returning the picked photos.
export function usePhotoPicker(onPicked: (assets: ImagePickerAsset[]) => void, onDenied: () => void) {
  const [choosing, setChoosing] = useState(false);
  const pick = async (source: 'camera' | 'gallery') => {
    setChoosing(false);
    const assets = await pickImages(source);
    if (assets === 'denied') return onDenied();
    if (assets.length) onPicked(assets);
  };
  const open = () => (Platform.OS === 'web' ? void pick('gallery') : setChoosing(true));
  const sheet = <PhotoSourceSheet visible={choosing} onPick={(s) => void pick(s)} onClose={() => setChoosing(false)} />;
  return { open, sheet };
}

// A 3-column grid of picked photos with upload state, × to remove, and an add tile.
export function UploadGrid({
  uploads,
  onAdd,
  accent = colors.orders,
  addLabel,
}: {
  uploads: ReturnType<typeof useDraftUploads>;
  onAdd: () => void;
  accent?: string;
  addLabel: string;
}) {
  const { t } = useTranslation();
  return (
    <View style={styles.grid}>
      {uploads.items.map((p, i) => (
        <View key={p.id} style={styles.cell}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={p.status === 'failed' ? t('orders.form.retryPhoto', { n: i + 1 }) : t('orders.form.photoN', { n: i + 1 })}
            disabled={p.status !== 'failed'}
            onPress={() => uploads.retry(p)}
            style={styles.tile}>
            <Image source={{ uri: p.asset.uri }} style={styles.img} contentFit="cover" />
            {p.status === 'uploading' ? (
              <View style={styles.badge}>
                <ActivityIndicator size="small" color="#fff" />
              </View>
            ) : p.status === 'done' ? (
              <View style={[styles.badge, { backgroundColor: colors.ok }]}>
                <CheckIcon size={12} color="#fff" />
              </View>
            ) : (
              <View style={styles.failed}>
                <Txt weight={700} style={{ color: '#fff', fontSize: 12, textAlign: 'center' }}>
                  {t('orders.form.failedTile')}
                </Txt>
              </View>
            )}
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={t('orders.form.removePhoto', { n: i + 1 })}
            onPress={() => uploads.remove(p.id)}
            hitSlop={8}
            style={styles.remove}>
            <CloseIcon size={14} color="#fff" />
          </Pressable>
        </View>
      ))}
      <Pressable accessibilityRole="button" onPress={onAdd} style={[styles.cell, styles.add, { borderColor: accent }]}>
        <PlusIcon size={26} color={accent} />
        <Txt weight={700} style={{ fontSize: 13, color: accent, textAlign: 'center' }}>
          {addLabel}
        </Txt>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  cell: { width: '31.5%', aspectRatio: 3 / 4 },
  tile: { flex: 1, borderRadius: 12, overflow: 'hidden', backgroundColor: colors.chip },
  img: { width: '100%', height: '100%' },
  badge: {
    position: 'absolute',
    bottom: 6,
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
  add: { borderRadius: 12, borderWidth: 2, borderStyle: 'dashed', alignItems: 'center', justifyContent: 'center', gap: 6, padding: 4 },
});
