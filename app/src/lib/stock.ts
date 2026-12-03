import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';

import { request } from './api';

export type PaletteColour = { key: string; name_en: string; name_te: string; hex: string };
export type Size = { label: string; qty: number; low: boolean };
export type Photo = { id: number; url: string; thumb_url: string; width: number; height: number };
export type Colour = PaletteColour & { id: number; sizes: Size[]; pieces: number; photos: Photo[] };
export type Brand = { id: number; name_en: string; name_te: string | null };
export type StockModel = {
  id: number;
  brand: Brand;
  code: string | null;
  title_en: string;
  title_te: string | null;
  fabric: string | null;
  price: number | null;
  low_stock_threshold: number;
  archived: boolean;
  colours: Colour[];
  pieces: number;
  low: boolean;
  sizes: string[];
  cover: Photo | null;
};
export type Summary = { models: number; pieces: number; low_models: number };
export type ModelFields = {
  brand: string;
  code: string | null;
  title_en: string;
  title_te: string | null;
  fabric: string | null;
  price: string | null;
  low_stock_threshold: number;
};
export type NewColour = { key: string; sizes: { label: string; qty: number }[] };

export const SIZE_PRESETS = ['S', 'M', 'L', 'XL', '2XL', '3XL', '28', '30', '32', '34', '36'];

const keys = {
  all: ['stock'] as const,
  list: (f: ListFilter) => ['stock', 'list', f] as const,
  model: (id: number) => ['stock', 'model', id] as const,
  summary: ['stock', 'summary'] as const,
  brands: ['stock', 'brands'] as const,
  palette: ['stock', 'palette'] as const,
};

export type ListFilter = { q: string; brandId: number | null; low: boolean };

function qs(f: ListFilter): string {
  const p = new URLSearchParams();
  if (f.q.trim()) p.set('q', f.q.trim());
  if (f.brandId != null) p.set('brand_id', String(f.brandId));
  if (f.low) p.set('low', 'true');
  const s = p.toString();
  return s ? `?${s}` : '';
}

export const useModels = (f: ListFilter) =>
  useQuery({
    queryKey: keys.list(f),
    queryFn: ({ signal }) => request<StockModel[]>(`/stock/models${qs(f)}`, { signal }),
    placeholderData: keepPreviousData,
  });

export const useModel = (id: number) =>
  useQuery({ queryKey: keys.model(id), queryFn: ({ signal }) => request<StockModel>(`/stock/models/${id}`, { signal }) });

export const useSummary = () =>
  useQuery({ queryKey: keys.summary, queryFn: ({ signal }) => request<Summary>('/stock/summary', { signal }) });

export const useBrands = () =>
  useQuery({ queryKey: keys.brands, queryFn: ({ signal }) => request<Brand[]>('/stock/brands', { signal }) });

export const usePalette = () =>
  useQuery({
    queryKey: keys.palette,
    queryFn: ({ signal }) => request<PaletteColour[]>('/stock/palette', { signal }),
    staleTime: Infinity,
  });

// After any write: put the fresh model in the cache and refetch lists and counts.
function settle(qc: QueryClient, m: StockModel) {
  qc.setQueryData(keys.model(m.id), m);
  void qc.invalidateQueries({ queryKey: ['stock', 'list'] });
  void qc.invalidateQueries({ queryKey: keys.summary });
  void qc.invalidateQueries({ queryKey: keys.brands });
}

export function useCreateModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ModelFields & { colours: NewColour[]; raw_text?: string | null }) =>
      request<StockModel>('/stock/models', { method: 'POST', json: body }),
    onSuccess: (m) => settle(qc, m),
  });
}

export function useUpdateModel(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<ModelFields>) => request<StockModel>(`/stock/models/${id}`, { method: 'PATCH', json: body }),
    onSuccess: (m) => settle(qc, m),
  });
}

export function useArchive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, restore }: { id: number; restore?: boolean }) =>
      request<StockModel>(`/stock/models/${id}/${restore ? 'restore' : 'archive'}`, { method: 'POST' }),
    onSuccess: (m) => settle(qc, m),
  });
}

export function useAddColour(modelId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: NewColour) => request<StockModel>(`/stock/models/${modelId}/colours`, { method: 'POST', json: body }),
    onSuccess: (m) => settle(qc, m),
  });
}

export function useAddSize(modelId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ colourId, label }: { colourId: number; label: string }) =>
      request<StockModel>(`/stock/colours/${colourId}/sizes`, { method: 'POST', json: { label, qty: 0 } }),
    onSuccess: (m) => {
      if (m.id === modelId) settle(qc, m);
    },
  });
}

// The +/- buttons: the number changes on screen at once; the server confirms in the background.
// If the server refuses (e.g. it would go below zero), the screen is put back and the error shown.
export function useAdjust(modelId: number) {
  const qc = useQueryClient();
  const bump = (colourId: number, label: string, delta: number) =>
    qc.setQueryData<StockModel>(keys.model(modelId), (m) =>
      m
        ? {
            ...m,
            colours: m.colours.map((c) =>
              c.id !== colourId
                ? c
                : {
                    ...c,
                    sizes: c.sizes.map((s) =>
                      s.label !== label ? s : { ...s, qty: s.qty + delta, low: s.qty + delta <= m.low_stock_threshold },
                    ),
                    pieces: c.pieces + delta,
                  },
            ),
            pieces: m.pieces + delta,
          }
        : m,
    );

  return useMutation({
    mutationKey: ['stock', 'adjust', modelId],
    mutationFn: (v: { colourId: number; label: string; delta: number }) =>
      request<{ qty: number }>('/stock/adjust', {
        method: 'POST',
        json: { colour_id: v.colourId, size_label: v.label, delta: v.delta },
      }),
    onMutate: async (v) => {
      await qc.cancelQueries({ queryKey: keys.model(modelId) });
      bump(v.colourId, v.label, v.delta);
    },
    onError: (_e, v) => bump(v.colourId, v.label, -v.delta),
    onSettled: () => {
      // Refetch once the last tap in a burst has been saved.
      if (qc.isMutating({ mutationKey: ['stock', 'adjust', modelId] }) === 1) {
        void qc.invalidateQueries({ queryKey: keys.model(modelId) });
        void qc.invalidateQueries({ queryKey: ['stock', 'list'] });
        void qc.invalidateQueries({ queryKey: keys.summary });
      }
    },
  });
}

// Names in the chosen language, falling back to English when Telugu hasn't been entered.
export const titleOf = (m: Pick<StockModel, 'title_en' | 'title_te'>, lang: string) =>
  lang === 'te' && m.title_te ? m.title_te : m.title_en;
export const colourName = (c: PaletteColour, lang: string) => (lang === 'te' ? c.name_te : c.name_en);
export const rupees = (n: number) => `₹${n.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
