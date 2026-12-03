import { useQueryClient } from '@tanstack/react-query';
import { Image } from 'expo-image';
import * as ImagePicker from 'expo-image-picker';
import { router, useLocalSearchParams } from 'expo-router';
import { useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, View, type GestureResponderEvent } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { PalettePicker } from '@/components/palette-picker';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { request } from '@/lib/api';
import { uploadSource } from '@/lib/photos';
import { colourName, useModel, usePalette, type StockModel } from '@/lib/stock';
import { colors } from '@/theme';

type Box = { x: number; y: number; width: number; height: number; colour: string };
type Source = Awaited<ReturnType<typeof uploadSource>> & { uri: string };
const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));

export default function Collage() {
  const { t, i18n } = useTranslation();
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const model = useModel(id);
  const palette = usePalette();
  const qc = useQueryClient();
  const [source, setSource] = useState<Source | null>(null);
  const [boxes, setBoxes] = useState<Box[]>([]);
  const [selected, setSelected] = useState(0);
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState<'upload' | 'suggest' | 'save' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [canvasWidth, setCanvasWidth] = useState(1);
  const [dragging, setDragging] = useState(false);
  const byKey = new Map((palette.data ?? []).map((p) => [p.key, p]));
  const current = boxes[selected];
  const canvasHeight = source ? canvasWidth * source.height / source.width : 1;
  const update = (i: number, b: Box) => setBoxes((old) => old.map((v, n) => n === i ? b : v));

  const suggest = async (up: Source) => {
    setBusy('suggest');
    setError(null);
    try {
      const result = await request<{ boxes: Box[] }>('/collages/suggest', { method: 'POST', json: { upload_id: up.upload_id } });
      setBoxes(result.boxes);
      setSelected(0);
      if (!result.boxes.length) setError(t('collage.noSuggestions'));
    } catch {
      setError(t('collage.noSuggestions'));
    } finally { setBusy(null); }
  };

  const pick = async () => {
    setError(null);
    try {
      const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 1, exif: false });
      if (result.canceled || !result.assets.length) return;
      setBusy('upload');
      const asset = result.assets[0];
      const up = { ...await uploadSource(asset), uri: asset.uri };
      setSource(up);
      setBoxes([]);
      setSelected(0);
      await suggest(up);
    } catch {
      setError(t('stock.uploadFailed'));
      setBusy(null);
    }
  };

  const save = async () => {
    if (!source || !boxes.length) return;
    setBusy('save');
    setError(null);
    try {
      const m = await request<StockModel>(`/collages/models/${id}/split`, {
        method: 'POST', json: { upload_id: source.upload_id, thumb_upload_id: source.thumb_upload_id, boxes },
      });
      qc.setQueryData(['stock', 'model', id], m);
      void qc.invalidateQueries({ queryKey: ['stock', 'list'] });
      router.replace(`/stock/${id}`);
    } catch { setError(t('collage.saveFailed')); }
    finally { setBusy(null); }
  };

  const nudge = (action: string) => {
    if (!current) return;
    const b = { ...current };
    if (action === 'left') b.x = clamp(b.x - 0.02, 0, 1 - b.width);
    if (action === 'right') b.x = clamp(b.x + 0.02, 0, 1 - b.width);
    if (action === 'up') b.y = clamp(b.y - 0.02, 0, 1 - b.height);
    if (action === 'down') b.y = clamp(b.y + 0.02, 0, 1 - b.height);
    if (action === 'smaller' || action === 'larger') {
      const d = action === 'larger' ? 0.02 : -0.02;
      b.width = clamp(b.width + d, 0.05, 1 - b.x);
      b.height = clamp(b.height + d, 0.05, 1 - b.y);
    }
    update(selected, b);
  };

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView scrollEnabled={!dragging} contentContainerStyle={styles.body}>
        <TopBar backLabel={t('stock.title')} backTo={`/stock/${id}`} />
        <Txt weight={700} style={{ fontSize: 25 }} accessibilityRole="header">{t('collage.title')}</Txt>
        <Txt style={{ color: colors.muted }}>{t('collage.hint')}</Txt>
        {model.isError ? <Txt accessibilityRole="alert">{t('common.networkError')}</Txt> : null}
        <Button label={t('collage.choose')} disabled={!!busy} onPress={() => void pick()} />
        {busy ? <View accessibilityLiveRegion="polite" style={styles.row}><ActivityIndicator color={colors.stock} /><Txt>{t(`collage.${busy === 'save' ? 'saving' : busy}`)}</Txt></View> : null}
        {error ? <Txt accessibilityRole="alert" style={{ color: colors.danger }}>{error}</Txt> : null}
        {source ? <>
          <View onLayout={(e) => setCanvasWidth(e.nativeEvent.layout.width)} style={{ width: '100%', aspectRatio: source.width / source.height, backgroundColor: '#ddd', overflow: 'hidden' }}>
            <Image source={{ uri: source.uri }} style={StyleSheet.absoluteFill} contentFit="fill" />
            {boxes.map((b, i) => <CropBox key={i} box={b} index={i} active={selected === i} width={canvasWidth} height={canvasHeight}
              disabled={!!busy} onSelect={() => setSelected(i)} onChange={(next) => update(i, next)} onDrag={setDragging} />)}
          </View>
          <View style={styles.row}>
            <Button label={t('collage.addBox')} disabled={!!busy || boxes.length >= 16} onPress={() => {
              setBoxes((old) => [...old, { x: 0.1, y: 0.1, width: 0.4, height: 0.4, colour: model.data?.colours[0]?.key ?? 'black' }]);
              setSelected(boxes.length);
            }} />
            <Button label={t('collage.suggestAgain')} disabled={!!busy} onPress={() => void suggest(source)} />
          </View>
          <View style={styles.row}>{boxes.map((_, i) => <Button key={i} label={String(i + 1)} disabled={!!busy} active={i === selected} onPress={() => setSelected(i)} />)}</View>
          {current ? <View style={styles.card}>
            <Txt weight={700}>{t('collage.box', { n: selected + 1 })}</Txt>
            <Button label={byKey.has(current.colour) ? colourName(byKey.get(current.colour)!, i18n.language) : current.colour}
              disabled={!!busy} onPress={() => setPicking(true)} />
            <Txt style={{ color: colors.muted }}>{t('collage.adjust')}</Txt>
            <View style={styles.row}>{['left', 'right', 'up', 'down', 'smaller', 'larger'].map((action) => <Button key={action} label={t(`collage.${action}`)} disabled={!!busy} onPress={() => nudge(action)} />)}</View>
            <Button label={t('collage.remove')} disabled={!!busy} onPress={() => {
              setBoxes((old) => old.filter((_, i) => i !== selected)); setSelected(0);
            }} />
          </View> : null}
          <Txt style={{ color: colors.muted }}>{t('collage.retained')}</Txt>
          <Button label={t('collage.save')} active disabled={!!busy || !boxes.length || !model.data || model.data.archived} onPress={() => void save()} />
        </> : null}
      </ScrollView>
      <PalettePicker visible={picking} exclude={[]} onClose={() => setPicking(false)} onPick={(c) => { if (current) update(selected, { ...current, colour: c.key }); setPicking(false); }} />
    </SafeAreaView>
  );
}

function CropBox({ box, index, active, width, height, disabled, onSelect, onChange, onDrag }: {
  box: Box; index: number; active: boolean; width: number; height: number; disabled: boolean;
  onSelect: () => void; onChange: (box: Box) => void; onDrag: (dragging: boolean) => void;
}) {
  const { t } = useTranslation();
  const start = useRef({ x: 0, y: 0, box });
  const grant = (e: GestureResponderEvent) => {
      start.current = { x: e.nativeEvent.pageX, y: e.nativeEvent.pageY, box: { ...box } };
      onSelect(); onDrag(true);
  };
  const move = (e: GestureResponderEvent, resize: boolean) => {
      const s = start.current;
      const dx = (e.nativeEvent.pageX - s.x) / width;
      const dy = (e.nativeEvent.pageY - s.y) / height;
      onChange(resize ? { ...s.box, width: clamp(s.box.width + dx, 0.05, 1 - s.box.x), height: clamp(s.box.height + dy, 0.05, 1 - s.box.y) }
        : { ...s.box, x: clamp(s.box.x + dx, 0, 1 - s.box.width), y: clamp(s.box.y + dy, 0, 1 - s.box.height) });
  };
  return <View onStartShouldSetResponder={() => !disabled} onResponderGrant={grant}
    onResponderMove={(e) => move(e, false)} onResponderRelease={() => onDrag(false)}
    onResponderTerminate={() => onDrag(false)} onResponderTerminationRequest={() => false} accessibilityLabel={t('collage.box', { n: index + 1 })}
    style={{ position: 'absolute', left: box.x * width, top: box.y * height, width: box.width * width, height: box.height * height,
      borderWidth: active ? 3 : 2, borderColor: active ? '#F45C18' : '#fff', backgroundColor: active ? 'rgba(244,92,24,0.12)' : 'transparent' }}>
    <Txt weight={700} style={{ alignSelf: 'flex-start', color: '#fff', backgroundColor: '#252525', paddingHorizontal: 6 }}>{index + 1}</Txt>
    {active ? <View onStartShouldSetResponder={() => !disabled} onResponderGrant={grant}
      onResponderMove={(e) => move(e, true)} onResponderRelease={() => onDrag(false)}
      onResponderTerminate={() => onDrag(false)} onResponderTerminationRequest={() => false} accessibilityLabel={t('collage.resize')} style={{ position: 'absolute', bottom: -3, right: -3, width: 32, height: 32, backgroundColor: colors.stock, alignItems: 'center', justifyContent: 'center' }}><Txt style={{ color: '#fff' }}>↘</Txt></View> : null}
  </View>;
}

function Button({ label, onPress, disabled = false, active = false }: { label: string; onPress: () => void; disabled?: boolean; active?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled, selected: active }} disabled={disabled} onPress={onPress}
    style={[styles.button, active && { backgroundColor: colors.stock }, disabled && { opacity: 0.5 }]}>
    <Txt weight={700} style={{ color: active ? '#fff' : colors.stockDeep }}>{label}</Txt>
  </Pressable>;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { padding: 20, paddingBottom: 40, gap: 16, maxWidth: 560, width: '100%', alignSelf: 'center' },
  row: { flexDirection: 'row', gap: 8, flexWrap: 'wrap', alignItems: 'center' },
  button: { minHeight: 46, paddingHorizontal: 14, paddingVertical: 10, borderRadius: 12, borderWidth: 1, borderColor: colors.stock, justifyContent: 'center', alignItems: 'center' },
  card: { backgroundColor: '#fff', padding: 14, borderRadius: 16, gap: 12 },
});
