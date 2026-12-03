import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import type { ImagePickerAsset } from 'expo-image-picker';

import { ApiError, request } from './api';
import type { StockModel } from './stock';

// Open the camera (one photo) or the gallery (up to 20 at once). Returns [] if cancelled,
// or 'denied' if the camera permission was refused.
export async function pickImages(source: 'camera' | 'gallery'): Promise<ImagePickerAsset[] | 'denied'> {
  if (source === 'camera') {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) return 'denied';
  }
  const opts: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 1, exif: false };
  const result =
    source === 'camera'
      ? await ImagePicker.launchCameraAsync(opts)
      : await ImagePicker.launchImageLibraryAsync({ ...opts, allowsMultipleSelection: true, selectionLimit: 20 });
  return result.canceled ? [] : result.assets;
}

// Photos are shrunk on the phone before upload: 1600 px on the long side as JPEG 0.75,
// plus a 400 px thumbnail for lists. Most photos land well under 400 KB.
const MAIN_PX = 1600;
const THUMB_PX = 400;
const TARGET_BYTES = 400_000;
const QUALITIES = [0.75, 0.65, 0.55, 0.45];

type Encoded = { blob: Blob; width: number; height: number };

async function encode(uri: string, srcW: number, srcH: number, maxPx: number, quality: number): Promise<Encoded> {
  const ctx = ImageManipulator.manipulate(uri);
  if (Math.max(srcW, srcH) > maxPx) {
    ctx.resize(srcW >= srcH ? { width: maxPx } : { height: maxPx });
  }
  const ref = await ctx.renderAsync();
  const saved = await ref.saveAsync({ compress: quality, format: SaveFormat.JPEG });
  const blob = await (await fetch(saved.uri)).blob();
  return { blob, width: saved.width, height: saved.height };
}

export async function compressPhoto(asset: Pick<ImagePickerAsset, 'uri' | 'width' | 'height'>) {
  let main: Encoded | null = null;
  for (const q of QUALITIES) {
    main = await encode(asset.uri, asset.width, asset.height, MAIN_PX, q);
    if (main.blob.size <= TARGET_BYTES) break;
  }
  const thumb = await encode(asset.uri, asset.width, asset.height, THUMB_PX, 0.7);
  return { main: main!, thumb };
}

export type Presigned = { upload_id: number; thumb_upload_id: number; put_url: string; thumb_put_url: string; content_type: string };

async function put(url: string, blob: Blob, contentType: string) {
  let res: Response;
  try {
    res = await fetch(url, { method: 'PUT', body: blob, headers: { 'Content-Type': contentType } });
  } catch {
    throw new ApiError(0, 'network');
  }
  if (!res.ok) throw new ApiError(res.status, 'upload failed');
}

// Shrink, upload both files straight to the bucket, then attach them to the colour.
export async function uploadSource(asset: Pick<ImagePickerAsset, 'uri' | 'width' | 'height'>) {
  const { main, thumb } = await compressPhoto(asset);
  const up = await request<Presigned>('/uploads/photo', {
    method: 'POST',
    json: { bytes: main.blob.size, thumb_bytes: thumb.blob.size },
  });
  await Promise.all([put(up.put_url, main.blob, up.content_type), put(up.thumb_put_url, thumb.blob, up.content_type)]);
  return { ...up, width: main.width, height: main.height };
}

function settle(qc: ReturnType<typeof useQueryClient>, m: StockModel) {
  qc.setQueryData(['stock', 'model', m.id], m);
  void qc.invalidateQueries({ queryKey: ['stock', 'list'] });
}

export function useRemovePhoto(modelId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ photoId, restore }: { photoId: number; restore?: boolean }) =>
      request<StockModel>(`/stock/photos/${photoId}/${restore ? 'restore' : 'remove'}`, { method: 'POST' }),
    onSuccess: (m) => {
      if (m.id === modelId) settle(qc, m);
    },
  });
}
