import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { API_URL, getHealth, type Health } from '@/lib/api';

type State =
  | { kind: 'loading' }
  | { kind: 'ok'; health: Health }
  | { kind: 'error'; message: string };

// The free Render server can take up to a minute to wake, so allow 75 s.
async function fetchState(): Promise<State> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 75_000);
  try {
    return { kind: 'ok', health: await getHealth(controller.signal) };
  } catch (e) {
    return { kind: 'error', message: e instanceof Error ? e.message : String(e) };
  } finally {
    clearTimeout(timer);
  }
}

// Phase 0 screen: proves the app reaches the API and the API reaches Neon.
// Phase 1 replaces it with the Home screen from the design (Stock and Orders cards).
export default function Index() {
  const [state, setState] = useState<State>({ kind: 'loading' });

  useEffect(() => {
    let live = true;
    fetchState().then((next) => live && setState(next));
    return () => {
      live = false;
    };
  }, []);

  const check = () => {
    setState({ kind: 'loading' });
    void fetchState().then(setState);
  };

  return (
    <SafeAreaView style={styles.screen}>
      <Text style={styles.title}>Shop Admin</Text>
      <View style={styles.card} accessibilityLiveRegion="polite">
        {state.kind === 'loading' && (
          <View style={styles.row}>
            <ActivityIndicator color="#1F5FA8" />
            <Text style={styles.muted}>Waking the server…</Text>
          </View>
        )}
        {state.kind === 'ok' && (
          <>
            <Text testID="api-status" style={[styles.status, { color: '#1E6B45' }]}>
              API ok
            </Text>
            <Text style={styles.muted}>
              Database ok · Postgres {state.health.postgres} · migration {state.health.migration ?? 'none'}
            </Text>
          </>
        )}
        {state.kind === 'error' && (
          <>
            <Text testID="api-status" style={[styles.status, { color: '#8E2A21' }]}>
              API not reachable
            </Text>
            <Text style={styles.muted}>{state.message}</Text>
          </>
        )}
        <Text style={styles.small}>{API_URL}</Text>
      </View>
      <Pressable accessibilityRole="button" onPress={check} style={styles.button}>
        <Text style={styles.buttonText}>Check again</Text>
      </Pressable>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#F5F3EE', padding: 20, gap: 16 },
  title: { fontSize: 28, fontWeight: '700', color: '#1C1B1A', marginTop: 12 },
  card: { backgroundColor: '#fff', borderColor: '#E4E0D6', borderWidth: 1, borderRadius: 16, padding: 16, gap: 6 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  status: { fontSize: 24, fontWeight: '700' },
  muted: { fontSize: 14, color: '#6A665E' },
  small: { fontSize: 12, color: '#6A665E', marginTop: 6 },
  button: {
    minHeight: 48,
    borderRadius: 14,
    backgroundColor: '#1F5FA8',
    alignItems: 'center',
    justifyContent: 'center',
  },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '700' },
});
