import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, request } from './api';

export type PairingStatus = {
  status: 'disconnected' | 'connecting' | 'qr' | 'connected' | 'reconnecting' | 'logged_out' | 'unavailable' | 'error';
  qr_data_url: string | null;
  qr_expires_at: string | null;
  phone: string | null;
  last_error: string | null;
  auto_replies_enabled: boolean;
};

// Pairing data and owner keys stay in this screen's memory, outside persisted/global query caches.
export function useWhatsAppPairing(active: boolean, accessKey: string) {
  const [data, setData] = useState<PairingStatus | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [refreshId, setRefreshId] = useState(0);
  const epoch = useRef(0);
  const busy = useRef(false);
  const pending = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; pending.current?.abort(); };
  }, []);
  useEffect(() => {
    if (!active) { pending.current?.abort(); return; }
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    epoch.current++;
    queueMicrotask(() => { if (live) { setData(null); setError(null); setLoading(true); } });
    const poll = async () => {
      const version = epoch.current;
      try {
        const result = await request<PairingStatus>('/whatsapp/status', {
          cache: 'no-store', signal: controller.signal,
          headers: accessKey ? { 'X-WhatsApp-Admin-Key': accessKey } : {},
        });
        if (live && version === epoch.current && !busy.current) { setData(result); setError(null); }
      } catch (e) {
        if (live && version === epoch.current && !busy.current) { setData(null); setError(e instanceof ApiError ? e : new ApiError(0, 'network')); }
      } finally {
        if (live) { setLoading(false); timer = setTimeout(() => void poll(), 3000); }
      }
    };
    void poll();
    return () => { live = false; controller.abort(); clearTimeout(timer); };
  }, [active, accessKey, refreshId]);
  const connect = useCallback(async () => {
    if (busy.current || !active) return;
    busy.current = true; epoch.current++; const version = epoch.current;
    setConnecting(true); setError(null);
    const controller = new AbortController(); pending.current = controller;
    try {
      const result = await request<PairingStatus>('/whatsapp/connect', {
        method: 'POST', cache: 'no-store', signal: controller.signal,
        headers: accessKey ? { 'X-WhatsApp-Admin-Key': accessKey } : {},
      });
      if (mounted.current && version === epoch.current) setData(result);
    } catch (e) {
      if (mounted.current && version === epoch.current) { setData(null); setError(e instanceof ApiError ? e : new ApiError(0, 'network')); }
    } finally {
      busy.current = false;
      if (mounted.current) setConnecting(false);
    }
  }, [active, accessKey]);
  return { data, error, loading, connecting, connect, retry: () => setRefreshId((n) => n + 1) };
}
