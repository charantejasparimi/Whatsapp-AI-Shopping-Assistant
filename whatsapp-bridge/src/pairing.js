// Pairing lifecycle with an optional approved-contact messaging controller.
export class Pairing {
  constructor({ createSocket, encodeQR, attachMessages, now = Date.now, schedule = setTimeout, cancel = clearTimeout }) {
    Object.assign(this, { createSocket, encodeQR, attachMessages, now, schedule, cancel });
    this.status = 'disconnected'; this.qr = null; this.expires = null;
    this.phone = null; this.error = null; this.socket = null;
    this.qrRevision = 0; this.generation = 0; this.attempts = 0; this.timer = null; this.starting = null;
  }
  snapshot() {
    if (this.status === 'qr' && this.expires <= this.now()) {
      this.status = 'disconnected'; this.qr = null; this.expires = null; this.error = 'qr_expired';
    }
    return { status: this.status, qr_data_url: this.status === 'qr' ? this.qr : null,
      qr_expires_at: this.status === 'qr' ? new Date(this.expires).toISOString() : null,
      phone: this.status === 'connected' ? this.phone : null, last_error: this.error,
      auto_replies_enabled: this.messaging?.snapshot().auto_replies_enabled ?? false,
      messaging_ready: this.messaging?.snapshot().messaging_ready ?? false };
  }
  async connect() {
    const current = this.snapshot();
    if (['connected', 'connecting', 'reconnecting', 'qr'].includes(current.status)) return current;
    const reset = current.status === 'logged_out';
    this.stopSocket(); this.attempts = 0;
    this.status = 'connecting'; this.error = null; this.offeredQR = false;
    // Start asynchronously, so the HTTP request does not wait for the QR handshake.
    this.starting = this.open(reset);
    return this.snapshot();
  }
  stopSocket() {
    this.generation++; this.qrRevision++;
    this.messaging?.close(); this.messaging = null;
    if (this.timer) this.cancel(this.timer);
    this.timer = null;
    const socket = this.socket; this.socket = null;
    if (socket) {
      socket.ev.removeAllListeners('connection.update'); socket.ev.removeAllListeners('creds.update');
      try { socket.end(new Error('pairing socket replaced')); } catch { /* Already closed. */ }
    }
    this.qr = null; this.expires = null;
  }
  async open(reset = false) {
    const generation = this.generation;
    try {
      const { socket, saveCreds } = await this.createSocket({ reset });
      if (generation !== this.generation) { socket.end(new Error('superseded')); return; }
      this.socket = socket;
      socket.ev.on('creds.update', () => {
        if (generation !== this.generation) return;
        Promise.resolve().then(saveCreds).catch(() => {
          if (generation !== this.generation) return;
          this.stopSocket(); this.status = 'error'; this.error = 'connection_failed';
        });
      });
      socket.ev.on('connection.update', (event) => {
        void this.update(event, generation, socket).catch(() => {
          if (generation !== this.generation) return;
          this.stopSocket(); this.status = 'error'; this.error = 'connection_failed';
        });
      });
      if (this.attachMessages) {
        const messaging = await this.attachMessages(socket);
        if (generation !== this.generation) { messaging.close(); return; }
        this.messaging = messaging;
      }
    } catch {
      if (generation !== this.generation) return;
      this.stopSocket(); this.status = 'error'; this.error = 'connection_failed';
    }
  }
  async update(event, generation, socket) {
    if (generation !== this.generation) return;
    if (event.qr) {
      const revision = ++this.qrRevision;
      const qr = await this.encodeQR(event.qr);
      if (revision !== this.qrRevision || generation !== this.generation || this.status === 'connected') return;
      this.offeredQR = true; this.status = 'qr'; this.qr = qr; this.expires = this.now() + 45_000; this.error = null;
    }
    if (event.connection === 'open') {
      this.status = 'connected'; this.qr = null; this.expires = null; this.error = null; this.attempts = 0;
      const phone = (socket.user?.id ?? '').split(':')[0].split('@')[0];
      this.phone = /^\d{6,16}$/.test(phone) ? '+' + phone : null;
    }
    if (event.connection === 'close') {
      const code = event.lastDisconnect?.error?.output?.statusCode;
      const registered = socket.authState?.creds?.registered;
      this.stopSocket();
      if ([401, 500].includes(code)) {
        this.status = 'logged_out'; this.error = 'logged_out'; this.phone = null; return;
      }
      if ([403, 440, 411].includes(code)) {
        this.status = 'error'; this.error = 'connection_failed'; this.phone = null; return;
      }
      if (!registered && code !== 515 && this.offeredQR) {
        this.status = 'disconnected'; this.error = 'qr_expired'; this.phone = null; return;
      }
      if ((registered || code === 515) && this.attempts < 5) {
        this.status = 'reconnecting'; this.error = null;
        const delay = Math.min(2000 * 2 ** this.attempts++, 30_000);
        const nextGeneration = this.generation;
        this.timer = this.schedule(() => {
          this.timer = null;
          if (nextGeneration === this.generation) this.starting = this.open();
        }, delay);
        this.timer?.unref?.();
      } else {
        this.status = 'error'; this.error = 'connection_failed'; this.phone = null;
      }
    }
  }
  close() { this.stopSocket(); this.status = 'disconnected'; }
}
