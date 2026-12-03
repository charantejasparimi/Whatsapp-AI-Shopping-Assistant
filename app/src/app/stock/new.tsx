import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useTranslation } from 'react-i18next';

import { ColoursForm, emptyForm, ModelFieldsForm, toFields, type FormValues } from '@/components/model-form';
import { TopBar } from '@/components/top-bar';
import { Txt } from '@/components/txt';
import { parsePost, type PostDraft } from '@/lib/ai';
import { ApiError } from '@/lib/api';
import { useCreateModel, type NewColour } from '@/lib/stock';
import { colors, fontFamily } from '@/theme';

export default function NewModel() {
  const { t } = useTranslation();
  const params = useLocalSearchParams<{ paste?: string; collage?: string }>();
  const paste = params.paste === '1';
  const collage = params.collage === '1';
  const [values, setValues] = useState<FormValues>(emptyForm);
  const [checks, setChecks] = useState<Set<keyof FormValues>>(new Set());
  const [colours, setColours] = useState<NewColour[]>([]);
  const [rawText, setRawText] = useState<string | null>(null);
  const [errors, setErrors] = useState<Partial<Record<keyof FormValues, string>>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const create = useCreateModel();

  const onChange = (v: FormValues, edited?: keyof FormValues) => {
    setValues(v);
    if (edited && checks.has(edited)) setChecks((c) => new Set([...c].filter((k) => k !== edited)));
  };

  const applyDraft = (d: PostDraft, text: string) => {
    setRawText(text);
    setValues((v) => ({
      ...v,
      brand: d.brand ?? v.brand,
      code: d.code ?? v.code,
      title_en: d.title_en ?? v.title_en,
      fabric: d.fabric ?? v.fabric,
      price: d.price != null ? String(d.price) : v.price,
    }));
    setChecks(new Set(d.filled as (keyof FormValues)[]));
    if (d.colours.length || d.sizes.length) {
      const keys = d.colours.length ? d.colours : [];
      setColours(keys.map((key) => ({ key, sizes: d.sizes.map((label) => ({ label, qty: 0 })) })));
    }
  };

  const save = () => {
    const { fields, errors: e } = toFields(values, t);
    setErrors(e);
    if (!fields) return;
    setFailure(null);
    create.mutate(
      { ...fields, colours, raw_text: rawText },
      {
        onSuccess: (m) => router.replace(collage ? `/stock/${m.id}/collage` : `/stock/${m.id}`),
        onError: (err) =>
          setFailure(err instanceof ApiError && err.status === 409 ? t('stock.form.duplicate') : t('common.networkError')),
      },
    );
  };

  return (
    <SafeAreaView style={styles.screen}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
          <TopBar backLabel={t('stock.title')} backTo="/stock" />
          <Txt weight={700} style={styles.title} accessibilityRole="header">
            {t('stock.form.newTitle')}
          </Txt>
          {collage ? <Txt style={{ color: colors.muted }}>{t('collage.newHint')}</Txt> : null}
          {paste ? <PastePanel onDraft={applyDraft} /> : null}
          <ModelFieldsForm
            values={values}
            errors={errors}
            onChange={onChange}
            checks={checks}
            onTranslated={(f) => setChecks((c) => new Set([...c, f]))}
          />
          <ColoursForm value={colours} onChange={setColours} />
          {failure ? (
            <View style={styles.notice} accessibilityRole="alert">
              <Txt weight={600} style={{ color: colors.danger, fontSize: 14 }}>
                {failure}
              </Txt>
            </View>
          ) : null}
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ busy: create.isPending }}
            disabled={create.isPending}
            onPress={save}
            style={({ pressed }) => [styles.save, (pressed || create.isPending) && { opacity: 0.85 }]}>
            {create.isPending ? <ActivityIndicator color="#fff" /> : null}
            <Txt weight={700} style={{ color: '#fff', fontSize: 16 }}>
              {create.isPending ? t('common.saving') : t('stock.form.save')}
            </Txt>
          </Pressable>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

// Paste a WhatsApp post; the AI suggests the fields and the owner checks them.
function PastePanel({ onDraft }: { onDraft: (d: PostDraft, text: string) => void }) {
  const { t, i18n } = useTranslation();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ kind: 'done' | 'nothing' | 'failed'; minOrder?: number | null } | null>(null);

  const read = async () => {
    setBusy(true);
    setStatus(null);
    try {
      const d = await parsePost(text.trim());
      const found = d.filled.length + d.colours.length + d.sizes.length > 0 || d.market_price;
      if (found) onDraft(d, text.trim());
      setStatus({ kind: found ? 'done' : 'nothing', minOrder: d.min_order });
    } catch {
      setStatus({ kind: 'failed' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.paste}>
      <Txt weight={700} style={{ fontSize: 13 }} nativeID="postLabel">
        {t('stock.paste.label')}
      </Txt>
      <TextInput
        value={text}
        onChangeText={setText}
        multiline
        placeholder={t('stock.paste.placeholder')}
        placeholderTextColor="#9A958B"
        accessibilityLabel={t('stock.paste.label')}
        accessibilityLabelledBy="postLabel"
        textAlignVertical="top"
        maxLength={4000}
        style={[styles.pasteInput, { fontFamily: fontFamily(i18n.language, 400) }]}
      />
      <Pressable
        accessibilityRole="button"
        disabled={text.trim().length < 3 || busy}
        onPress={() => void read()}
        style={[styles.read, (text.trim().length < 3 || busy) && { opacity: 0.5 }]}>
        {busy ? <ActivityIndicator color="#fff" /> : null}
        <Txt weight={700} style={{ color: '#fff', fontSize: 15 }}>
          {busy ? t('stock.paste.reading') : t('stock.paste.read')}
        </Txt>
      </Pressable>
      {status ? (
        <View
          accessibilityLiveRegion="polite"
          style={[styles.status, { backgroundColor: status.kind === 'done' ? '#FFF3C4' : colors.dangerBg }]}>
          <Txt weight={600} style={{ fontSize: 13, color: status.kind === 'done' ? '#5C4400' : colors.danger }}>
            {t(`stock.paste.${status.kind}`)}
          </Txt>
          {status.kind === 'done' && status.minOrder ? (
            <Txt style={{ fontSize: 13, color: '#5C4400', marginTop: 4 }}>{t('stock.paste.minOrder', { count: status.minOrder })}</Txt>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.ground },
  body: { paddingHorizontal: 20, paddingBottom: 32, gap: 16, maxWidth: 560, width: '100%', alignSelf: 'center' },
  title: { fontSize: 26, letterSpacing: -0.2 },
  notice: { backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 },
  paste: { backgroundColor: '#fff', borderWidth: 1, borderColor: colors.line, borderRadius: 16, padding: 12, gap: 10 },
  pasteInput: {
    minHeight: 140,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 12,
    fontSize: 15,
    color: colors.ink,
    backgroundColor: colors.ground,
  },
  read: {
    minHeight: 50,
    borderRadius: 12,
    backgroundColor: colors.ink,
    flexDirection: 'row',
    gap: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  status: { borderRadius: 10, padding: 12 },
  save: {
    minHeight: 54,
    borderRadius: 14,
    backgroundColor: colors.stock,
    flexDirection: 'row',
    gap: 10,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 4,
  },
});
