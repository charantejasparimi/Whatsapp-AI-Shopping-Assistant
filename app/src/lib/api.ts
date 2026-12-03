// The only client-side setting. Secrets never live in the app.
// Phone on the same Wi-Fi: set EXPO_PUBLIC_API_URL to http://<laptop LAN IP>:8000 in app/.env.
export const API_URL = (process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000').replace(/\/$/, '');

export type Health = {
  status: 'ok';
  database: 'ok';
  migration: string | null;
  postgres: string;
};

export async function getHealth(signal?: AbortSignal): Promise<Health> {
  const res = await fetch(`${API_URL}/health`, { signal });
  if (!res.ok) {
    throw new Error(`API returned ${res.status}`);
  }
  return (await res.json()) as Health;
}
