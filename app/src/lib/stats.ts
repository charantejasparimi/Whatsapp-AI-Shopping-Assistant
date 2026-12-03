import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { request } from './api';
import type { OrderType } from './orders';

export type DueSoon = {
  id: number;
  type: OrderType;
  title: string;
  customer_name: string;
  due_date: string;
  balance: number;
  overdue: boolean;
};

export type OrderStats = {
  month: string; // YYYY-MM
  months: string[]; // newest first
  to_collect: { amount: number; orders: number };
  orders_created: number;
  order_value: number;
  received: number;
  by_status: { new: number; in_work: number; ready: number; delivered: number };
  by_type: { type: OrderType; orders: number; value: number }[];
  due_soon: DueSoon[];
};

// month null = the server's current month.
export const useOrderStats = (month: string | null) =>
  useQuery({
    queryKey: ['stats', 'orders', month],
    queryFn: ({ signal }) => request<OrderStats>(`/stats/orders${month ? `?month=${month}` : ''}`, { signal }),
    placeholderData: keepPreviousData,
  });

// "December 2026" / "డిసెంబర్ 2026"
export function monthLabel(ym: string, lang: string): string {
  const [y, m] = ym.split('-').map(Number);
  return new Intl.DateTimeFormat(lang === 'te' ? 'te-IN' : 'en-IN', { month: 'long', year: 'numeric' }).format(new Date(y, m - 1, 1));
}

export function monthOnly(ym: string, lang: string): string {
  const [y, m] = ym.split('-').map(Number);
  return new Intl.DateTimeFormat(lang === 'te' ? 'te-IN' : 'en-IN', { month: 'long' }).format(new Date(y, m - 1, 1));
}

// Days from today to a YYYY-MM-DD date (0 = today, negative = past).
export function daysUntil(iso: string): number {
  const [y, m, d] = iso.split('-').map(Number);
  const now = new Date();
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((Date.UTC(y, m - 1, d) - today) / 86_400_000);
}
