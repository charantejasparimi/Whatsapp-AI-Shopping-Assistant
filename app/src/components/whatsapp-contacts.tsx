import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, TextInput, View } from 'react-native';
import { useTranslation } from 'react-i18next';

import { ApiError, request } from '@/lib/api';
import { colors, fontFamily } from '@/theme';

import { Txt } from './txt';

type Contact = { id: number; phone: string; name: string | null; enabled: boolean };
type ContactList = { contacts: Contact[]; max_enabled: number; auto_replies_enabled: boolean };
const GREEN = '#117C60';

export function WhatsAppContacts({ accessKey, onEdit }: { accessKey: string; onEdit?: () => void }) {
  const { t, i18n } = useTranslation();
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [limit, setLimit] = useState(3);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [refreshId, setRefreshId] = useState(0);
  const [editId, setEditId] = useState<number | null>(null);
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [enabled, setEnabled] = useState(true);
  const [removeId, setRemoveId] = useState<number | null>(null);
  const pending = useRef(false);
  const mounted = useRef(true);
  const generation = useRef(0);
  const headers: Record<string, string> = accessKey ? { 'X-WhatsApp-Admin-Key': accessKey } : {};
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const message = (e: unknown) => {
    if (e instanceof ApiError) {
      if (e.status === 401 || e.status === 403) return t('whatsappContacts.accessRequired');
      if (e.message === 'contact_exists') return t('whatsappContacts.duplicate');
      if (e.message === 'test_contact_limit') return t('whatsappContacts.limitError', { count: limit });
      if (e.status === 422) return t('whatsappContacts.invalidPhone');
      if (e.status === 404) return t('whatsappContacts.notFound');
    }
    return t('common.networkError');
  };
  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    generation.current++;
    queueMicrotask(() => { if (live) { setLoading(true); setContacts([]); setError(null); } });
    void request<ContactList>('/whatsapp/contacts', {
      cache: 'no-store', signal: controller.signal,
      headers: accessKey ? { 'X-WhatsApp-Admin-Key': accessKey } : {},
    }).then((result) => { if (live) { setContacts(result.contacts); setLimit(result.max_enabled); } })
      .catch((e) => { if (live) setError(e instanceof ApiError && [401,403].includes(e.status) ? t('whatsappContacts.accessRequired') : t('common.networkError')); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; controller.abort(); };
  }, [accessKey, refreshId, t]);
  const clear = () => { setEditId(null); setName(''); setPhone(''); setEnabled(true); setRemoveId(null); };
  const mutate = async (action: () => Promise<void>) => {
    if (pending.current) return;
    const version = generation.current;
    pending.current = true; setBusy(true); setError(null); setSaved(false);
    try { await action(); if (mounted.current && version === generation.current) setSaved(true); }
    catch (e) { if (mounted.current && version === generation.current) setError(message(e)); }
    finally { pending.current = false; if (mounted.current) setBusy(false); }
  };
  const save = () => void mutate(async () => {
    const version = generation.current;
    const contact = await request<Contact>(editId === null ? '/whatsapp/contacts' : `/whatsapp/contacts/${editId}`, {
      method: editId === null ? 'POST' : 'PATCH', headers,
      json: { phone: phone.trim(), name: name.trim() || null, enabled },
    });
    if (mounted.current && version === generation.current) {
      setContacts((old) => [...old.filter((c) => c.id !== contact.id), contact].sort((a,b) => a.id-b.id)); clear();
    }
  });
  const toggle = (contact: Contact) => void mutate(async () => {
    const version = generation.current;
    const updated = await request<Contact>(`/whatsapp/contacts/${contact.id}`, { method: 'PATCH', headers, json: { enabled: !contact.enabled } });
    if (mounted.current && version === generation.current) setContacts((old) => old.map((c) => c.id === updated.id ? updated : c));
  });
  const remove = (contact: Contact) => void mutate(async () => {
    const version = generation.current;
    await request<void>(`/whatsapp/contacts/${contact.id}`, { method: 'DELETE', headers });
    if (mounted.current && version === generation.current) { setContacts((old) => old.filter((c) => c.id !== contact.id)); if (editId === contact.id) clear(); setRemoveId(null); }
  });
  const enabledCount = contacts.filter((c) => c.enabled).length;
  const wasEnabled = contacts.find((c) => c.id === editId)?.enabled ?? false;
  const atLimit = enabled && !wasEnabled && enabledCount >= limit;
  return <View style={styles.section}>
    <Txt weight={700} style={{ fontSize: 20 }} accessibilityRole="header">{t('whatsappContacts.title')}</Txt>
    <Txt style={styles.hint}>{t('whatsappContacts.hint')}</Txt>
    <Txt weight={700} style={{ color: GREEN }} accessibilityLiveRegion="polite">{t('whatsappContacts.count', { enabled: enabledCount, limit })}</Txt>
    {loading ? <ActivityIndicator color={GREEN} /> : <>
      <View style={styles.editor}>
        <Txt weight={700} style={{ fontSize: 16 }}>{t(editId === null ? 'whatsappContacts.add' : 'whatsappContacts.edit')}</Txt>
        <View style={{ gap: 6 }}>
          <Txt weight={700} style={styles.label}>{t('whatsappContacts.name')}</Txt>
          <TextInput value={name} onChangeText={setName} editable={!busy} maxLength={80} accessibilityLabel={t('whatsappContacts.name')}
            style={[styles.input,{fontFamily:fontFamily(i18n.language,400)}]} />
        </View>
        <View style={{ gap: 6 }}>
          <Txt weight={700} style={styles.label}>{t('whatsappContacts.phone')}</Txt>
          <TextInput value={phone} onChangeText={setPhone} editable={!busy} maxLength={45} keyboardType="phone-pad" autoCapitalize="none" autoCorrect={false}
            placeholder="+91 98765 43210" accessibilityLabel={t('whatsappContacts.phone')} style={[styles.input,{fontFamily:fontFamily(i18n.language,400)}]} />
          <Txt style={styles.hint}>{t('whatsappContacts.phoneHint')}</Txt>
        </View>
        <Pressable accessibilityRole="checkbox" accessibilityState={{ checked:enabled,disabled:busy }} disabled={busy} onPress={() => setEnabled((v)=>!v)} style={styles.checkbox}>
          <View style={[styles.check,enabled&&{backgroundColor:GREEN,borderColor:GREEN}]}><Txt style={{color:'#fff'}}>{enabled?'✓':''}</Txt></View>
          <Txt weight={600} style={{flex:1,fontSize:14}}>{t('whatsappContacts.enabled')}</Txt>
        </Pressable>
        {atLimit ? <Txt style={{fontSize:13,color:colors.danger}}>{t('whatsappContacts.limitError',{count:limit})}</Txt> : null}
        <View style={styles.row}>
          <Button label={t(editId === null ? 'whatsappContacts.add' : 'whatsappContacts.save')} primary disabled={busy||!phone.trim()||atLimit} onPress={save} />
          {editId !== null ? <Button label={t('whatsappContacts.cancel')} disabled={busy} onPress={clear} /> : null}
          {busy ? <ActivityIndicator color={GREEN} /> : null}
        </View>
      </View>
      {!contacts.length ? <Txt style={styles.hint}>{t('whatsappContacts.empty')}</Txt> : null}
      {contacts.map((contact) => <View key={contact.id} style={styles.contact}>
        {contact.name ? <Txt weight={700} style={{fontSize:16}}>{contact.name}</Txt> : null}
        <Txt weight={600} selectable style={{fontSize:16}}>{contact.phone}</Txt>
        <Txt style={[styles.hint,{color:contact.enabled?GREEN:colors.muted}]}>{t(contact.enabled?'whatsappContacts.active':'whatsappContacts.disabled')}</Txt>
        <View style={styles.row}>
          <Button label={t('whatsappContacts.edit')} disabled={busy} onPress={() => { setEditId(contact.id);setName(contact.name??'');setPhone(contact.phone);setEnabled(contact.enabled);setRemoveId(null);setSaved(false);setError(null);onEdit?.(); }} />
          <Button label={t(contact.enabled?'whatsappContacts.disable':'whatsappContacts.enable')} disabled={busy||editId!==null||(!contact.enabled&&enabledCount>=limit)} onPress={() => toggle(contact)} />
          <Button label={t('whatsappContacts.remove')} disabled={busy} onPress={() => setRemoveId(contact.id)} />
        </View>
        {removeId === contact.id ? <View style={{gap:8}}>
          <Txt style={styles.hint}>{t('whatsappContacts.removeConfirm')}</Txt>
          <View style={styles.row}><Button label={t('whatsappContacts.confirmRemove')} disabled={busy} onPress={() => remove(contact)} /><Button label={t('whatsappContacts.cancel')} disabled={busy} onPress={() => setRemoveId(null)} /></View>
        </View> : null}
      </View>)}
    </>}
    {saved ? <Txt style={{color:GREEN,fontSize:14}} accessibilityLiveRegion="polite">{t('whatsappContacts.saved')}</Txt> : null}
    {error ? <View style={{gap:8}} accessibilityRole="alert"><Txt style={{color:colors.danger,fontSize:14}}>{error}</Txt><Button label={t('common.tryAgain')} disabled={busy} onPress={() => setRefreshId((v)=>v+1)} /></View> : null}
    <Txt style={styles.hint}>{t('whatsappContacts.notActive')}</Txt>
  </View>;
}
function Button({label,onPress,disabled=false,primary=false}:{label:string;onPress:()=>void;disabled?:boolean;primary?:boolean}){
  return <Pressable accessibilityRole="button" accessibilityState={{disabled}} disabled={disabled} onPress={onPress} style={[styles.button,primary&&{backgroundColor:GREEN},disabled&&{opacity:.45}]}>
    <Txt weight={700} style={{fontSize:14,color:primary?'#fff':GREEN}}>{label}</Txt>
  </Pressable>;
}
const styles=StyleSheet.create({
  section:{gap:14,backgroundColor:'#fff',borderWidth:1,borderColor:colors.line,borderRadius:18,padding:18},
  hint:{fontSize:13,lineHeight:21,color:colors.muted},
  label:{fontSize:13},
  input:{minHeight:50,borderWidth:1,borderColor:colors.border,borderRadius:12,paddingHorizontal:12,fontSize:16,color:colors.ink,backgroundColor:'#fff'},
  editor:{gap:12,borderWidth:1,borderColor:'#B7DACC',backgroundColor:'#F5FBF7',padding:12,borderRadius:14},
  row:{flexDirection:'row',gap:8,flexWrap:'wrap',alignItems:'center'},
  checkbox:{minHeight:44,flexDirection:'row',gap:10,alignItems:'center'},
  check:{width:24,height:24,borderRadius:6,borderWidth:1,borderColor:colors.border,alignItems:'center',justifyContent:'center'},
  button:{minHeight:44,borderWidth:1,borderColor:GREEN,borderRadius:10,paddingHorizontal:12,paddingVertical:10,justifyContent:'center',alignItems:'center'},
  contact:{gap:8,paddingTop:14,borderTopWidth:1,borderTopColor:colors.line},
});
