import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import makeWASocket, { useMultiFileAuthState, makeCacheableSignalKeyStore, fetchLatestBaileysVersion, generateMessageIDV2 } from 'baileys';
import pino from 'pino';
import QRCode from 'qrcode';
import { Pairing } from './pairing.js';
import { createServer } from './server.js';
import { Messaging, SentIds, internalApi } from './messaging.js';

const secret = process.env.BRIDGE_SECRET;
if (!secret) throw new Error('BRIDGE_SECRET is required; use npm run dev:whatsapp from the project root.');
const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const session = path.resolve(process.env.SESSION_PATH ?? path.join(root, '.runtime', 'session'));
const marker = '.shop-pairing-session';
// This component never logs QR strings, session credentials or received messages.
const logger = pino({ level: 'silent' });
async function ownedSession(reset) {
  await fs.mkdir(session, { recursive: true, mode: 0o700 });
  const entries = await fs.readdir(session);
  if (entries.length && !entries.includes(marker)) throw new Error('Session directory is not owned by Shop pairing.');
  if (reset && entries.includes(marker)) {
    // Preserve invalid credentials in the ignored runtime folder rather than deleting another session.
    await fs.rename(session, session + '.invalid-' + Date.now());
    await fs.mkdir(session, { recursive: true, mode: 0o700 });
  }
  await fs.writeFile(path.join(session, marker), 'shop-qr-pairing\n', { mode: 0o600 });
}
let activeMessaging;
const api = internalApi({ baseUrl: process.env.SHOP_API_URL ?? 'http://127.0.0.1:8000', secret });
const sentIds = new SentIds(path.join(root, '.runtime', 'sent-message-ids.json'));
const pairing = new Pairing({
  attachMessages: (socket) => {
    const messaging = new Messaging({ socket, api, sentIds, makeMessageId: generateMessageIDV2 });
    activeMessaging = messaging;
    void messaging.start().catch(() => messaging.close());
    return messaging;
  },
  encodeQR: (qr) => QRCode.toDataURL(qr, { width: 320, margin: 4, errorCorrectionLevel: 'M' }),
  createSocket: async ({ reset }) => {
    await ownedSession(reset);
    const { state, saveCreds } = await useMultiFileAuthState(session);
    let version;
    let timer;
    try {
      const latest = await Promise.race([
        fetchLatestBaileysVersion(),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('version timeout')), 8000); }),
      ]);
      version = latest.version;
    } catch { /* Use the pinned library's version when discovery is unavailable. */ }
    finally { clearTimeout(timer); }
    const socket = makeWASocket({
      ...(version ? { version } : {}),
      auth: { creds: state.creds, keys: makeCacheableSignalKeyStore(state.keys, logger) }, logger,
      printQRInTerminal: false, syncFullHistory: false, shouldSyncHistoryMessage: () => false,
      shouldIgnoreJid: (jid) => !activeMessaging?.acceptsJid(jid), markOnlineOnConnect: false,
      connectTimeoutMs: 20_000, qrTimeout: 45_000,
      browser: ['Shop Admin', 'Chrome', '1.0.0'],
    });
    return { socket, saveCreds };
  },
});
const server = createServer(pairing, secret);
server.listen(Number(process.env.BRIDGE_PORT ?? 3002), process.env.BIND_HOST ?? '127.0.0.1', () => {
  console.log('Shop WhatsApp bridge ready. Messaging requires approved contacts and explicit app controls.');
});
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => {
  pairing.close(); server.close(() => process.exit(0));
});
