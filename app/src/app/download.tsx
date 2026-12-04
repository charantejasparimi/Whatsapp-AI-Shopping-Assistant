import { useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, Modal, Pressable, RefreshControl, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { CloseIcon, SearchIcon } from '@/components/icons-extra';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import {
  formatBytes,
  openExport,
  useCreateExport,
  useExportJob,
  useRecentExports,
  type ExportJob,
  type ExportKind,
} from '@/lib/exports';
import { titleOf, useModels, type StockModel } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

type Lang = 'en' | 'te';

// Stock and order exports, in two sections like the design.
export default function Download() {
  const { t, i18n } = useTranslation();
  const lang: Lang = i18n.language === 'te' ? 'te' : 'en';
  const [ordersScope, setOrdersScope] = useState<'open' | 'all'>('open');
  const [picker, setPicker] = useState<'photos_zip' | 'catalogue_pdf' | null>(null);
  const [catalogueModel, setCatalogueModel] = useState<StockModel | null>(null);
  const [photosModel, setPhotosModel] = useState<StockModel | null>(null);
  const recent = useRecentExports(10);

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView
        contentContainerStyle={styles.body}
        refreshControl={<RefreshControl refreshing={recent.isRefetching} onRefresh={() => void recent.refetch()} />}>
        <TopBar backLabel={t('common.home')} backTo="/" color={colors.ink} />
        <Txt weight={700} style={styles.title} accessibilityRole="header">
          {t('download.title')}
        </Txt>

        <Txt weight={700} style={[styles.sectionHead, { color: colors.stock }]}>
          {t('download.stockH')}
        </Txt>

        <Card accent={colors.stock} title={t('download.s1')} desc={t('download.s1d')}>
          <View style={styles.pair}>
            <ExportButton kind="stock_xlsx" label={t('download.excel')} lang={lang} accent={colors.stock} primary />
            <ExportButton kind="stock_pdf" label={t('download.pdf')} lang={lang} accent={colors.stock} />
          </View>
        </Card>

        <Card accent={colors.stock} title={t('download.s2')} desc={t('download.s2d')}>
          <ModelChip model={catalogueModel} onClear={() => setCatalogueModel(null)} />
          <View style={styles.pair}>
            <ExportButton
              kind="catalogue_pdf"
              label={t('download.pdf')}
              lang={lang}
              accent={colors.stock}
              modelId={catalogueModel?.id}
              primary
            />
            <ExportButton
              kind="catalogue_pdf"
              label={t('download.share')}
              lang={lang}
              accent={colors.stock}
              modelId={catalogueModel?.id}
              mode="share"
            />
          </View>
          <Pressable accessibilityRole="button" onPress={() => setPicker('catalogue_pdf')} style={styles.link}>
            <Txt weight={700} style={{ color: colors.stock, fontSize: 13 }}>
              {t('download.catalogueOne')}
            </Txt>
          </Pressable>
        </Card>

        <Card accent={colors.stock} title={t('download.s3')} desc={t('download.s3d')}>
          <ModelChip model={photosModel} onClear={() => setPhotosModel(null)} />
          <View style={styles.pair}>
            <ExportButton
              kind="photos_zip"
              label={t('download.zip')}
              lang={lang}
              accent={colors.stock}
              modelId={photosModel?.id}
              primary
            />
            <Pressable
              accessibilityRole="button"
              onPress={() => setPicker('photos_zip')}
              style={[styles.btn, styles.btnOutline, { borderColor: colors.stock }]}>
              <Txt weight={700} style={{ color: colors.stock, fontSize: 14, textAlign: 'center' }} numberOfLines={2}>
                {t('download.one')}
              </Txt>
            </Pressable>
          </View>
        </Card>

        <Txt weight={700} style={[styles.sectionHead, { color: colors.orders, marginTop: 8 }]}>
          {t('download.ordersH')}
        </Txt>

        <Card accent={colors.orders} title={t('download.o1')} desc={t('download.o1d')}>
          <View style={styles.toggle} accessibilityRole="radiogroup">
            {(['open', 'all'] as const).map((s) => {
              const on = ordersScope === s;
              return (
                <Pressable
                  key={s}
                  accessibilityRole="radio"
                  accessibilityState={{ checked: on }}
                  onPress={() => setOrdersScope(s)}
                  style={[styles.toggleBtn, on && { backgroundColor: colors.orders }]}>
                  <Txt weight={700} style={{ fontSize: 13, color: on ? '#fff' : colors.ink }}>
                    {t(s === 'open' ? 'download.openOrders' : 'download.allOrders')}
                  </Txt>
                </Pressable>
              );
            })}
          </View>
          <View style={styles.pair}>
            <ExportButton
              kind="orders_xlsx"
              label={t('download.excel')}
              lang={lang}
              accent={colors.orders}
              orders={ordersScope}
              primary
            />
            <ExportButton kind="orders_pdf" label={t('download.pdf')} lang={lang} accent={colors.orders} orders={ordersScope} />
          </View>
        </Card>

        <Txt weight={700} style={{ fontSize: 16, marginTop: 8 }} accessibilityRole="header">
          {t('download.recent')}
        </Txt>
        <Recent jobs={recent.data ?? []} loading={recent.isPending} />
      </ScrollView>

      <ModelPicker
        visible={picker !== null}
        onClose={() => setPicker(null)}
        onPick={(m) => {
          if (picker === 'catalogue_pdf') setCatalogueModel(m);
          else setPhotosModel(m);
          setPicker(null);
        }}
      />
    </SafeAreaView>
  );
}

function Card({ accent, title, desc, children }: { accent: string; title: string; desc: string; children: React.ReactNode }) {
  return (
    <View style={[styles.card, { borderLeftColor: accent }]}>
      <Txt weight={700} style={{ fontSize: 16 }}>
        {title}
      </Txt>
      <Txt style={styles.desc}>{desc}</Txt>
      <View style={{ gap: 8, marginTop: 10 }}>{children}</View>
    </View>
  );
}

function ModelChip({ model, onClear }: { model: StockModel | null; onClear: () => void }) {
  const { t, i18n } = useTranslation();
  if (!model) return null;
  return (
    <View style={styles.modelChip}>
      <Txt weight={600} style={{ flex: 1, fontSize: 13 }} numberOfLines={1}>
        {t('download.forModel', { name: titleOf(model, i18n.language) })}
      </Txt>
      <Pressable accessibilityRole="button" accessibilityLabel={t('download.clearModel')} onPress={onClear} hitSlop={8} style={styles.iconBtn}>
        <CloseIcon size={16} />
      </Pressable>
    </View>
  );
}

// One export button: makes the file, shows progress in place, then Open / Share.
function ExportButton({
  kind,
  label,
  lang,
  accent,
  primary,
  modelId,
  orders,
  mode = 'open',
}: {
  kind: ExportKind;
  label: string;
  lang: Lang;
  accent: string;
  primary?: boolean;
  modelId?: number;
  orders?: 'open' | 'all';
  mode?: 'open' | 'share';
}) {
  const { t } = useTranslation();
  const create = useCreateExport();
  const [jobId, setJobId] = useState<number | null>(null);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [openError, setOpenError] = useState(false);
  const job = useExportJob(jobId, startedAt);
  const status = job.data?.status;
  const busy = create.isPending || (jobId != null && status !== 'done' && status !== 'failed' && !job.timedOut && !job.isError);
  const failed = create.isError || status === 'failed' || job.timedOut || job.isError;

  const start = () => {
    setOpenError(false);
    setJobId(null);
    create.mutate(
      { kind, lang, ...(modelId != null ? { model_id: modelId } : {}), ...(orders ? { orders } : {}) },
      {
        onSuccess: (r) => {
          setStartedAt(Date.now());
          setJobId(r.id);
        },
      },
    );
  };

  const open = async (how: 'open' | 'share') => {
    if (!job.data) return;
    setOpenError(false);
    try {
      await openExport(job.data, how);
    } catch {
      setOpenError(true);
    }
  };

  const filled = { backgroundColor: accent };
  const outline = [styles.btnOutline, { borderColor: accent }];

  if (busy) {
    return (
      <View style={[styles.btn, outline, { flexDirection: 'row', gap: 8 }]} accessibilityLiveRegion="polite">
        <ActivityIndicator size="small" color={accent} />
        <Txt weight={600} style={{ fontSize: 13, color: accent }}>
          {t('download.making')}
        </Txt>
      </View>
    );
  }

  if (status === 'done' && job.data) {
    return (
      <View style={[styles.done, { borderColor: accent }]} accessibilityLiveRegion="polite">
        <Txt weight={600} style={{ fontSize: 12, color: colors.ok, textAlign: 'center' }} numberOfLines={1}>
          {label} · {t('download.ready', { size: formatBytes(job.data.bytes) })}
        </Txt>
        <View style={{ flexDirection: 'row', gap: 6 }}>
          <Pressable
            accessibilityRole="button"
            onPress={() => void open(mode)}
            style={[styles.small, { backgroundColor: accent }]}>
            <Txt weight={700} style={{ color: '#fff', fontSize: 13 }}>
              {mode === 'share' ? t('download.shareFile') : t('download.openFile')}
            </Txt>
          </Pressable>
          <Pressable accessibilityRole="button" accessibilityLabel={t('download.tryAgain')} onPress={start} style={[styles.small, { borderWidth: 1, borderColor: accent }]}>
            <Txt weight={700} style={{ color: accent, fontSize: 13 }}>
              ↻
            </Txt>
          </Pressable>
        </View>
        {openError ? (
          <Txt weight={600} style={styles.err}>
            {t('download.openError')}
          </Txt>
        ) : null}
      </View>
    );
  }

  return (
    <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
      <Pressable
        accessibilityRole="button"
        onPress={start}
        style={({ pressed }) => [styles.btn, primary ? filled : outline, pressed && { opacity: 0.85 }]}>
        <Txt weight={700} style={{ fontSize: 14, color: primary ? '#fff' : accent }}>
          {failed ? t('download.tryAgain') : label}
        </Txt>
      </Pressable>
      {failed ? (
        <Txt weight={600} style={styles.err} accessibilityRole="alert">
          {/* The server's error text is technical English; the owner gets a plain message in their language. */}
          {job.timedOut ? t('download.timeout') : t('download.failed')}
        </Txt>
      ) : null}
    </View>
  );
}

function Recent({ jobs, loading }: { jobs: ExportJob[]; loading: boolean }) {
  const { t, i18n } = useTranslation();
  const [openError, setOpenError] = useState<number | null>(null);
  // "Now", refreshed every minute, to tell whether a signed link (valid 1 hour) is still usable.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, []);
  if (loading) return <ActivityIndicator color={colors.muted} />;
  if (!jobs.length) return <Txt style={styles.desc}>{t('download.noRecent')}</Txt>;
  const fmt = new Intl.DateTimeFormat(i18n.language === 'te' ? 'te-IN' : 'en-IN', {
    day: 'numeric',
    month: 'short',
    hour: 'numeric',
    minute: '2-digit',
  });
  return (
    <View style={styles.recent}>
      {jobs.map((j, i) => {
        // Signed links last 1 hour; older finished files need to be made again.
        const fresh = j.status === 'done' && j.url && now - new Date(j.finished_at ?? j.created_at).getTime() < 55 * 60 * 1000;
        const statusText =
          j.status === 'queued' ? t('download.statusQueued') : j.status === 'running' ? t('download.statusRunning') : j.status === 'failed' ? t('download.statusFailed') : '';
        return (
          <View key={j.id} style={[styles.recentRow, i > 0 && styles.recentBorder]}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Txt weight={600} style={{ fontSize: 14 }} numberOfLines={1}>
                {j.filename ?? j.kind}
              </Txt>
              <Txt style={{ fontSize: 12, color: colors.muted }}>
                {[formatBytes(j.bytes), fmt.format(new Date(j.created_at)), statusText].filter(Boolean).join(' · ')}
              </Txt>
              {openError === j.id ? <Txt style={styles.err}>{t('download.openError')}</Txt> : null}
            </View>
            {j.status === 'done' ? (
              fresh ? (
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    setOpenError(null);
                    openExport(j).catch(() => setOpenError(j.id));
                  }}
                  style={styles.recentBtn}>
                  <Txt weight={700} style={{ color: colors.ink, fontSize: 13 }}>
                    {t('download.openFile')}
                  </Txt>
                </Pressable>
              ) : (
                <Txt style={{ fontSize: 12, color: colors.muted }}>{t('download.expired')}</Txt>
              )
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

function ModelPicker({ visible, onClose, onPick }: { visible: boolean; onClose: () => void; onPick: (m: StockModel) => void }) {
  const { t, i18n } = useTranslation();
  const [q, setQ] = useState('');
  const models = useModels({ q, brandId: null, low: false });
  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <Pressable style={styles.backdrop} onPress={onClose} accessibilityLabel={t('common.close')} />
      <SafeAreaView edges={['bottom']} style={styles.sheet}>
        <View style={styles.sheetHead}>
          <Txt weight={700} style={{ fontSize: 18 }} accessibilityRole="header">
            {t('download.pickModel')}
          </Txt>
          <Pressable accessibilityRole="button" onPress={onClose} style={{ minHeight: 48, justifyContent: 'center' }}>
            <Txt weight={700} style={{ color: colors.stock }}>
              {t('common.close')}
            </Txt>
          </Pressable>
        </View>
        <View style={styles.search}>
          <SearchIcon />
          <TextInput
            value={q}
            onChangeText={setQ}
            placeholder={t('download.searchModel')}
            placeholderTextColor="#9A958B"
            accessibilityLabel={t('download.searchModel')}
            autoCorrect={false}
            style={[styles.searchInput, { fontFamily: fontFamily(i18n.language, 400) }]}
          />
        </View>
        <FlatList
          data={models.data ?? []}
          keyExtractor={(m) => String(m.id)}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 20, gap: 8 }}
          ListEmptyComponent={
            models.isPending ? <ActivityIndicator color={colors.stock} /> : <Txt style={styles.desc}>{t('download.noModels')}</Txt>
          }
          renderItem={({ item }) => (
            <Pressable accessibilityRole="button" onPress={() => onPick(item)} style={styles.modelRow}>
              <Txt weight={700} style={{ fontSize: 15 }} numberOfLines={1}>
                {titleOf(item, i18n.language)}
              </Txt>
              <Txt style={{ fontSize: 12, color: colors.muted }} numberOfLines={1}>
                {[item.brand?.name_en, item.code].filter(Boolean).join(' · ')}
              </Txt>
            </Pressable>
          )}
        />
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 32, gap: 12, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 28, letterSpacing: -0.3 },
  sectionHead: { fontSize: 13, letterSpacing: 0.5, marginTop: 4 },
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderLeftWidth: 6, borderRadius: 14, padding: 14 },
  desc: { fontSize: 13, color: colors.muted, marginTop: 2 },
  pair: { flexDirection: 'row', gap: 8 },
  btn: { flex: 1, minWidth: 0, minHeight: 46, borderRadius: 12, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 8 },
  btnOutline: { borderWidth: 1, backgroundColor: '#fff' },
  done: { flex: 1, minWidth: 0, minHeight: 46, borderRadius: 12, borderWidth: 1, padding: 6, gap: 6, alignItems: 'center', justifyContent: 'center' },
  small: { minHeight: 36, minWidth: 44, paddingHorizontal: 12, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  err: { fontSize: 12, color: colors.danger },
  link: { minHeight: 40, justifyContent: 'center' },
  modelChip: { flexDirection: 'row', alignItems: 'center', backgroundColor: colors.stockTint, borderRadius: 10, paddingLeft: 12, gap: 6 },
  iconBtn: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center' },
  toggle: { flexDirection: 'row', backgroundColor: colors.chip, borderRadius: 12, padding: 3, gap: 3 },
  toggleBtn: { flex: 1, minHeight: 40, borderRadius: 10, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 6 },
  recent: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 14, paddingHorizontal: 14 },
  recentRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 10 },
  recentBorder: { borderTopWidth: 1, borderTopColor: '#EFEBE2' },
  recentBtn: { minHeight: 40, paddingHorizontal: 14, borderRadius: 10, borderWidth: 1, borderColor: colors.border, justifyContent: 'center' },
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, maxHeight: '80%' },
  sheetHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 20, paddingTop: 16 },
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    marginHorizontal: 20,
    marginVertical: 10,
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 14,
    paddingHorizontal: 14,
    minHeight: 50,
  },
  searchInput: { flex: 1, minWidth: 0, fontSize: 16, color: colors.ink, paddingVertical: 12, outlineStyle: 'none' } as never,
  modelRow: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 12, padding: 12, minHeight: 56 },
});
