import { Image } from 'expo-image';
import { router, useLocalSearchParams } from 'expo-router';
import { useDeferredValue, useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ChevronRight } from '@/components/icons';
import { CloseIcon, DownloadIcon, PhotoIcon, PlusIcon, SearchIcon } from '@/components/icons-extra';
import { CatalogSelect } from '@/components/catalog-select';
import { StockTabs } from '@/components/stock-tabs';
import { useOwnerKey } from '@/lib/owner-key';
import { useScreenActive } from '@/lib/whatsapp-chats';
import { useNewRequestCount } from '@/lib/whatsapp-requests';
import { SideScreen } from '@/components/side-screen';
import { Txt } from '@/components/txt';
import { rupees, titleOf, stockOptionName, useStockOptions, useArchive, useBrands, useModels, useSummary, type StockModel, type StockOption } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

export default function StockList() {
  const { t, i18n } = useTranslation();
  const insets = useSafeAreaInsets();
  const params = useLocalSearchParams<{ archived?: string }>();
  const [q, setQ] = useState('');
  const [brandId, setBrandId] = useState<number | null>(null);
  const [low, setLow] = useState(false);
  const [audienceId, setAudienceId] = useState<number | null>(null);
  const [categoryId, setCategoryId] = useState<number | null>(null);
  const options = useStockOptions();
  const newRequests = useNewRequestCount(useScreenActive(), useOwnerKey());
  const audiences = (options.data ?? []).filter((o) => o.kind === 'audience' && o.active);
  const categories = (options.data ?? []).filter((o) => o.kind === 'category' && o.active && (audienceId === null || o.audience_id === null || o.audience_id === audienceId));
  const selectedCategory = categories.find((o) => o.id === categoryId);
  const query = useDeferredValue(q);

  const summary = useSummary();
  const brands = useBrands();
  // Brands use the same searchable sheet as clothing type; "Not set" there means all brands.
  const brandOptions: StockOption[] = (brands.data ?? []).map((b) => ({
    id: b.id, kind: 'category', name_en: b.name_en, name_te: b.name_te, audience_id: null, active: true, sort: 0,
  }));
  const models = useModels({ q: query, brandId, low, audienceId, categoryId });

  // "Model archived · Undo" for 8 seconds after archiving from the edit screen.
  const [dismissed, setDismissed] = useState<string | null>(null);
  const archive = useArchive();
  const archivedId = params.archived && params.archived !== dismissed ? Number(params.archived) : null;
  useEffect(() => {
    if (!params.archived) return;
    const id = params.archived;
    const timer = setTimeout(() => setDismissed(id), 8000);
    return () => clearTimeout(timer);
  }, [params.archived]);

  const s = summary.data;
  const filtered = q.trim() !== '' || brandId !== null || low || audienceId !== null || categoryId !== null;

  return (
    <SideScreen
      title={t('stock.title')}
      subtitle={s ? `${t('stock.piecesCount', { count: s.pieces })} · ${t('stock.modelsCount', { count: s.models })}` : undefined}
      color={colors.stock}
      deep={colors.stockDeep}
      action={
        <Pressable
          accessibilityRole="link"
          accessibilityLabel={t('download.title')}
          onPress={() => router.push('/download')}
          style={styles.downloadBtn}>
          <DownloadIcon />
        </Pressable>
      }>
      <StockTabs active="items" newRequests={newRequests} />
      <View style={styles.searchWrap}>
        <View style={styles.search}>
          <SearchIcon />
          <TextInput
            value={q}
            onChangeText={setQ}
            placeholder={t('stock.search')}
            placeholderTextColor="#9A958B"
            accessibilityLabel={t('stock.search')}
            returnKeyType="search"
            autoCorrect={false}
            style={[styles.searchInput, { fontFamily: fontFamily(i18n.language, 400) }]}
          />
          {q ? (
            <Pressable accessibilityRole="button" accessibilityLabel={t('common.close')} onPress={() => setQ('')} hitSlop={10}>
              <CloseIcon />
            </Pressable>
          ) : null}
        </View>
      </View>

      <View style={styles.brandRow}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <CatalogSelect label={t('catalog.brand')} options={brandOptions} selectedId={brandId}
            selectedLabel={brandOptions.find((b) => b.id === brandId)?.name_en ?? t('catalog.allBrands')}
            onSelect={(o) => setBrandId(o?.id ?? null)} noneLabel={t('catalog.allBrands')} />
        </View>
        {s && s.low_models > 0 ? (
          <View style={{ paddingTop: 22 }}>
            <Chip label={t('stock.lowChip', { count: s.low_models })} on={low} warn onPress={() => setLow(!low)} />
          </View>
        ) : null}
      </View>

      <View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
          <Chip label={t('catalog.allAudiences')} on={audienceId === null} onPress={() => { setAudienceId(null); setCategoryId(null); }} />
          {audiences.map((o) => <Chip key={o.id} label={stockOptionName(o, i18n.language)} on={audienceId === o.id}
            onPress={() => { setAudienceId(audienceId === o.id ? null : o.id); setCategoryId(null); }} />)}
        </ScrollView>
        <View style={{ paddingHorizontal: 20, paddingBottom: 12 }}>
          <CatalogSelect label={t('catalog.category')} options={categories} selectedId={categoryId}
            selectedLabel={selectedCategory ? stockOptionName(selectedCategory, i18n.language) : t('catalog.allCategories')}
            onSelect={(o) => setCategoryId(o?.id ?? null)} noneLabel={t('catalog.allCategories')} />
        </View>
      </View>

      <FlatList
        data={models.data ?? []}
        keyExtractor={(m) => String(m.id)}
        renderItem={({ item }) => <ModelRow m={item} />}
        contentContainerStyle={[styles.list, { paddingBottom: 100 + insets.bottom }]}
        keyboardShouldPersistTaps="handled"
        refreshing={models.isRefetching && !models.isPlaceholderData}
        onRefresh={() => void models.refetch()}
        ListEmptyComponent={
          models.isPending ? (
            <View style={styles.center}>
              <ActivityIndicator color={colors.stock} />
              <Txt style={styles.muted}>{t('common.wakingServer')}</Txt>
            </View>
          ) : models.isError ? (
            <View style={styles.center}>
              <Txt style={styles.muted}>{t('common.networkError')}</Txt>
              <Pressable accessibilityRole="button" onPress={() => void models.refetch()} style={styles.retry}>
                <Txt weight={700} style={{ color: colors.stock }}>
                  {t('common.tryAgain')}
                </Txt>
              </Pressable>
            </View>
          ) : (
            <Txt style={[styles.muted, { padding: 8 }]}>{filtered ? t('stock.noResults') : t('stock.empty')}</Txt>
          )
        }
      />

      {archivedId ? (
        <View style={[styles.snack, { bottom: 92 + insets.bottom }]} accessibilityLiveRegion="polite">
          <Txt weight={600} style={{ color: '#fff', flex: 1 }}>
            {t('stock.archived')}
          </Txt>
          <Pressable
            accessibilityRole="button"
            onPress={() => {
              archive.mutate({ id: archivedId, restore: true });
              setDismissed(params.archived ?? null);
            }}
            style={styles.snackBtn}>
            <Txt weight={700} style={{ color: colors.lime }}>
              {t('stock.undo')}
            </Txt>
          </Pressable>
        </View>
      ) : null}

      <Pressable
        accessibilityRole="button"
        onPress={() => router.push('/stock/new')}
        style={({ pressed }) => [styles.fab, { bottom: 24 + insets.bottom }, pressed && { opacity: 0.9 }]}>
        <PlusIcon color={colors.onLime} />
        <Txt weight={700} style={{ color: colors.onLime, fontSize: 16 }}>
          {t('stock.add')}
        </Txt>
      </Pressable>
    </SideScreen>
  );
}

function Chip({ label, on, warn, onPress }: { label: string; on: boolean; warn?: boolean; onPress: () => void }) {
  const bg = on ? colors.ink : warn ? '#FFF1C7' : '#fff';
  const fg = on ? '#fff' : warn ? '#6B4E00' : colors.ink;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: on }}
      onPress={onPress}
      style={[styles.chip, { backgroundColor: bg, borderColor: on || warn ? bg : colors.border }]}>
      <Txt weight={warn ? 700 : 600} style={{ color: fg, fontSize: 14 }}>
        {label}
      </Txt>
    </Pressable>
  );
}

function ModelRow({ m }: { m: StockModel }) {
  const { t, i18n } = useTranslation();
  const meta = [m.brand?.name_en, m.code, m.sizes.join(' ')].filter(Boolean).join(' · ');
  // "No colour" is not a colour to show as a dot or count.
  const realColours = m.colours.filter((c) => !c.untagged);
  // No size rows anywhere means the pieces were never counted, which is not the same as zero.
  const counted = m.colours.some((c) => c.sizes.length > 0);
  return (
    <Pressable
      accessibilityRole="link"
      onPress={() => router.push(`/stock/${m.id}`)}
      style={({ pressed }) => [styles.row, pressed && { backgroundColor: '#FBF8F2' }]}>
      <View style={styles.thumb}>
        {m.cover ? (
          <Image source={{ uri: m.cover.thumb_url, cacheKey: `thumb-${m.cover.id}` }} style={styles.thumbImg} contentFit="cover" transition={150} />
        ) : (
          <>
            <PhotoIcon />
            <Txt weight={600} style={{ fontSize: 11, color: colors.muted }}>
              {t('stock.noPhoto')}
            </Txt>
          </>
        )}
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <Txt weight={700} style={{ fontSize: 16, flexShrink: 1 }} numberOfLines={1}>
            {titleOf(m, i18n.language)}
          </Txt>
          {m.low ? (
            <View style={styles.lowBadge}>
              <Txt weight={700} style={{ fontSize: 11, color: '#7A4300' }}>
                {t('stock.lowBadge')}
              </Txt>
            </View>
          ) : null}
        </View>
        {m.audience || m.category ? <Txt style={styles.classification} numberOfLines={1}>
          {[m.audience && stockOptionName(m.audience, i18n.language), m.category && stockOptionName(m.category, i18n.language)].filter(Boolean).join(' · ')}
        </Txt> : null}
        {meta ? <Txt style={styles.meta} numberOfLines={1}>{meta}</Txt> : null}
        {realColours.length ? (
          <View style={styles.dots}>
            {realColours.map((c) => (
              <View key={c.id} style={[styles.dot, { backgroundColor: c.hex }]} />
            ))}
          </View>
        ) : null}
        <Txt style={{ fontSize: 13, marginTop: 6 }}>
          <Txt weight={700} style={{ fontSize: 13 }}>
            {m.price != null ? rupees(m.price) : t('stock.marketPrice')}
          </Txt>
          <Txt style={{ fontSize: 13, color: colors.muted }}>
            {realColours.length ? ` · ${t('stock.colours', { count: realColours.length })}` : ''}
            {' · '}
            {counted ? t('stock.pcs', { count: m.pieces }) : t('stock.qtyNotEntered')}
          </Txt>
        </Txt>
      </View>
      <ChevronRight color={colors.muted} size={22} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  brandRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, paddingHorizontal: 20, paddingBottom: 8 },
  downloadBtn: { width: 48, height: 48, borderRadius: 14, backgroundColor: 'rgba(255,255,255,0.22)', alignItems: 'center', justifyContent: 'center' },
  searchWrap: { paddingHorizontal: 20, paddingTop: 14, paddingBottom: 10 },
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 14,
    paddingHorizontal: 14,
    minHeight: 52,
  },
  searchInput: { flex: 1, minWidth: 0, fontSize: 16, color: colors.ink, paddingVertical: 12, outlineStyle: 'none' } as never,
  chips: { paddingHorizontal: 20, paddingBottom: 12, gap: 8 },
  chip: { minHeight: 44, paddingHorizontal: 16, borderRadius: 999, borderWidth: 1, justifyContent: 'center' },
  list: { paddingHorizontal: 20, gap: 10 },
  row: {
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 16,
    padding: 10,
    flexDirection: 'row',
    gap: 12,
    alignItems: 'center',
  },
  thumb: {
    width: 72,
    height: 90,
    borderRadius: 12,
    backgroundColor: colors.chip,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 4,
    overflow: 'hidden',
  },
  thumbImg: { width: '100%', height: '100%' },
  classification: { fontSize: 12, color: colors.stockDeep, marginTop: 4 },
  meta: { fontSize: 13, color: colors.muted, marginTop: 2 },
  dots: { flexDirection: 'row', gap: 5, marginTop: 8, flexWrap: 'wrap' },
  dot: { width: 16, height: 16, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(0,0,0,0.15)' },
  lowBadge: { backgroundColor: '#FCEBCB', borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2 },
  center: { alignItems: 'center', gap: 10, paddingVertical: 32 },
  muted: { color: colors.muted, fontSize: 14, textAlign: 'center' },
  retry: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 16 },
  fab: {
    position: 'absolute',
    right: 20,
    height: 56,
    paddingHorizontal: 22,
    borderRadius: 999,
    backgroundColor: colors.lime,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    shadowColor: '#16181D',
    shadowOpacity: 0.28,
    shadowRadius: 16,
    shadowOffset: { width: 0, height: 6 },
    elevation: 6,
  },
  snack: {
    position: 'absolute',
    left: 20,
    right: 20,
    minHeight: 52,
    borderRadius: 14,
    backgroundColor: colors.ink,
    flexDirection: 'row',
    alignItems: 'center',
    paddingLeft: 16,
    paddingRight: 6,
  },
  snackBtn: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 12 },
});
