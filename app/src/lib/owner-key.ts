import { useSyncExternalStore } from 'react';

// The WhatsApp owner access key lives only in this module's memory, so the WhatsApp
// and Chats screens share one unlock. It is never persisted and is gone on reload.
let current = '';
const listeners = new Set<() => void>();

export function setOwnerKey(value: string) {
  const next = value.trim();
  if (next === current) return;
  current = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

const snapshot = () => current;

export function useOwnerKey(): string {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

export function ownerHeaders(key: string): Record<string, string> {
  return key ? { 'X-WhatsApp-Admin-Key': key } : {};
}
