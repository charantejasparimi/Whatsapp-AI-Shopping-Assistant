import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState, type ComponentRef } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { Field } from '@/components/field';
import { StockTabs } from '@/components/stock-tabs';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { ApiError, request } from '@/lib/api';
import { colors, fontFamily } from '@/theme';

type Kind = 'audience' | 'category' | 'fabric';
type Option = { id: number; kind: Kind; name_en: string; name_te: string | null; audience_id: number | null; active: boolean; sort: number };
type Draft = { id?: number; name_en: string; name_te: string; audience_id: number | null };
const emptyDraft = (): Draft => ({ name_en: '', name_te: '', audience_id: null });

export default function StockOptions() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const scrollRef = useRef<ComponentRef<typeof ScrollView>>(null);
  const options = useQuery({ queryKey: ['stock', 'options'], queryFn: ({ signal }) => request<Option[]>('/stock/options', { signal }) });
  const [kind, setKind] = useState<Kind>('category');
  const [search, setSearch] = useState('');
  const [draft, setDraft] = useState<Draft | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const name = (o: Option) => i18n.language === 'te' && o.name_te ? o.name_te : o.name_en;
  const audiences = (options.data ?? []).filter((o) => o.kind === 'audience');
  const audienceName = (id: number | null) => id === null ? t('catalog.allAudiences') : name(audiences.find((o) => o.id === id) ?? { name_en: '', name_te: null } as Option);
  const entries = (options.data ?? []).filter((o) => o.kind === kind && `${o.name_en} ${o.name_te ?? ''}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  const save = useMutation({
    mutationFn: ({ id, body }: { id?: number; body: object }) => request<Option>(id ? `/stock/options/${id}` : '/stock/options', { method: id ? 'PATCH' : 'POST', json: body }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['stock'] }); setDraft(null); setSaved(true); },
    onError: (error) => setFailure(error instanceof ApiError && error.status === 409 ? t('catalog.duplicateOption') : t('common.networkError')),
  });
  const submit = () => {
    if (!draft?.name_en.trim()) return;
    setFailure(null); setSaved(false);
    save.mutate({ id: draft.id, body: {
      name_en: draft.name_en.trim(), name_te: draft.name_te.trim() || null,
      ...(draft.id ? {} : { kind, audience_id: kind === 'category' ? draft.audience_id : null }),
    } });
  };
  const chooseKind = (value: Kind) => { setKind(value); setSearch(''); setDraft(null); setFailure(null); setSaved(false); };

  return (
    <SafeAreaView style={styles.screen}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={scrollRef} contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
          <TopBar backLabel={t('stock.title')} backTo="/stock" />
          <StockTabs active="options" />
          <Txt weight={700} style={styles.title} accessibilityRole="header">{t('catalog.optionsTitle')}</Txt>
          <Txt style={styles.hint}>{t('catalog.optionsHint')}</Txt>
          <View style={styles.row}>
            {(['audience', 'category', 'fabric'] as const).map((value) => (
              <Pressable key={value} accessibilityRole="tab" accessibilityState={{ selected: kind === value }} disabled={save.isPending} onPress={() => chooseKind(value)} style={[styles.group, kind === value && styles.groupOn]}>
                <Txt weight={700} style={{ color: kind === value ? '#fff' : colors.stockDeep }}>{t(`catalog.group_${value}`)}</Txt>
              </Pressable>
            ))}
          </View>
          {options.isPending ? <ActivityIndicator color={colors.stock} /> : options.isError ? (
            <View style={styles.error} accessibilityRole="alert">
              <Txt style={{ color: colors.danger }}>{t('common.networkError')}</Txt>
              <Action label={t('catalog.retry')} onPress={() => void options.refetch()} />
            </View>
          ) : <>
            <TextInput value={search} onChangeText={setSearch} accessibilityLabel={t('catalog.searchOptions')} placeholder={t('catalog.searchOptions')} placeholderTextColor="#9A958B" style={[styles.search, { fontFamily: fontFamily(i18n.language, 400) }]} />
            {!draft ? <Action label={t('catalog.addOption')} disabled={save.isPending} primary onPress={() => { setDraft(emptyDraft()); setFailure(null); setSaved(false); }} /> : null}
            {draft ? <View style={styles.editor}>
              <Txt weight={700} style={{ fontSize: 18 }} accessibilityRole="header">{t(draft.id ? 'catalog.editOption' : 'catalog.addOption')}</Txt>
              <Field label={t('catalog.optionNameEn')} value={draft.name_en} onChangeText={(value) => setDraft({ ...draft, name_en: value })} editable={!save.isPending} maxLength={80} autoFocus />
              <Field label={t('catalog.optionNameTe')} value={draft.name_te} onChangeText={(value) => setDraft({ ...draft, name_te: value })} editable={!save.isPending} maxLength={80} />
              {kind === 'category' ? <>
                <Txt weight={700} style={{ fontSize: 13 }}>{t('catalog.categoryScope')}</Txt>
                {draft.id ? <Txt style={styles.hint}>{audienceName(draft.audience_id)}</Txt> : <View style={styles.row}>
                  {[null, ...audiences.filter((o) => o.active).map((o) => o.id)].map((id) => <Pressable key={id ?? 'all'} accessibilityRole="radio" accessibilityState={{ checked: draft.audience_id === id }} disabled={save.isPending} onPress={() => setDraft({ ...draft, audience_id: id })} style={[styles.group, draft.audience_id === id && styles.groupOn]}>
                    <Txt weight={600} style={{ color: draft.audience_id === id ? '#fff' : colors.stockDeep }}>{audienceName(id)}</Txt>
                  </Pressable>)}
                </View>}
              </> : null}
              <View style={styles.row}>
                <Action label={save.isPending ? t('common.saving') : t('catalog.saveOption')} primary disabled={!draft.name_en.trim() || save.isPending} onPress={submit} />
                <Action label={t('catalog.cancelEdit')} disabled={save.isPending} onPress={() => { setDraft(null); setFailure(null); }} />
              </View>
            </View> : null}
            {saved ? <Txt accessibilityLiveRegion="polite" style={{ color: colors.ok }}>{t('catalog.optionSaved')}</Txt> : null}
            {failure ? <Txt accessibilityRole="alert" style={{ color: colors.danger }}>{failure}</Txt> : null}
            {!entries.length ? <Txt style={styles.hint}>{t('catalog.noOptions')}</Txt> : null}
            {entries.map((option) => <View key={option.id} style={[styles.card, !option.active && { backgroundColor: colors.chip }]}>
              <View style={{ flex: 1, gap: 4 }}>
                <Txt weight={700} style={{ fontSize: 17 }}>{name(option)}</Txt>
                {option.name_te && i18n.language !== 'te' ? <Txt style={styles.hint}>{option.name_te}</Txt> : null}
                {i18n.language === 'te' && option.name_te ? <Txt style={styles.hint}>{option.name_en}</Txt> : null}
                {option.kind === 'category' ? <Txt style={styles.hint}>{audienceName(option.audience_id)}</Txt> : null}
                {!option.active ? <Txt weight={600} style={{ fontSize: 12, color: colors.muted }}>{t('catalog.hiddenOption')}</Txt> : null}
                <View style={styles.row}>
                  <Action label={t('catalog.editOption')} disabled={save.isPending} onPress={() => { setDraft({ id: option.id, name_en: option.name_en, name_te: option.name_te ?? '', audience_id: option.audience_id }); setFailure(null); setSaved(false); scrollRef.current?.scrollTo({ y: 0, animated: true }); }} />
                  <Action label={t(option.active ? 'catalog.hideOption' : 'catalog.showOption')} disabled={save.isPending || draft !== null} onPress={() => { setFailure(null); setSaved(false); save.mutate({ id: option.id, body: { active: !option.active } }); }} />
                </View>
              </View>
            </View>)}
          </>}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function Action({ label, onPress, disabled = false, primary = false }: { label: string; onPress: () => void; disabled?: boolean; primary?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress} style={[styles.action, primary && styles.primary, disabled && { opacity: 0.5 }]}>
    <Txt weight={700} style={{ color: primary ? '#fff' : colors.stockDeep }}>{label}</Txt>
  </Pressable>;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 40, gap: 14, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 26 },
  hint: { fontSize: 13, color: colors.muted, lineHeight: 21 },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  group: { minHeight: 46, borderRadius: 999, paddingHorizontal: 15, paddingVertical: 10, backgroundColor: '#fff', borderWidth: 1, borderColor: colors.border, justifyContent: 'center' },
  groupOn: { backgroundColor: colors.stock, borderColor: colors.stock },
  search: { minHeight: 50, backgroundColor: '#fff', borderWidth: 1, borderColor: colors.border, borderRadius: 12, paddingHorizontal: 14, color: colors.ink, fontSize: 16 },
  editor: { gap: 14, padding: 16, borderWidth: 2, borderColor: colors.stock, borderRadius: 18, backgroundColor: '#fff' },
  card: { flexDirection: 'row', gap: 12, padding: 16, borderWidth: 1, borderColor: colors.line, borderRadius: 16, backgroundColor: '#fff' },
  action: { minHeight: 44, paddingHorizontal: 14, paddingVertical: 10, justifyContent: 'center', alignItems: 'center', borderRadius: 12, borderWidth: 1, borderColor: colors.stock },
  primary: { backgroundColor: colors.stock },
  error: { padding: 14, borderRadius: 14, backgroundColor: colors.dangerBg, gap: 10 },
});
