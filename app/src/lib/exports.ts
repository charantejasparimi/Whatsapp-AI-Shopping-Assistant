import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { File, Directory, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { Linking, Platform } from 'react-native';

import { request } from './api';

export type ExportKind = 'stock_xlsx' | 'stock_pdf' | 'catalogue_pdf' | 'photos_zip' | 'orders_xlsx' | 'orders_pdf';
export type ExportStatus = 'queued' | 'running' | 'done' | 'failed';
export type ExportJob = {
  id: number;
  kind: ExportKind;
  status: ExportStatus;
  filename: string | null;
  bytes: number | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  url: string | null; // signed link, only when done; valid for 1 hour
};
export type ExportRequest = {
  kind: ExportKind;
  lang: 'en' | 'te';
  model_id?: number;
  orders?: 'open' | 'all';
};

const POLL_MS = 2000;
const GIVE_UP_MS = 3 * 60 * 1000;

export function useCreateExport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ExportRequest) =>
      request<Pick<ExportJob, 'id' | 'kind' | 'status'>>('/exports', { method: 'POST', json: body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['exports', 'recent'] }),
  });
}

// Polls one export every 2 s until it is done or failed. After 3 minutes it stops and says so.
export function useExportJob(id: number | null, startedAt: number | null) {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ['exports', 'job', id],
    enabled: id != null,
    queryFn: async ({ signal }) => {
      const job = await request<ExportJob>(`/exports/${id}`, { signal });
      if (job.status === 'done' || job.status === 'failed') void qc.invalidateQueries({ queryKey: ['exports', 'recent'] });
      return job;
    },
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      if (s === 'done' || s === 'failed') return false;
      if (startedAt != null && Date.now() - startedAt > GIVE_UP_MS) return false;
      return POLL_MS;
    },
  });
  // A timer marks the job as timed out 3 minutes after it started (Date.now isn't allowed during render).
  const [timedOutFor, setTimedOutFor] = useState<number | null>(null);
  useEffect(() => {
    if (startedAt == null) return;
    const timer = setTimeout(() => setTimedOutFor(startedAt), Math.max(0, GIVE_UP_MS - (Date.now() - startedAt)));
    return () => clearTimeout(timer);
  }, [startedAt]);
  const status = query.data?.status;
  const timedOut = timedOutFor != null && timedOutFor === startedAt && status !== 'done' && status !== 'failed';
  return { ...query, timedOut };
}

export function useRecentExports(limit = 10) {
  return useQuery({
    queryKey: ['exports', 'recent', limit],
    queryFn: ({ signal }) => request<ExportJob[]>(`/exports?limit=${limit}`, { signal }),
  });
}

const MIME: Record<string, string> = {
  pdf: 'application/pdf',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  zip: 'application/zip',
};

function safeName(job: ExportJob): string {
  const name = (job.filename ?? `export-${job.id}`).replace(/[^\w.\- ]+/g, '_');
  return name || `export-${job.id}`;
}

// Web: the signed link downloads the file (the server sets Content-Disposition).
// Phone: download into the app's cache, then open the share sheet (WhatsApp, Files, Drive…).
export async function openExport(job: ExportJob, mode: 'open' | 'share' = 'open'): Promise<void> {
  if (!job.url) throw new Error('not ready');
  if (Platform.OS === 'web') {
    if (typeof window !== 'undefined') window.open(job.url, '_blank', 'noopener');
    else await Linking.openURL(job.url);
    return;
  }
  const dir = new Directory(Paths.cache, 'exports');
  dir.create({ idempotent: true, intermediates: true });
  const target = new File(dir, safeName(job));
  if (target.exists) target.delete();
  const file = await File.downloadFileAsync(job.url, target);
  const ext = safeName(job).split('.').pop()?.toLowerCase() ?? '';
  const mimeType = MIME[ext] ?? file.type ?? 'application/octet-stream';

  if (mode === 'open') {
    try {
      if (await File.canPreview(file)) {
        await file.preview({ title: safeName(job) });
        return;
      }
    } catch {
      // fall through to the share sheet
    }
  }
  if (await Sharing.isAvailableAsync()) {
    await Sharing.shareAsync(file.uri, { mimeType, dialogTitle: safeName(job) });
  } else {
    await Linking.openURL(job.url);
  }
}

export function formatBytes(n: number | null | undefined): string {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}
