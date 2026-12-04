import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { Messaging, SentIds, messageText, messageContext, internalApi } from '../src/messaging.js';
const own = '+919000000000', other = '+12025550101';
const jid = (phone) => phone.slice(1) + '@s.whatsapp.net';
const message = (phone = own, id = 'input1', text = 'Hi', extra = {}) => ({ key: { remoteJid: jid(phone), id, fromMe: phone === own }, message: { conversation: text }, messageTimestamp: 1000, ...extra });
async function fixture(extra = {}) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'shop-message-test-'));
  const calls = [], sent = []; let next = 0;
  const f = { config: { enabled: true, self_chat: true, contacts: [own, other] }, reply: { reply: 'Welcome', reply_token: 'token' }, allowed: true, dir, calls, sent };
  const socket = { ev: new EventEmitter(), user: { id: jid(own) }, sendMessage: async (chat, body, options) => {
    sent.push({ chat, body, options });
    // Socket echo can arrive before sendMessage resolves: IDs must already be known.
    socket.ev.emit('messages.upsert', { type: 'notify', messages: [message(own, options.messageId, body.text, { key: { remoteJid: chat, id: options.messageId, fromMe: true } })] });
    return { key: { id: options.messageId } };
  } };
  const api = async (route, data) => {
    calls.push({ route, data });
    if (route === 'config') return { ...f.config, contacts: [...f.config.contacts] };
    if (route === 'event') return f.reply;
    if (route === 'permit') return { allowed: f.allowed };
    return {};
  };
  f.controller = new Messaging({ socket, api, sentIds: new SentIds(path.join(dir, 'ids.json')), makeMessageId: () => 'bot' + (++next), now: () => 1_000_000, schedule: () => ({ unref() {} }), cancel() {}, ...extra });
  f.socket = socket;
  await f.controller.start();
  f.close = async () => { f.controller.close(); await fs.rm(dir, { recursive: true, force: true }); };
  return f;
}
const events = (f) => f.calls.filter((x) => x.route === 'event').map((x) => x.data);

test('self-chat sends only after explicit self-test and global enable; synchronous bot echo is ignored', async () => {
  const f = await fixture();
  try {
    await f.controller.ingest({ type: 'notify', messages: [message()] });
    await new Promise((r) => setImmediate(r));
    assert.equal(f.sent.length, 1); assert.equal(events(f).length, 1);
    assert.equal(events(f)[0].self_chat, true); assert.equal(events(f)[0].from_me, true);
    assert.equal(f.sent[0].chat, jid(own));
    const disk = JSON.parse(await fs.readFile(path.join(f.dir, 'ids.json'), 'utf8'));
    assert.ok(disk.includes(jid(own) + '|bot1'));
    assert.deepEqual(f.calls.filter((x) => x.route === 'delivery')[0].data.status, 'sent');
  } finally { await f.close(); }
});
test('unknown direct chats, groups, status and unresolved LIDs never reach the API', async () => {
  const f = await fixture();
  try {
    await f.controller.ingest({ type: 'notify', messages: [message('+12025550102'), ...['12025550101@g.us','status@broadcast','999@lid'].map((remoteJid) => message(own, remoteJid, 'Hi', { key: { id: remoteJid, remoteJid, fromMe: false } }))] });
    assert.equal(events(f).length, 0); assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});
test('self-chat disabled ignores own messages; disabled assistant collects eligible history without sends', async () => {
  const f = await fixture();
  try {
    f.config.self_chat = false; await f.controller.ingest({ type: 'notify', messages: [message()] });
    assert.equal(events(f).length, 0);
    f.config.enabled = false; await f.controller.ingest({ type: 'notify', messages: [message(other)] });
    assert.equal(events(f).length, 1); assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});
test('history forwards only latest ten in order and cannot reply even if API accidentally returns text', async () => {
  const f = await fixture();
  try {
    await f.controller.ingest({ type: 'append', messages: Array.from({ length: 30 }, (_, n) => message(own, 'history' + n, 'Hi', { messageTimestamp: 900 + n })) });
    assert.equal(events(f).length, 10); assert.equal(events(f)[0].timestamp, 920); assert.equal(events(f).at(-1).timestamp, 929);
    assert.ok(events(f).every((x) => x.source === 'history')); assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});
test('duplicate and old replayed notify messages cannot produce a reply', async () => {
  const f = await fixture();
  try {
    const old = message(own, 'old', 'Hi', { messageTimestamp: 1 });
    await f.controller.ingest({ type: 'notify', messages: [old] });
    await f.controller.ingest({ type: 'notify', messages: [old] });
    assert.equal(events(f).length, 1); assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});
test('a denied send permit or removed contact suppresses pending reply', async () => {
  const f = await fixture();
  try {
    f.allowed = false; await f.controller.ingest({ type: 'notify', messages: [message()] });
    assert.equal(f.sent.length, 0);
    f.config.contacts = []; await f.controller.refresh(); assert.equal(f.controller.acceptsJid(jid(own)), false);
  } finally { await f.close(); }
});
test('owner outgoing message bypasses pending customer job and never gets an automatic reply', async () => {
  let finish, started; const pending = new Promise((r) => { started = r; });
  const f = await fixture();
  const originalApi = f.controller.api;
  f.controller.api = async (route, data) => {
    if (route === 'event' && !data.from_me) { started(); return new Promise((r) => { finish = r; }); }
    return originalApi(route, data);
  };
  try {
    const incoming = f.controller.ingest({ type: 'notify', messages: [message(other)] }); await pending;
    await f.controller.ingest({ type: 'notify', messages: [message(other, 'owner', 'I will help', { key: { remoteJid: jid(other), id: 'owner', fromMe: true } })] });
    assert.equal(events(f)[0].message_id, 'owner'); assert.equal(f.sent.length, 0);
    f.allowed = false; finish(f.reply); await incoming; assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});
test('verified LID mappings resolve to approved numbers and are accepted by the socket filter', async () => {
  const f = await fixture();
  f.socket.signalRepository = { lidMapping: { getLIDForPN: async (pn) => pn === jid(other) ? '123@lid' : undefined, getPNForLID: async (lid) => lid === '123@lid' ? jid(other) : undefined } };
  try {
    await f.controller.refresh(); assert.equal(f.controller.acceptsJid('123:2@lid'), true);
    await f.controller.ingest({ type: 'append', messages: [message(other, 'lid1', 'Hi', { key: { remoteJid: '123@lid', id: 'lid1', fromMe: false } })] });
    assert.equal(events(f)[0].sender_phone, other); assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});
test('API failure closes the eligibility filter and stopping removes handlers', async () => {
  const f = await fixture();
  try {
    f.controller.api = async () => { throw new Error('offline'); }; await f.controller.refresh();
    assert.equal(f.controller.snapshot().messaging_ready, false); assert.equal(f.controller.acceptsJid(jid(own)), false);
    f.controller.close(); assert.equal(f.socket.ev.listenerCount('messages.upsert'), 0); assert.equal(f.socket.ev.listenerCount('messaging-history.set'), 0);
  } finally { await f.close(); }
});
test('message content handles text wrappers and truthful media placeholders, not reactions or protocol events', () => {
  assert.equal(messageText({ message: { ephemeralMessage: { message: { extendedTextMessage: { text: 'Hello' } } } } }), 'Hello');
  assert.equal(messageText({ message: { imageMessage: { caption: 'green dress' } } }), '[Photo] green dress');
  assert.equal(messageText({ message: { audioMessage: {} } }), '[Voice note]');
  assert.equal(messageText({ message: { reactionMessage: { text: '👍' } } }), null);
});
test('private API calls authenticate, use bounded deadlines and reject arbitrary operations', async () => {
  const calls = [];
  const api = internalApi({ baseUrl: 'http://127.0.0.1:8000', secret: 'unit-secret', fetchImpl: async (url, options) => { calls.push({ url: String(url), options }); return { ok: true, status: 200, json: async () => ({}) }; } });
  await api('event', { text: 'test' });
  assert.equal(calls[0].options.headers.Authorization, 'Bearer unit-secret');
  assert.equal(calls[0].url, 'http://127.0.0.1:8000/whatsapp/internal/event');
  assert.ok(calls[0].options.signal); await assert.rejects(api('send', {}));
});
test('bot send IDs survive a controller restart and suppress history echoes', async () => {
  const f = await fixture();
  try {
    await f.controller.sentIds.add(jid(own), 'earlier-bot');
    const reloaded = new SentIds(path.join(f.dir, 'ids.json')); await reloaded.load(); f.controller.sentIds = reloaded;
    await f.controller.ingest({ type: 'notify', messages: [message(own, 'earlier-bot')] });
    assert.equal(events(f).length, 0); assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});


test('quoted and forwarded metadata survives nested text and photo wrappers without downloading media', async () => {
  const f = await fixture();
  try {
    const input = message(own, 'quote1', 'Tell me more', { message: { ephemeralMessage: { message: { extendedTextMessage: {
      text: 'Tell me more', contextInfo: { stanzaId: 'product-photo', isForwarded: true, quotedMessage: { imageMessage: { caption: 'Green hoodie', url: 'https://not-fetched.invalid/private' } } },
    } } } } });
    await f.controller.ingest({ type: 'append', messages: [input] });
    const event = events(f)[0];
    assert.equal(event.reply_to_id, 'product-photo');
    assert.equal(event.quoted_text, '[Photo] Green hoodie');
    assert.equal(event.is_forwarded, true);
    assert.equal(event.text, 'Tell me more');
    assert.ok(!JSON.stringify(event).includes('not-fetched'));
    assert.equal(f.sent.length, 0);
  } finally { await f.close(); }
});
test('context fields are bounded, optional and do not turn protocol metadata into chat text', () => {
  assert.deepEqual(messageContext(message()), {});
  const wrapped = { message: { viewOnceMessageV2: { message: { imageMessage: { caption: 'Hello', contextInfo: {
    stanzaId: 'x'.repeat(151), forwardingScore: 2, quotedMessage: { conversation: 'q'.repeat(4000) },
  } } } } } };
  const result = messageContext(wrapped);
  assert.equal(result.reply_to_id, undefined);
  assert.equal(result.quoted_text.length, 1000);
  assert.equal(result.is_forwarded, true);
  assert.equal(messageText({ message: { protocolMessage: { contextInfo: { quotedMessage: { conversation: 'hidden' } } } } }), null);
});
test('delivery maps actual text/image IDs to validated server product references only', async () => {
  const f = await fixture();
  try {
    f.reply = { reply: 'One matching hoodie', reply_token: 'product-token', product_id: 7, colour_key: 'green', images: [
      { url: 'https://example.invalid/one.jpg', caption: 'Green hoodie', product_id: 7, colour_key: 'green' },
      { url: 'https://example.invalid/two.jpg', caption: 'Another angle', product_id: '7', colour_key: 'wrong' },
      { url: 'http://example.invalid/blocked.jpg', product_id: 9 },
    ] };
    await f.controller.ingest({ type: 'notify', messages: [message()] });
    const delivered = f.calls.find((x) => x.route === 'delivery').data;
    assert.equal(f.sent.length, 3);
    assert.deepEqual(delivered.references, [
      { message_id: 'bot1', product_id: 7, colour_key: 'green' },
      { message_id: 'bot2', product_id: 7, colour_key: 'green' },
    ]);
  } finally { await f.close(); }
});
test('failed image transmission retains only successfully sent product references', async () => {
  const f = await fixture();
  try {
    f.reply = { reply: 'Here are photos', reply_token: 'photos', images: [
      { url: 'https://example.invalid/one.jpg', product_id: 7 },
      { url: 'https://example.invalid/two.jpg', product_id: 8 },
    ] };
    const send = f.socket.sendMessage;
    f.socket.sendMessage = async (chat, body, options) => { if (options.messageId === 'bot3') throw new Error('offline'); return send(chat, body, options); };
    await f.controller.ingest({ type: 'notify', messages: [message()] });
    const delivered = f.calls.find((x) => x.route === 'delivery').data;
    assert.equal(delivered.status, 'sent');
    assert.deepEqual(delivered.references, [{ message_id: 'bot2', product_id: 7 }]);
  } finally { await f.close(); }
});
test('a stale reply is skipped when a newer customer message is already waiting in the same chat', async () => {
  const f = await fixture();
  const gates = [];
  const originalApi = f.controller.api;
  f.controller.api = async (route, data) => {
    if (route === 'event') { await new Promise((r) => gates.push(r)); return { reply: 'Reply to ' + data.message_id, reply_token: 'token-' + data.message_id }; }
    return originalApi(route, data);
  };
  try {
    const first = f.controller.ingest({ type: 'notify', messages: [message(other, 'm1', 'Hi', { key: { remoteJid: jid(other), id: 'm1', fromMe: false } })] });
    while (!gates.length) await new Promise((r) => setImmediate(r));
    const second = f.controller.ingest({ type: 'notify', messages: [message(other, 'm2', 'Any red?', { key: { remoteJid: jid(other), id: 'm2', fromMe: false } })] });
    await new Promise((r) => setImmediate(r));
    gates.shift()(); await first;
    while (!gates.length) await new Promise((r) => setImmediate(r));
    gates.shift()(); await second;
    assert.equal(f.sent.length, 1);
    assert.equal(f.sent[0].body.text, 'Reply to m2');
    const deliveries = f.calls.filter((x) => x.route === 'delivery').map((x) => x.data);
    assert.deepEqual(deliveries.map((d) => [d.reply_token, d.status]), [['token-m1', 'failed'], ['token-m2', 'sent']]);
    assert.equal(f.calls.filter((x) => x.route === 'permit').length, 1);
    assert.equal(f.controller.waiting.size, 0);
  } finally { await f.close(); }
});
test('text replies quote the customer message; photos are plain sends; one permit per reply', async () => {
  const f = await fixture();
  try {
    f.reply = { reply: 'Here you go', reply_token: 'quoted', images: [{ url: 'https://example.invalid/a.jpg' }, { url: 'https://example.invalid/b.jpg' }] };
    const input = message(other, 'cust1', 'Show me', { key: { remoteJid: jid(other), id: 'cust1', fromMe: false } });
    await f.controller.ingest({ type: 'notify', messages: [input] });
    assert.equal(f.sent.length, 3);
    const quoted = f.sent[0].options.quoted;
    assert.deepEqual(quoted.key, { remoteJid: jid(other), id: 'cust1', fromMe: false });
    assert.deepEqual(quoted.message, { conversation: 'Show me' });
    assert.ok(f.sent.slice(1).every((x) => x.options.quoted === undefined));
    assert.equal(f.calls.filter((x) => x.route === 'permit').length, 1);
  } finally { await f.close(); }
});
