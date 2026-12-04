import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { Field } from '@/components/field';
import { ChevronRight } from '@/components/icons';
import { CheckIcon, CloseIcon, PlusIcon, SearchIcon } from '@/components/icons-extra';
import { StockTabs } from '@/components/stock-tabs';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { ApiError, request } from '@/lib/api';
import { colors, fontFamily } from '@/theme';

type Kind = 'audience' | 'category' | 'fabric';
type Option = { id: number; kind: Kind; name_en: string; name_te: string | null; audience_id: number | null; active: boolean; sort: number };
type Draft = { id?: number; name_en: string; name_te: string; audience_id: number | null };
const KINDS: Kind[] = ['audience', 'category', 'fabric'];
const emptyDraft = (): Draft => ({ name_en: '', name_te: '', audience_id: null });

export default function StockOptions() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const options = useQuery({ queryKey: ['stock', 'options'], queryFn: ({ signal }) => request<Option[]>('/stock/options', { signal }) });
  const [kind, setKind] = useState<Kind>('category');
  const [search, setSearch] = useState('');
  const [draft, setDraft] = useState<Draft | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 2500);
    return () => clearTimeout(timer);
  }, [toast]);

  const te = i18n.language === 'te';
  const name = (o: Option) => (te && o.name_te ? o.name_te : o.name_en);
  const other = (o: Option) => (te ? (o.name_te ? o.name_en : null) : o.name_te);
  const all = options.data ?? [];
  const audiences = all.filter((o) => o.kind === 'audience');
  const audienceName = (id: number | null) => {
    if (id === null) return t('catalog.allAudiences');
    const a = audiences.find((o) => o.id === id);
    return a ? name(a) : '';
  };
  const count = (k: Kind) => all.filter((o) => o.kind === k && o.active).length;
  const q = search.trim().toLocaleLowerCase();
  const matching = all.filter((o) => o.kind === kind && `${o.name_en} ${o.name_te ?? ''}`.toLocaleLowerCase().includes(q));
  const shown = matching.filter((o) => o.active);
  const hidden = matching.filter((o) => !o.active);

  const save = useMutation({
    mutationFn: ({ id, body }: { id?: number; body: object }) =>
      request<Option>(id ? `/stock/options/${id}` : '/stock/options', { method: id ? 'PATCH' : 'POST', json: body }),
    onSuccess: (_d, vars) => {
      void qc.invalidateQueries({ queryKey: ['stock'] });
      if ('active' in vars.body) {
        setToast(t((vars.body as { active: boolean }).active ? 'catalog.shownToast' : 'catalog.hiddenToast'));
      } else {
        setDraft(null);
        setToast(t('catalog.optionSaved'));
      }
    },
    onError: (error) =>
      setFailure(error instanceof ApiError && error.status === 409 ? t('catalog.duplicateOption') : t('common.networkError')),
    onSettled: () => setBusyId(null),
  });

  const submit = () => {
    if (!draft?.name_en.trim()) return;
    setFailure(null);
    save.mutate({
      id: draft.id,
      body: {
        name_en: draft.name_en.trim(),
        name_te: draft.name_te.trim() || null,
        ...(draft.id ? {} : { kind, audience_id: kind === 'category' ? draft.audience_id : null }),
      },
    });
  };
  const toggle = (o: Option) => {
    setFailure(null);
    setBusyId(o.id);
    save.mutate({ id: o.id, body: { active: !o.active } });
  };
  const openEdit = (o: Option) => {
    setFailure(null);
    setDraft({ id: o.id, name_en: o.name_en, name_te: o.name_te ?? '', audience_id: o.audience_id });
  };
  const chooseKind = (value: Kind) => {
    setKind(value);
    setSearch('');
    setDraft(null);
    setFailure(null);
  };

  const row = (o: Option, last: boolean) => (
    <View key={o.id} style={[styles.row, !last && styles.rowLine]}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${t('catalog.editOption')}: ${name(o)}`}
        onPress={() => openEdit(o)}
        style={({ pressed }) => [styles.rowMain, pressed && { opacity: 0.6 }]}>
        <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
          <Txt weight={700} numberOfLines={1} style={[styles.rowName, !o.active && { color: colors.muted }]}>
            {name(o)}
          </Txt>
          {other(o) ? (
            <Txt numberOfLines={1} style={styles.rowSub}>
              {other(o)}
            </Txt>
          ) : null}
        </View>
        {o.kind === 'category' ? (
          <View style={styles.tag}>
            <Txt weight={600} style={styles.tagText}>
              {audienceName(o.audience_id)}
            </Txt>
          </View>
        ) : null}
        <ChevronRight size={18} color={colors.muted} />
      </Pressable>
      {busyId === o.id ? (
        <ActivityIndicator color={colors.stock} style={{ width: 51 }} />
      ) : (
        <Switch
          accessibilityLabel={`${t(o.active ? 'catalog.hideOption' : 'catalog.showOption')}: ${name(o)}`}
          value={o.active}
          onValueChange={() => toggle(o)}
          disabled={save.isPending}
          trackColor={{ false: colors.border, true: colors.stock }}
          thumbColor="#fff"
          {...(Platform.OS === 'web' ? { activeThumbColor: '#fff' } : {})}
        />
      )}
    </View>
  );

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled" stickyHeaderIndices={[3]}>
        <TopBar backLabel={t('stock.title')} backTo="/stock" />
        <StockTabs active="options" />
        <View style={{ gap: 4 }}>
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {t('catalog.optionsTitle')}
          </Txt>
          <Txt style={styles.hint}>{t('catalog.optionsHintShort')}</Txt>
        </View>

        {/* Sticky: kind tabs + search/add stay visible while scrolling a long list. */}
        <View style={styles.sticky}>
          <View style={styles.segment} accessibilityRole="tablist">
            {KINDS.map((value) => {
              const on = kind === value;
              return (
                <Pressable
                  key={value}
                  accessibilityRole="tab"
                  accessibilityState={{ selected: on }}
                  onPress={() => chooseKind(value)}
                  style={[styles.segmentItem, on && styles.segmentOn]}>
                  <Txt weight={700} numberOfLines={1} style={{ fontSize: 13, color: on ? '#fff' : colors.stockDeep }}>
                    {t(`catalog.group_${value}`)}
                  </Txt>
                  <Txt weight={600} style={{ fontSize: 11, color: on ? '#FFE3CC' : colors.muted }}>
                    {options.data ? count(value) : ' '}
                  </Txt>
                </Pressable>
              );
            })}
          </View>
          <View style={styles.searchRow}>
            <View style={styles.search}>
              <SearchIcon size={18} />
              <TextInput
                value={search}
                onChangeText={setSearch}
                accessibilityLabel={t('catalog.searchOptions')}
                placeholder={t('catalog.searchOptions')}
                placeholderTextColor="#9A958B"
                style={[styles.searchInput, { fontFamily: fontFamily(i18n.language, 400) }]}
              />
              {search ? (
                <Pressable accessibilityRole="button" accessibilityLabel={t('common.close')} onPress={() => setSearch('')} hitSlop={10}>
                  <CloseIcon size={16} />
                </Pressable>
              ) : null}
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={t('catalog.addOption')}
              onPress={() => {
                setFailure(null);
                setDraft({ ...emptyDraft(), name_en: search.trim() });
              }}
              style={({ pressed }) => [styles.addBtn, pressed && { opacity: 0.85 }]}>
              <PlusIcon size={18} />
              <Txt weight={700} style={{ color: '#fff', fontSize: 15 }}>
                {t('catalog.addShort')}
              </Txt>
            </Pressable>
          </View>
        </View>

        {options.isPending ? (
          <ActivityIndicator color={colors.stock} style={{ marginTop: 24 }} />
        ) : options.isError ? (
          <View style={styles.error} accessibilityRole="alert">
            <Txt style={{ color: colors.danger }}>{t('common.networkError')}</Txt>
            <Pressable accessibilityRole="button" onPress={() => void options.refetch()} style={styles.retry}>
              <Txt weight={700} style={{ color: colors.stockDeep }}>{t('catalog.retry')}</Txt>
            </Pressable>
          </View>
        ) : (
          <View style={{ gap: 14 }}>
            {failure && !draft ? (
              <Txt accessibilityRole="alert" style={{ color: colors.danger }}>
                {failure}
              </Txt>
            ) : null}
            {!matching.length ? (
              <View style={styles.empty}>
                <Txt style={styles.hint}>{q ? t('catalog.noMatches') : t('catalog.noOptions')}</Txt>
              </View>
            ) : null}
            {shown.length ? <View style={styles.panel}>{shown.map((o, i) => row(o, i === shown.length - 1))}</View> : null}
            {hidden.length ? (
              <View style={{ gap: 8 }}>
                <Txt weight={700} style={styles.section}>
                  {t('catalog.hiddenSection', { count: hidden.length })}
                </Txt>
                <Txt style={[styles.hint, { marginTop: -4 }]}>{t('catalog.hiddenSectionHint')}</Txt>
                <View style={[styles.panel, { backgroundColor: '#FAF8F3' }]}>
                  {hidden.map((o, i) => row(o, i === hidden.length - 1))}
                </View>
              </View>
            ) : null}
          </View>
        )}
      </ScrollView>

      {toast ? (
        <View style={styles.toast} accessibilityLiveRegion="polite">
          <CheckIcon color="#fff" />
          <Txt weight={600} style={{ color: '#fff', fontSize: 14 }}>
            {toast}
          </Txt>
        </View>
      ) : null}

      {/* Add / edit opens as a bottom sheet, so the list never jumps. */}
      <Modal visible={draft !== null} transparent animationType="slide" onRequestClose={() => { if (!save.isPending) setDraft(null); }}>
        <Pressable style={styles.backdrop} onPress={() => { if (!save.isPending) setDraft(null); }} accessibilityLabel={t('common.close')} />
        <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <SafeAreaView edges={['bottom']} style={styles.sheet}>
            {draft ? (
              <View style={{ gap: 14 }}>
                <View style={styles.sheetHead}>
                  <Txt weight={700} style={{ fontSize: 19, flex: 1 }} accessibilityRole="header">
                    {t(draft.id ? 'catalog.editOption' : 'catalog.addOption')} · {t(`catalog.group_${kind}`)}
                  </Txt>
                  <Pressable accessibilityRole="button" accessibilityLabel={t('common.close')} disabled={save.isPending} onPress={() => setDraft(null)} hitSlop={10}>
                    <CloseIcon size={20} />
                  </Pressable>
                </View>
                <Field label={t('catalog.optionNameEn')} value={draft.name_en} onChangeText={(v) => setDraft({ ...draft, name_en: v })} editable={!save.isPending} maxLength={80} autoFocus />
                <Field label={t('catalog.optionNameTe')} value={draft.name_te} onChangeText={(v) => setDraft({ ...draft, name_te: v })} editable={!save.isPending} maxLength={80} />
                {kind === 'category' ? (
                  <View style={{ gap: 8 }}>
                    <Txt weight={700} style={{ fontSize: 13 }}>{t('catalog.categoryScope')}</Txt>
                    {draft.id ? (
                      <Txt style={styles.hint}>{audienceName(draft.audience_id)}</Txt>
                    ) : (
                      <View style={styles.chips}>
                        {[null, ...audiences.filter((o) => o.active).map((o) => o.id)].map((id) => {
                          const on = draft.audience_id === id;
                          return (
                            <Pressable key={id ?? 'all'} accessibilityRole="radio" accessibilityState={{ checked: on }} disabled={save.isPending}
                              onPress={() => setDraft({ ...draft, audience_id: id })} style={[styles.chip, on && styles.chipOn]}>
                              <Txt weight={600} style={{ color: on ? '#fff' : colors.stockDeep }}>{audienceName(id)}</Txt>
                            </Pressable>
                          );
                        })}
                      </View>
                    )}
                  </View>
                ) : null}
                {failure ? (
                  <Txt accessibilityRole="alert" style={{ color: colors.danger }}>
                    {failure}
                  </Txt>
                ) : null}
                <Pressable
                  accessibilityRole="button"
                  disabled={!draft.name_en.trim() || save.isPending}
                  onPress={submit}
                  style={[styles.saveBtn, (!draft.name_en.trim() || save.isPending) && { opacity: 0.5 }]}>
                  {save.isPending ? <ActivityIndicator color="#fff" /> : null}
                  <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
                    {save.isPending ? t('common.saving') : t('catalog.saveOption')}
                  </Txt>
                </Pressable>
              </View>
            ) : null}
          </SafeAreaView>
        </KeyboardAvoidingView>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 16, paddingBottom: 48, gap: 14, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 24 },
  hint: { fontSize: 13, color: colors.muted, lineHeight: 19 },
  sticky: { gap: 10, paddingVertical: 8, backgroundColor: colors.ground },
  segment: { flexDirection: 'row', backgroundColor: colors.chip, borderRadius: 14, padding: 4, gap: 4 },
  segmentItem: { flex: 1, minHeight: 48, borderRadius: 11, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 4 },
  segmentOn: { backgroundColor: colors.stock },
  searchRow: { flexDirection: 'row', gap: 8, alignItems: 'center' },
  search: { flex: 1, minWidth: 0, minHeight: 46, flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: '#fff', borderWidth: 1, borderColor: colors.border, borderRadius: 12, paddingHorizontal: 12 },
  searchInput: { flex: 1, minWidth: 0, fontSize: 15, color: colors.ink, paddingVertical: 10 },
  addBtn: { minHeight: 46, flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 14, borderRadius: 12, backgroundColor: colors.stock },
  panel: { backgroundColor: '#fff', borderRadius: 16, borderWidth: 1, borderColor: colors.line, overflow: 'hidden' },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingRight: 12 },
  rowLine: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.border },
  rowMain: { flex: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 12, paddingLeft: 14, minHeight: 56 },
  rowName: { fontSize: 16 },
  rowSub: { fontSize: 13, color: colors.muted },
  tag: { paddingHorizontal: 8, paddingVertical: 3, borderRadius: 999, backgroundColor: colors.chip },
  tagText: { fontSize: 11, color: colors.stockDeep },
  section: { fontSize: 14, color: colors.muted, marginTop: 6 },
  empty: { padding: 20, alignItems: 'center', backgroundColor: '#fff', borderRadius: 16, borderWidth: 1, borderColor: colors.line },
  error: { padding: 14, borderRadius: 14, backgroundColor: colors.dangerBg, gap: 10 },
  retry: { alignSelf: 'flex-start', minHeight: 44, justifyContent: 'center', paddingHorizontal: 14, borderRadius: 12, borderWidth: 1, borderColor: colors.stock },
  toast: { position: 'absolute', bottom: 24, alignSelf: 'center', flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: '#1C1B1A', paddingHorizontal: 16, paddingVertical: 10, borderRadius: 999 },
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: { backgroundColor: colors.ground, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 20, maxWidth: 560, width: '100%', alignSelf: 'center' },
  sheetHead: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { minHeight: 42, borderRadius: 999, paddingHorizontal: 14, justifyContent: 'center', backgroundColor: '#fff', borderWidth: 1, borderColor: colors.border },
  chipOn: { backgroundColor: colors.stock, borderColor: colors.stock },
  saveBtn: { minHeight: 52, borderRadius: 14, backgroundColor: colors.stock, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8 },
});
