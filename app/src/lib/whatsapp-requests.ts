import { useState } from 'react';

import { request } from './api';
import { ownerHeaders } from './owner-key';
import { rupees } from './stock';
import { usePoll, type LoadError } from './whatsapp-chats';

// Customer requests the WhatsApp assistant recorded: who wants which product.
// Held in component memory only, like chat content.

export type RequestKind = 'order' | 'interest' | 'service';
export type RequestStatus = 'new' | 'done';
export type RequestFilter = RequestStatus | 'all';

export type RequestProduct = { id: number; title: string | null; brand: string | null; price: number | null; thumb_url: string | null };

export type CustomerRequest = {
  id: number;
  kind: RequestKind;
  status: RequestStatus;
  created_at: string;
  contact: { id: number; name: string | null; phone: string };
  product: RequestProduct | null;
  colour_key: string | null;
  colour_name: string | null;
  size_label: string | null;
  price: number | null;
  quantity?: number; // pieces; older servers omit it (= 1)
  note: string | null;
};

export type RequestList = { items: CustomerRequest[]; counts: { new: number } };

const POLL_MS = 10_000;

const path = (status: RequestFilter, limit: number) => `/whatsapp/agent/requests?status=${status}&limit=${limit}`;

// Polls one filter every 10 s while `active`. Status changes made here show at once and
// are confirmed by an immediate refetch.
export function useRequests(status: RequestFilter, active: boolean, key: string) {
  const poll = usePoll<RequestList>(path(status, 50), active, key, POLL_MS);
  // Local edits apply only to the response they were made against; the next poll replaces them.
  const [local, setLocal] = useState<{ base: RequestList | null; items: Record<number, CustomerRequest> }>({ base: null, items: {} });
  const edits = local.base === poll.data ? local.items : {};
  const items = poll.data
    ? poll.data.items.map((item) => edits[item.id] ?? item).filter((item) => status === 'all' || item.status === status)
    : null;
  const remember = (item: CustomerRequest) => setLocal({ base: poll.data, items: { ...edits, [item.id]: item } });
  return { ...poll, items, count: poll.data?.counts?.new ?? null, remember };
}

export function setRequestStatus(id: number, status: RequestStatus, key: string) {
  return request<CustomerRequest>(`/whatsapp/agent/requests/${id}`, { method: 'PATCH', headers: ownerHeaders(key), json: { status }, cache: 'no-store' });
}

// Home badge: one light request per minute while Home is visible. Any error hides the badge.
export function useNewRequestCount(active: boolean, key: string): number {
  const poll = usePoll<RequestList>(path('new', 1), active, key, 60_000);
  return poll.error ? 0 : poll.data?.counts?.new ?? 0;
}

export function requestPrice(item: CustomerRequest): number | null {
  return item.price ?? item.product?.price ?? null;
}

// "× 2" when more than one piece was asked for, else null.
export function requestQuantity(item: Pick<CustomerRequest, 'quantity'>): string | null {
  const n = item.quantity;
  return typeof n === 'number' && Number.isInteger(n) && n > 1 ? `× ${n}` : null;
}

// "Blue · M × 2" (colour, size, and the quantity when more than one).
export function requestVariant(item: CustomerRequest): string {
  const qty = requestQuantity(item);
  const size = item.size_label?.trim() ? (qty ? `${item.size_label} ${qty}` : item.size_label) : qty;
  return [item.colour_name, size]
    .filter((part): part is string => !!part && String(part).trim() !== '')
    .join(' · ');
}

// "Printed Men Trunk · Blue · M × 2 · ₹86"
export function requestItemLine(item: CustomerRequest): string {
  const price = requestPrice(item);
  return [item.product?.title, requestVariant(item), price !== null ? rupees(price) : null]
    .filter((part): part is string => !!part && String(part).trim() !== '')
    .join(' · ');
}

export function contactLabel(contact: CustomerRequest['contact']) {
  return contact.name?.trim() || contact.phone;
}

// Minutes/hours/days since `value`; null when the date is unusable or older than a week.
export function ago(value: string, now = Date.now()): { unit: 'now' | 'min' | 'hour' | 'day'; n: number } | null {
  const time = new Date(value).getTime();
  if (!Number.isFinite(time)) return null;
  const minutes = Math.max(0, Math.floor((now - time) / 60_000));
  if (minutes < 1) return { unit: 'now', n: 0 };
  if (minutes < 60) return { unit: 'min', n: minutes };
  if (minutes < 60 * 24) return { unit: 'hour', n: Math.floor(minutes / 60) };
  if (minutes < 60 * 24 * 7) return { unit: 'day', n: Math.floor(minutes / (60 * 24)) };
  return null;
}

export type { LoadError };
