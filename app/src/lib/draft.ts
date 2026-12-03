import { request } from './api';
import type { NewPhoto } from './stock';
import { prefs } from './storage';

// An unfinished "Add model" kept on the device, so a refresh, a crash or going back loses nothing.
// Photos are kept as their server upload ids (the files are already in the bucket), never as
// temporary browser blob links, which don't survive a reload.
export const DRAFT_KEY = 'stock-new-draft';
export const DRAFT_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

export type GroupDraft = { key: string; sizes: { label: string; qty: number }[] };

export type StockDraft = {
  v: 1;
  savedAt: number;
  values: Record<string, string>;
  checks?: string[];
  groups: GroupDraft[];
  photos: NewPhoto[];
};

export async function loadDraft(): Promise<StockDraft | null> {
  try {
    const raw = await prefs.get(DRAFT_KEY);
    if (!raw) return null;
    const d = JSON.parse(raw) as StockDraft;
    if (d?.v !== 1 || typeof d.savedAt !== 'number') return null;
    if (Date.now() - d.savedAt > DRAFT_MAX_AGE_MS) {
      await clearDraft();
      return null;
    }
    return d;
  } catch {
    return null;
  }
}

export async function saveDraft(d: Omit<StockDraft, 'v' | 'savedAt'>): Promise<void> {
  try {
    await prefs.set(DRAFT_KEY, JSON.stringify({ v: 1, savedAt: Date.now(), ...d } satisfies StockDraft));
  } catch {
    // Storage full or blocked: the form keeps working, only recovery is lost.
  }
}

export async function clearDraft(): Promise<void> {
  try {
    await prefs.remove(DRAFT_KEY);
  } catch {
    // Nothing to do.
  }
}

export type UploadPreview = { upload_id: number; url: string; exists: boolean };

// Signed links for a draft's uploads that are still unattached. Missing ids were used or expired.
export const previewUploads = (ids: number[]) =>
  request<UploadPreview[]>(`/uploads/preview?ids=${ids.join(',')}`);
