import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';

import { request } from './api';

export type OrderType = 'tailoring' | 'printing';
export type OrderStatus = 'new' | 'measuring' | 'stitching' | 'design' | 'printing' | 'ready' | 'delivered';

export const STEPS: Record<OrderType, OrderStatus[]> = {
  tailoring: ['new', 'measuring', 'stitching', 'ready', 'delivered'],
  printing: ['new', 'design', 'printing', 'ready', 'delivered'],
};

// Pill colours from the design: new = red, in progress = blue, ready/delivered = green.
export function statusColours(s: OrderStatus): { bg: string; fg: string } {
  if (s === 'new') return { bg: '#F8E4E1', fg: '#8E2A21' };
  if (s === 'ready' || s === 'delivered') return { bg: '#DDF0E4', fg: '#1E6B45' };
  return { bg: '#E1ECF7', fg: '#174A85' };
}

export type Customer = { id: number; name: string; phone: string | null; address: string | null };
export type OrderRow = {
  id: number;
  type: OrderType;
  title: string;
  status: OrderStatus;
  due_date: string | null;
  customer: { id: number; name: string; phone: string | null; address?: string | null };
  total: number | null;
  paid: number;
  balance: number;
  item_count: number;
  cover_thumb_url: string | null;
  overdue: boolean;
};
export type Payment = { id: number; amount: number; note: string | null; paid_at: string };
export type OrderFile = { id: number; url: string; thumb_url: string; width: number; height: number };
export type SizeItem = { size_label: string; qty: number };
export type OrderDetail = OrderRow & {
  colour: string | null;
  notes: string | null;
  measurements: Record<string, string> | null;
  measure_unit: 'in' | 'cm' | null;
  items: SizeItem[];
  payments: Payment[];
  files: OrderFile[];
  history: { status: OrderStatus; at: string }[];
  steps: OrderStatus[];
  archived: boolean;
  created_at: string;
};
export type OrderSummary = { tailoring_open: number; printing_open: number; new: number; due_this_week: number; to_collect: number };
export type NewFile = { upload_id: number; thumb_upload_id: number; width: number; height: number };
export type OrderInput = {
  type: OrderType;
  customer: { id?: number; name: string; phone?: string | null; address?: string | null };
  title: string;
  due_date?: string | null;
  total?: number | null;
  colour?: string | null;
  notes?: string | null;
  measurements?: Record<string, string> | null;
  measure_unit?: 'in' | 'cm';
  items?: SizeItem[];
  advance?: number | null;
  files?: NewFile[];
};
export type OrderFilter = { type: OrderType; q: string };

const keys = {
  list: (f: OrderFilter) => ['orders', 'list', f] as const,
  order: (id: number) => ['orders', 'order', id] as const,
  summary: ['orders', 'summary'] as const,
  customers: (q: string) => ['orders', 'customers', q] as const,
};

export const useOrders = (f: OrderFilter) =>
  useQuery({
    queryKey: keys.list(f),
    queryFn: ({ signal }) => {
      const p = new URLSearchParams({ type: f.type, open: 'true' });
      if (f.q.trim()) p.set('q', f.q.trim());
      return request<OrderRow[]>(`/orders?${p.toString()}`, { signal });
    },
    placeholderData: keepPreviousData,
  });

export const useOrder = (id: number) =>
  useQuery({ queryKey: keys.order(id), queryFn: ({ signal }) => request<OrderDetail>(`/orders/${id}`, { signal }) });

export const useOrderSummary = () =>
  useQuery({ queryKey: keys.summary, queryFn: ({ signal }) => request<OrderSummary>('/orders/summary', { signal }) });

// Matching customers while typing a name or phone (at least 2 characters).
export const useCustomers = (q: string) =>
  useQuery({
    queryKey: keys.customers(q.trim()),
    queryFn: ({ signal }) => request<Customer[]>(`/customers?q=${encodeURIComponent(q.trim())}`, { signal }),
    enabled: q.trim().length >= 2,
    staleTime: 30_000,
  });

function settle(qc: QueryClient, o: OrderDetail) {
  qc.setQueryData(keys.order(o.id), o);
  void qc.invalidateQueries({ queryKey: ['orders', 'list'] });
  void qc.invalidateQueries({ queryKey: keys.summary });
  void qc.invalidateQueries({ queryKey: ['stats'] });
}

export function useCreateOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: OrderInput) => request<OrderDetail>('/orders', { method: 'POST', json: body }),
    onSuccess: (o) => {
      settle(qc, o);
      void qc.invalidateQueries({ queryKey: ['orders', 'customers'] });
    },
  });
}

export function useUpdateOrder(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<Omit<OrderInput, 'type' | 'advance' | 'files'>>) =>
      request<OrderDetail>(`/orders/${id}`, { method: 'PATCH', json: body }),
    onSuccess: (o) => settle(qc, o),
  });
}

// The status stepper changes at once on screen; the server confirms in the background.
export function useSetStatus(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (status: OrderStatus) => request<OrderDetail>(`/orders/${id}/status`, { method: 'POST', json: { status } }),
    onMutate: async (status) => {
      await qc.cancelQueries({ queryKey: keys.order(id) });
      const before = qc.getQueryData<OrderDetail>(keys.order(id));
      if (before) qc.setQueryData<OrderDetail>(keys.order(id), { ...before, status });
      return { before };
    },
    onError: (_e, _s, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.order(id), ctx.before);
    },
    onSuccess: (o) => settle(qc, o),
  });
}

export function useAddPayment(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { amount: number; note?: string | null }) =>
      request<OrderDetail>(`/orders/${id}/payments`, { method: 'POST', json: body }),
    onSuccess: (o) => settle(qc, o),
  });
}

export function useRemovePayment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ paymentId, restore }: { paymentId: number; restore?: boolean }) =>
      request<OrderDetail>(`/orders/payments/${paymentId}/${restore ? 'restore' : 'remove'}`, { method: 'POST' }),
    onSuccess: (o) => settle(qc, o),
  });
}

export function useAddOrderFiles(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (files: NewFile[]) => request<OrderDetail>(`/orders/${id}/files`, { method: 'POST', json: { files } }),
    onSuccess: (o) => settle(qc, o),
  });
}

export function useRemoveOrderFile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ fileId, restore }: { fileId: number; restore?: boolean }) =>
      request<OrderDetail>(`/orders/files/${fileId}/${restore ? 'restore' : 'remove'}`, { method: 'POST' }),
    onSuccess: (o) => settle(qc, o),
  });
}

export function useArchiveOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, restore }: { id: number; restore?: boolean }) =>
      request<OrderDetail>(`/orders/${id}/${restore ? 'restore' : 'archive'}`, { method: 'POST' }),
    onSuccess: (o) => settle(qc, o),
  });
}

// --- dates: the API uses YYYY-MM-DD; the owner types DD/MM/YYYY --------------------------------
const pad = (n: number) => String(n).padStart(2, '0');
export const isoDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const addDays = (n: number) => {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return isoDate(d);
};
export function fromDisplay(s: string): string | null {
  const m = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(s.trim());
  if (!m) return null;
  const [d, mo, y] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const date = new Date(y, mo - 1, d);
  if (date.getFullYear() !== y || date.getMonth() !== mo - 1 || date.getDate() !== d) return null;
  return isoDate(date);
}
export function toDisplay(iso: string | null): string {
  if (!iso) return '';
  const [y, m, d] = iso.split('-');
  return `${d}/${m}/${y}`;
}
// "18 Dec" / "18 డిసెం"
export function shortDate(iso: string | null, lang: string): string {
  if (!iso) return '';
  const [y, m, d] = iso.split('-').map(Number);
  return new Intl.DateTimeFormat(lang === 'te' ? 'te-IN' : 'en-IN', { day: 'numeric', month: 'short' }).format(new Date(y, m - 1, d));
}

// "98765 43210"
export const showPhone = (p: string | null) => (p && p.length === 10 ? `${p.slice(0, 5)} ${p.slice(5)}` : (p ?? ''));
export function tenDigits(raw: string): string {
  let d = raw.replace(/\D/g, '');
  if (d.length === 12 && d.startsWith('91')) d = d.slice(2);
  else if (d.length === 11 && d.startsWith('0')) d = d.slice(1);
  return d;
}
