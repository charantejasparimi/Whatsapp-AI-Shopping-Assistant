import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { AppState } from 'react-native';

import { ApiError, request } from './api';
import { ownerHeaders } from './owner-key';

// Chat content stays in component memory: plain hooks, no React Query, nothing persisted.

export type ChatState = 'idle' | 'language' | 'choice' | 'assistant' | 'human';
export type ChatLanguage = 'en' | 'te' | 'tenglish';
export type Delivery = 'received' | 'pending' | 'sent' | 'failed';

export type ChatMessage = {
  id: string;
  direction: 'in' | 'out' | 'owner';
  text: string;
  created_at: string;
  source?: 'live' | 'history';
  delivery?: Delivery;
  quoted_text?: string | null;
  is_forwarded?: boolean;
  product_ids?: number[];
  self_chat?: boolean;
  // Present on simulator messages only.
  reply_to_id?: string | null;
  image?: ChatImage | null;
};

export type ChatImage = { url?: string | null; caption?: string | null; product_id?: number | null; colour_key?: string | null };

export type ChatProduct = { title: string | null; thumb_url: string | null };

export type ChatHistory = {
  messages: ChatMessage[];
  state: ChatState;
  history_available: boolean;
  // Additions from the v2 API. Older servers omit them, so every one is optional.
  expired?: boolean;
  language?: ChatLanguage | null;
  agent_enabled?: boolean;
  contact_enabled?: boolean;
  products?: Record<string, ChatProduct>;
};

export type ChatContact = { id: number; phone: string; name: string | null; enabled: boolean };

export type ReadinessItem = { id: number; title: string | null; missing: string[] };
export type Readiness = { items: ReadinessItem[]; total: number };

export type SimMessage = {
  id: string;
  direction: 'in' | 'out';
  text: string;
  created_at: string;
  reply_to_id?: string | null;
  product_ids?: number[];
  image?: ChatImage | null;
};
export type SimCatalogue = 'synthetic' | 'shop';
export type SimulateIn = {
  text: string;
  reply_to_id?: string | null;
  is_forwarded?: boolean;
  stage: ChatState;
  state: Record<string, unknown>;
  messages: SimMessage[];
  catalogue: SimCatalogue;
};
export type SimulateOut = {
  stage: ChatState;
  state: Record<string, unknown>;
  messages: SimMessage[];
  action: string;
  resolved_by: 'rule' | 'model' | 'fallback';
  provider_error: string | null;
  shown_product_ids: number[];
  handover: boolean;
};

export type LoadError = 'key' | 'denied' | 'unavailable' | 'network';

export function errorKind(error: unknown): LoadError {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'key';
    if (error.status === 403) return 'denied';
    if (error.status === 404 || error.status === 405 || error.status === 501 || error.status === 503) return 'unavailable';
  }
  return 'network';
}

// True only while the screen is focused and the app is in the foreground.
export function useScreenActive(): boolean {
  const [focused, setFocused] = useState(false);
  const [foreground, setForeground] = useState(AppState.currentState !== 'background');
  useFocusEffect(useCallback(() => { setFocused(true); return () => setFocused(false); }, []));
  useEffect(() => {
    const listener = AppState.addEventListener('change', (state) => setForeground(state === 'active'));
    return () => listener.remove();
  }, []);
  return focused && foreground;
}

export type Poll<T> = { data: T | null; error: LoadError | null; loading: boolean; retry: () => void };

// Polls `path` every `interval` ms while `active`. Clears data when the path or key changes.
export function usePoll<T>(path: string | null, active: boolean, key: string, interval = 3000): Poll<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<LoadError | null>(null);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    queueMicrotask(() => { setData(null); setError(null); setLoading(true); });
  }, [path, key]);
  useEffect(() => {
    if (!active || !path) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const load = async () => {
      try {
        const next = await request<T>(path, { headers: ownerHeaders(key), signal: controller.signal, cache: 'no-store' });
        if (live) { setData(next); setError(null); }
      } catch (e) {
        if (!live) return;
        const kind = errorKind(e);
        setError(kind);
        // Access problems need the owner; stop polling until they act.
        if (kind === 'key' || kind === 'denied') { setData(null); setLoading(false); return; }
      }
      if (live) { setLoading(false); timer = setTimeout(() => void load(), interval); }
    };
    void load();
    return () => { live = false; controller.abort(); clearTimeout(timer); };
  }, [path, active, key, interval, refresh]);
  return { data, error, loading, retry: () => setRefresh((n) => n + 1) };
}

export function useChatContacts(active: boolean, key: string) {
  const poll = usePoll<{ contacts: ChatContact[] }>('/whatsapp/contacts', active, key);
  return { ...poll, contacts: poll.data?.contacts ?? null };
}

export function useChatHistory(id: number | null, active: boolean, key: string) {
  return usePoll<ChatHistory>(id === null ? null : `/whatsapp/agent/history/${id}`, active, key);
}

// The readiness list changes rarely, so refresh it once a minute.
export function useReadiness(active: boolean, key: string) {
  return usePoll<Readiness>('/whatsapp/agent/catalogue-readiness', active, key, 60_000);
}

export function simulate(body: SimulateIn, key: string, signal?: AbortSignal) {
  return request<SimulateOut>('/whatsapp/agent/simulate', { method: 'POST', headers: ownerHeaders(key), json: body, signal, cache: 'no-store' });
}

// Makes the assistant available for the next eligible message. Sends nothing.
export function resume(id: number, key: string) {
  return request<{ state: ChatState }>(`/whatsapp/agent/resume/${id}`, { method: 'POST', headers: ownerHeaders(key), cache: 'no-store' });
}

export function localeFor(lang: string) {
  return lang === 'te' ? 'te-IN' : 'en-IN';
}

export function messageTime(value: string, lang: string) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleTimeString(localeFor(lang), { hour: 'numeric', minute: '2-digit' }) : '';
}

export function messageDay(value: string, lang: string) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleDateString(localeFor(lang), { day: 'numeric', month: 'short', year: 'numeric' }) : '';
}
