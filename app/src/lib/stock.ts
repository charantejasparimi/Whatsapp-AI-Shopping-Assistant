import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';

import { request } from './api';

export type PaletteColour = { key: string; name_en: string; name_te: string; hex: string };
export type Size = { label: string; qty: number; low: boolean };
export type Photo = { id: number; url: string; thumb_url: string; width: number; height: number };
// `untagged` is the "No colour" group: photos uploaded without choosing a colour.
export type Colour = PaletteColour & { id: number; sizes: Size[]; pieces: number; photos: Photo[]; untagged: boolean };
export type Brand = { id: number; name_en: string; name_te: string | null };
export type StockOption = {
  id: number;
  kind: 'audience' | 'category' | 'fabric';
  name_en: string;
  name_te: string | null;
  audience_id: number | null;
  active: boolean;
  sort: number;
  sizes?: string[] | null; // clothing types: owner-chosen size buttons; null = automatic
};
export type NewStockOption = Pick<StockOption, 'kind' | 'name_en'> & Partial<Pick<StockOption, 'name_te' | 'audience_id'>>;
export type StockModel = {
  id: number;
  brand: Brand | null;
  audience_id: number | null;
  category_id: number | null;
  audience: StockOption | null;
  category: StockOption | null;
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
  brand: string | null;
  audience_id: number | null;
  category_id: number | null;
  code: string | null;
  title_en: string;
  title_te: string | null;
  fabric: string | null;
  price: string | null;
  low_stock_threshold: number;
};
export type NewColour = { key: string; sizes: { label: string; qty: number }[] };
// An uploaded photo to attach. colour_key null = "No colour".
export type NewPhoto = { upload_id: number; thumb_upload_id: number; width: number; height: number; colour_key: string | null };

// The "No colour" group. Not in the palette; the server keeps such photos under this key.
export const UNTAGGED: PaletteColour = { key: 'untagged', name_en: 'No colour', name_te: 'రంగు ఇవ్వలేదు', hex: '#D8D3C7' };

export const SIZE_PRESETS = ['S', 'M', 'L', 'XL', '2XL', '3XL', '28', '30', '32', '34', '36'];

const keys = {
  all: ['stock'] as const,
  list: (f: ListFilter) => ['stock', 'list', f] as const,
  model: (id: number) => ['stock', 'model', id] as const,
  summary: ['stock', 'summary'] as const,
  brands: ['stock', 'brands'] as const,
  palette: ['stock', 'palette'] as const,
  options: ['stock', 'options'] as const,
};

export type ListFilter = { q: string; brandId: number | null; low: boolean; audienceId?: number | null; categoryId?: number | null };

function qs(f: ListFilter): string {
  const p = new URLSearchParams();
  if (f.q.trim()) p.set('q', f.q.trim());
  if (f.brandId != null) p.set('brand_id', String(f.brandId));
  if (f.low) p.set('low', 'true');
  if (f.audienceId != null) p.set('audience_id', String(f.audienceId));
  if (f.categoryId != null) p.set('category_id', String(f.categoryId));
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

export const stockOptionName = (option: Pick<StockOption, 'name_en' | 'name_te'>, lang: string) =>
  lang === 'te' && option.name_te ? option.name_te : option.name_en;

export const useStockOptions = () =>
  useQuery({
    queryKey: keys.options,
    queryFn: ({ signal }) => request<StockOption[]>('/stock/options', { signal }),
  });

function settleOption(qc: QueryClient, option: StockOption) {
  qc.setQueryData<StockOption[]>(keys.options, (old) => {
    const others = (old ?? []).filter((item) => item.id !== option.id);
    return [...others, option].sort((a, b) => a.sort - b.sort || a.id - b.id);
  });
  void qc.invalidateQueries({ queryKey: keys.options });
  void qc.invalidateQueries({ queryKey: ['stock', 'list'] });
  void qc.invalidateQueries({ queryKey: ['stock', 'model'] });
}

export function useCreateStockOption() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: NewStockOption) => request<StockOption>('/stock/options', { method: 'POST', json: body }),
    onSuccess: (option) => settleOption(qc, option),
  });
}

export function useUpdateStockOption() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number } & Partial<Pick<StockOption, 'name_en' | 'name_te' | 'active' | 'sort'>>) =>
      request<StockOption>(`/stock/options/${id}`, { method: 'PATCH', json: body }),
    onSuccess: (option) => settleOption(qc, option),
  });
}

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
    mutationFn: (body: ModelFields & { colours: NewColour[]; photos: NewPhoto[] }) =>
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

// Add uploaded photos to an existing model, each to its colour (or "No colour").
export function useAddModelPhotos(modelId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (photos: NewPhoto[]) =>
      request<StockModel>(`/stock/models/${modelId}/photos`, { method: 'POST', json: { photos } }),
    onSuccess: (m) => settle(qc, m),
  });
}

// Move one photo to another colour; the server creates the colour on the model if needed.
export function useMovePhoto(modelId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ photoId, key }: { photoId: number; key: string }) =>
      request<StockModel>(`/stock/photos/${photoId}/colour`, { method: 'POST', json: { key } }),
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
