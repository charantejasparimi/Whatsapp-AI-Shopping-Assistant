import fs from 'node:fs/promises';
import path from 'node:path';

const PHONE_JID = /^([1-9][0-9]{7,14})(?::[0-9]+)?@s\.whatsapp\.net$/;
const LID_JID = /^([0-9]+)(?::[0-9]+)?@lid$/;
const canonicalJid = (jid) => typeof jid === 'string' ? jid.replace(/:[0-9]+@/, '@') : '';
const phoneForJid = (jid) => { const match = PHONE_JID.exec(jid ?? ''); return match ? '+' + match[1] : null; };
const seconds = (value) => {
  const number = typeof value === 'number' ? value : Number(value?.toString?.());
  return Number.isFinite(number) && number > 0 ? Math.floor(number) : null;
};
function messageContent(message) {
  let content = message?.message;
  for (let depth = 0; depth < 5 && content; depth++) {
    const wrapped = content.ephemeralMessage ?? content.viewOnceMessage ?? content.viewOnceMessageV2 ?? content.documentWithCaptionMessage;
    if (!wrapped?.message) break;
    content = wrapped.message;
  }
  return content;
}
export function messageText(message) {
  const content = messageContent(message);
  if (!content) return null;
  const text = content.conversation ?? content.extendedTextMessage?.text;
  if (typeof text === 'string' && text.trim()) return text.slice(0, 4000);
  if (content.imageMessage) return ('[Photo]' + (content.imageMessage.caption ? ' ' + content.imageMessage.caption : '')).slice(0, 4000);
  if (content.audioMessage) return '[Voice note]';
  if (content.videoMessage) return '[Video]';
  if (content.documentMessage) return '[Document]';
  return null; // Receipts, reactions, protocol messages and unsupported control events are not chat inputs.
}

/** Quoted content is untrusted context, not proof that a product belongs to this chat. */
export function messageContext(message) {
  const content = messageContent(message);
  const context = content?.extendedTextMessage?.contextInfo ?? content?.imageMessage?.contextInfo
    ?? content?.audioMessage?.contextInfo ?? content?.videoMessage?.contextInfo ?? content?.documentMessage?.contextInfo;
  if (!context) return {};
  const result = {};
  if (typeof context.stanzaId === 'string' && context.stanzaId.length > 0 && context.stanzaId.length <= 150) result.reply_to_id = context.stanzaId;
  const quoted = messageText({ message: context.quotedMessage });
  if (quoted) result.quoted_text = quoted.slice(0, 1000);
  if (typeof context.isForwarded === 'boolean') result.is_forwarded = context.isForwarded;
  if (typeof context.forwardingScore === 'number' && context.forwardingScore > 0) result.is_forwarded = true;
  return result;
}

/** Metadata only: outgoing IDs are durably recorded before the socket can emit its own echo. */
export class SentIds {
  constructor(file) { this.file = file; this.ids = new Set(); this.write = Promise.resolve(); }
  async load() {
    await this.write;
    try {
      const data = JSON.parse(await fs.readFile(this.file, 'utf8'));
      if (!Array.isArray(data) || data.some((x) => typeof x !== 'string')) throw new Error('invalid outgoing IDs');
      this.ids = new Set(data.slice(-1000));
    } catch (error) { if (error.code !== 'ENOENT') throw new Error('Outgoing message metadata unavailable'); }
  }
  has(chat, id) { return this.ids.has(canonicalJid(chat) + '|' + id); }
  async add(chat, id) {
    this.ids.add(canonicalJid(chat) + '|' + id);
    if (this.ids.size > 1000) this.ids.delete(this.ids.values().next().value);
    const values = [...this.ids];
    this.write = this.write.then(async () => {
      await fs.mkdir(path.dirname(this.file), { recursive: true, mode: 0o700 });
      const temporary = this.file + '.tmp';
      await fs.writeFile(temporary, JSON.stringify(values), { mode: 0o600 });
      await fs.rename(temporary, this.file);
    });
    await this.write;
  }
}

export class Messaging {
  constructor({ socket, api, sentIds, makeMessageId, now = Date.now, schedule = setInterval, cancel = clearInterval }) {
    Object.assign(this, { socket, api, sentIds, makeMessageId, now, schedule, cancel });
    this.config = { enabled: false, self_chat: false, contacts: [] };
    this.allowedJids = new Set(); this.configAt = 0; this.closed = false; this.ready = false;
    this.queues = new Map(); this.waiting = new Map(); this.raw = new WeakMap(); this.seen = new Set(); this.refreshing = null;
    this.upsert = (event) => { void this.ingest(event).catch(() => {}); };
    this.history = (event) => { void this.ingest({ messages: event.messages ?? [], type: 'history' }).catch(() => {}); };
  }
  async start() {
    await this.sentIds.load();
    if (this.closed) return this;
    this.socket.ev.on('messages.upsert', this.upsert);
    this.socket.ev.on('messaging-history.set', this.history);
    await this.refresh();
    if (this.closed) return this;
    this.timer = this.schedule(() => { void this.refresh().catch(() => {}); }, 3000);
    this.timer?.unref?.();
    return this;
  }
  snapshot() { const fresh = this.ready && !this.closed && this.now() - this.configAt <= 10_000; return { messaging_ready: fresh, auto_replies_enabled: fresh && this.config.enabled }; }
  acceptsJid(jid) {
    return !this.closed && this.ready && this.now() - this.configAt <= 10_000 && this.allowedJids.has(canonicalJid(jid));
  }
  async refresh() {
    if (this.refreshing) return this.refreshing;
    this.refreshing = (async () => {
      try {
        const config = await this.api('config');
        if (typeof config.enabled !== 'boolean' || typeof config.self_chat !== 'boolean' || !Array.isArray(config.contacts) || config.contacts.length > 3 || config.contacts.some((x) => !/^\+[1-9][0-9]{7,14}$/.test(x))) throw new Error('invalid config');
        const allowed = new Set(config.contacts.map((phone) => phone.slice(1) + '@s.whatsapp.net'));
        for (const pn of [...allowed]) {
          const lid = await this.socket.signalRepository?.lidMapping?.getLIDForPN?.(pn);
          if (LID_JID.test(lid ?? '')) allowed.add(canonicalJid(lid));
        }
        if (this.closed) return false;
        this.config = config; this.allowedJids = allowed; this.configAt = this.now(); this.ready = true;
        return true;
      } catch {
        this.ready = false; this.config.enabled = false; this.allowedJids.clear();
        return false;
      } finally { this.refreshing = null; }
    })();
    return this.refreshing;
  }
  async resolve(jid) {
    jid = canonicalJid(jid);
    if (PHONE_JID.test(jid)) return phoneForJid(jid);
    if (!LID_JID.test(jid)) return null;
    // Only the library's authenticated identity mapping is trusted; never infer a phone from a LID.
    const pn = await this.socket.signalRepository?.lidMapping?.getPNForLID?.(jid);
    return phoneForJid(pn);
  }
  async ingest({ messages = [], type }) {
    if (this.closed || !Array.isArray(messages) || !await this.refresh()) return;
    const source = type === 'notify' ? 'live' : 'history';
    const grouped = new Map();
    // Bounded transient selection: retain no more than ten eligible records per chat in this batch.
    for (const message of messages) {
      const key = message?.key;
      if (!key?.id || typeof key.id !== 'string' || key.id.length > 150) continue;
      const chat = canonicalJid(key.remoteJid);
      if (!PHONE_JID.test(chat) && !LID_JID.test(chat)) continue;
      if (this.sentIds.has(chat, key.id)) continue;
      const phone = await this.resolve(chat);
      if (!phone || !this.config.contacts.includes(phone)) continue;
      const selfPhone = phoneForJid(this.socket.user?.id ?? this.socket.authState?.creds?.me?.id);
      const self = phone === selfPhone;
      if (self && !this.config.self_chat) continue;
      const text = messageText(message), timestamp = seconds(message.messageTimestamp);
      if (!text || !timestamp) continue;
      const event = { message_id: key.id, chat_jid: chat, sender_phone: phone, text, timestamp,
        from_me: key.fromMe === true, source, bot_echo: false, self_chat: self, ...messageContext(message) };
      this.raw.set(event, message);
      const rows = grouped.get(chat) ?? []; rows.push(event);
      rows.sort((a, b) => a.timestamp - b.timestamp || a.message_id.localeCompare(b.message_id));
      if (rows.length > 10) rows.shift();
      grouped.set(chat, rows);
    }
    await Promise.all([...grouped.entries()].flatMap(([chat, events]) => events.map((event) => {
      const id = chat + '|' + event.message_id;
      if (this.seen.has(id)) return Promise.resolve();
      this.seen.add(id); if (this.seen.size > 2000) this.seen.delete(this.seen.values().next().value);
      // An owner's genuine response must cancel an AI job without waiting behind it.
      if (event.from_me && !event.self_chat && source === 'live') return this.process(event);
      // Count live customer messages still waiting behind a running job, so a slower reply to an
      // earlier message is not delivered after the customer has already moved on.
      const counted = source === 'live';
      if (counted) this.waiting.set(chat, (this.waiting.get(chat) ?? 0) + 1);
      const previous = this.queues.get(chat) ?? Promise.resolve();
      const next = previous.catch(() => {}).then(() => {
        if (counted) {
          const left = (this.waiting.get(chat) ?? 1) - 1;
          if (left > 0) this.waiting.set(chat, left); else this.waiting.delete(chat);
        }
        return this.process(event);
      });
      this.queues.set(chat, next);
      return next.finally(() => { if (this.queues.get(chat) === next) this.queues.delete(chat); });
    })));
  }
  async permit(event, replyToken) {
    if (this.closed || !await this.refresh() || !this.config.enabled || !this.config.contacts.includes(event.sender_phone) || (event.self_chat && !this.config.self_chat)) return false;
    const result = await this.api('permit', { reply_token: replyToken, chat_jid: event.chat_jid });
    return result.allowed === true && !this.closed;
  }
  async process(event) {
    if (this.closed || !await this.refresh() || !this.config.contacts.includes(event.sender_phone) || (event.self_chat && !this.config.self_chat)) return;
    const result = await this.api('event', event);
    if (event.source !== 'live' || (event.from_me && !event.self_chat) || this.now() / 1000 - event.timestamp > 600 || event.timestamp > this.now() / 1000 + 60) return;
    if (typeof result.reply !== 'string' || !result.reply.trim() || result.reply.length > 8000 || typeof result.reply_token !== 'string' || !result.reply_token) return;
    let messageId, textSent = false;
    const references = [];
    if (this.waiting.get(event.chat_jid) > 0) {
      // A newer customer message is queued for this chat: its own reply supersedes this stale one.
      try { await this.api('delivery', { reply_token: result.reply_token, chat_jid: event.chat_jid, status: 'failed', references }); } catch { /* Sanitized status only. */ }
      return;
    }
    try {
      // The permit is per reply token, so one check covers the text and its product photos.
      if (!await this.permit(event, result.reply_token)) return;
      messageId = this.makeMessageId(this.socket.user?.id);
      await this.sentIds.add(event.chat_jid, messageId);
      if (this.closed) return;
      // Quote the customer's message so the question/answer pairing is visible in WhatsApp.
      const quoted = { key: { remoteJid: event.chat_jid, id: event.message_id, fromMe: event.from_me },
        message: this.raw.get(event)?.message ?? { conversation: event.text } };
      const sent = await this.socket.sendMessage(event.chat_jid, { text: result.reply }, { messageId, quoted });
      if (sent?.key?.id && sent.key.id !== messageId) await this.sentIds.add(event.chat_jid, sent.key.id);
      if (!sent?.key?.id) throw new Error('Missing send acknowledgement');
      messageId = sent.key.id; textSent = true;
      if (Number.isSafeInteger(result.product_id) && result.product_id > 0) {
        const reference = { message_id: messageId, product_id: result.product_id };
        if (typeof result.colour_key === 'string' && /^[a-z0-9_-]{1,30}$/.test(result.colour_key)) reference.colour_key = result.colour_key;
        references.push(reference);
      }
      for (const photo of (Array.isArray(result.images) ? result.images.slice(0, 3) : [])) {
        // Images must come from backend-generated product storage URLs, never customer/AI fetch targets.
        if (typeof photo?.url !== 'string' || photo.url.length > 4000 || !photo.url.startsWith('https://')) continue;
        const imageId = this.makeMessageId(this.socket.user?.id);
        await this.sentIds.add(event.chat_jid, imageId);
        if (this.closed) break;
        const image = await this.socket.sendMessage(event.chat_jid, { image: { url: photo.url }, caption: typeof photo.caption === 'string' ? photo.caption.slice(0, 1000) : undefined }, { messageId: imageId });
        if (image?.key?.id && image.key.id !== imageId) await this.sentIds.add(event.chat_jid, image.key.id);
        if (!image?.key?.id) throw new Error('Missing image send acknowledgement');
        if (Number.isSafeInteger(photo.product_id) && photo.product_id > 0) {
          const reference = { message_id: image.key.id, product_id: photo.product_id };
          if (typeof photo.colour_key === 'string' && /^[a-z0-9_-]{1,30}$/.test(photo.colour_key)) reference.colour_key = photo.colour_key;
          references.push(reference);
        }
      }
      await this.api('delivery', { reply_token: result.reply_token, chat_jid: event.chat_jid, message_id: messageId, status: 'sent', references });
    } catch {
      // No automatic retry: a network failure may occur after delivery and retrying could duplicate a reply.
      try { await this.api('delivery', { reply_token: result.reply_token, chat_jid: event.chat_jid, message_id: messageId, status: textSent ? 'sent' : 'failed', references }); } catch { /* Sanitized status only; never log customer content. */ }
    }
  }
  close() {
    this.closed = true; this.ready = false; this.allowedJids.clear();
    if (this.timer) this.cancel(this.timer);
    this.socket.ev.off('messages.upsert', this.upsert);
    this.socket.ev.off('messaging-history.set', this.history);
  }
}

export function internalApi({ baseUrl, secret, fetchImpl = fetch }) {
  const base = new URL(baseUrl);
  if (!['http:', 'https:'].includes(base.protocol) || base.username || base.password) throw new Error('Invalid Shop API URL');
  return async (route, data) => {
    if (!['config', 'event', 'permit', 'delivery'].includes(route)) throw new Error('Unsupported internal operation');
    const response = await fetchImpl(new URL('/whatsapp/internal/' + route, base), {
      method: data === undefined ? 'GET' : 'POST',
      headers: { Authorization: 'Bearer ' + secret, 'Content-Type': 'application/json' },
      ...(data === undefined ? {} : { body: JSON.stringify(data) }),
      signal: AbortSignal.timeout(route === 'event' ? 75_000 : 10_000),
    });
    if (!response.ok) throw new Error('Shop messaging API unavailable');
    return response.status === 204 ? {} : await response.json();
  };
}
