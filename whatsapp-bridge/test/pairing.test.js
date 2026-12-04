import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { Pairing } from '../src/pairing.js';
import { createServer } from '../src/server.js';

function fixture(extra = {}) {
  let now = 100_000;
  const sockets = []; const calls = []; const timers = [];
  const pairing = new Pairing({
    now: () => now,
    encodeQR: async (raw) => 'data:image/png;base64,' + Buffer.from(raw).toString('base64'),
    schedule: (fn) => { const timer = { fn }; timers.push(timer); return timer; },
    cancel: (timer) => { timer.cancelled = true; },
    createSocket: async (options) => {
      calls.push(options);
      const socket = { ev: new EventEmitter(), user: { id: '919000000000:1@s.whatsapp.net' },
        authState: { creds: { registered: false } }, end() { this.ended = true; } };
      sockets.push(socket);
      return { socket, saveCreds: async () => {} };
    }, ...extra,
  });
  return { pairing, sockets, calls, timers, advance: (ms) => { now += ms; } };
}
const tick = () => new Promise((resolve) => setImmediate(resolve));

test('status never starts a connection or messaging handler', () => {
  const f = fixture(); assert.equal(f.pairing.snapshot().status, 'disconnected');
  assert.equal(f.calls.length, 0); assert.equal(f.pairing.snapshot().auto_replies_enabled, false);
});
test('double connect creates one socket; only pairing events are registered', async () => {
  const f = fixture(); await Promise.all([f.pairing.connect(), f.pairing.connect()]); await f.pairing.starting;
  assert.equal(f.calls.length, 1);
  assert.deepEqual(f.sockets[0].ev.eventNames().sort(), ['connection.update','creds.update']);
});
test('QR expiry hides the previous image; manual refresh replaces the socket', async () => {
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].ev.emit('connection.update', { qr: 'test-pairing' }); await tick();
  assert.equal(f.pairing.snapshot().status, 'qr');
  assert.ok(f.pairing.snapshot().qr_data_url);
  f.advance(45_001);
  assert.equal(f.pairing.snapshot().qr_data_url, null);
  assert.equal(f.pairing.snapshot().last_error, 'qr_expired');
  await f.pairing.connect(); await f.pairing.starting;
  assert.equal(f.sockets[0].ended, true); assert.equal(f.calls.length, 2);
});
test('connected state hides QR and reports only the phone number', async () => {
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].ev.emit('connection.update', { qr: 'temporary' }); await tick();
  f.sockets[0].ev.emit('connection.update', { connection: 'open' }); await tick();
  assert.equal(f.pairing.snapshot().status, 'connected');
  assert.equal(f.pairing.snapshot().phone, '+919000000000');
  assert.equal(f.pairing.snapshot().qr_data_url, null);
});
test('temporary disconnect uses saved-session reconnect without requesting a QR', async () => {
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].authState.creds.registered = true;
  f.sockets[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 408 } } } });
  await tick(); assert.equal(f.pairing.snapshot().status, 'reconnecting');
  assert.equal(f.pairing.snapshot().qr_data_url, null);
  f.timers[0].fn(); await f.pairing.starting;
  assert.equal(f.calls.length, 2); assert.equal(f.calls[1].reset, false);
});
test('logged-out state waits for explicit connect before replacing invalid credentials', async () => {
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 401 } } } });
  await tick(); assert.equal(f.pairing.snapshot().status, 'logged_out'); assert.equal(f.timers.length, 0);
  await f.pairing.connect(); await f.pairing.starting;
  assert.equal(f.calls[1].reset, true);
});
test('late QR encoding cannot overwrite a replacement socket or newer QR', async () => {
  const resolve = [];
  const f = fixture({ encodeQR: () => new Promise((done) => resolve.push(done)) });
  await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].ev.emit('connection.update', { qr: 'old' });
  f.sockets[0].ev.emit('connection.update', { qr: 'new' });
  resolve[1]('new-image'); await tick(); resolve[0]('old-image'); await tick();
  assert.equal(f.pairing.snapshot().qr_data_url, 'new-image');
  f.pairing.close(); assert.equal(f.pairing.snapshot().qr_data_url, null);
});
test('factory failures return only a sanitized error', async () => {
  const f = fixture({ createSocket: async () => { throw new Error('sensitive secret'); } });
  await f.pairing.connect(); await f.pairing.starting;
  assert.equal(f.pairing.snapshot().status, 'error');
  assert.equal(f.pairing.snapshot().last_error, 'connection_failed');
  assert.ok(!JSON.stringify(f.pairing.snapshot()).includes('sensitive'));
});
test('HTTP API requires secret and has no message-send endpoint', async () => {
  const f = fixture(); const server = createServer(f.pairing, 'test-secret');
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const url = 'http://127.0.0.1:' + server.address().port;
  const headers = { Authorization: 'Bearer test-secret' };
  try {
    assert.equal((await fetch(url+'/status')).status, 401);
    const response = await fetch(url+'/status', { headers });
    assert.equal(response.headers.get('cache-control'), 'no-store, private');
    assert.equal((await response.json()).status, 'disconnected');
    assert.equal(f.calls.length, 0);
    assert.equal((await fetch(url+'/send-message', { method: 'POST', headers })).status, 404);
    await fetch(url+'/connect', { method: 'POST', headers });
    assert.equal(f.calls.length, 1);
  } finally { f.pairing.close(); await new Promise((resolve) => server.close(resolve)); }
});

test('an unpaired QR timeout becomes refreshable, without reconnect looping', async () => {
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].ev.emit('connection.update', { qr: 'test-qr' }); await tick();
  f.sockets[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 408 } } } });
  await tick();
  assert.equal(f.pairing.snapshot().status, 'disconnected');
  assert.equal(f.pairing.snapshot().last_error, 'qr_expired');
  assert.equal(f.timers.length, 0);
});

test('optional messaging hook reports ready state and is cleaned up on socket replacement', async () => {
  let closed = 0;
  const f = fixture({ attachMessages: () => ({ snapshot: () => ({ messaging_ready: true, auto_replies_enabled: true }), close: () => { closed++; } }) });
  await f.pairing.connect(); await f.pairing.starting;
  assert.equal(f.pairing.snapshot().messaging_ready, true);
  assert.equal(f.pairing.snapshot().auto_replies_enabled, true);
  f.pairing.close();
  assert.equal(closed, 1); assert.equal(f.pairing.snapshot().messaging_ready, false);
  assert.equal(f.pairing.snapshot().auto_replies_enabled, false);
});

const close = (socket, statusCode) => socket.ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode } } } });
test('QR-paired session (registered=false, me.id set) reconnects after 428 without showing a QR', async () => {
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].authState.creds.me = { id: '919000000000:1@s.whatsapp.net' };
  close(f.sockets[0], 428); await tick();
  assert.equal(f.pairing.snapshot().status, 'reconnecting');
  assert.equal(f.pairing.snapshot().qr_data_url, null);
  f.timers.at(-1).fn(); await f.pairing.starting;
  assert.equal(f.calls.length, 2); assert.equal(f.calls[1].reset, false);
});
test('a paired session keeps reconnecting past five failures with backoff capped at 60 s', async () => {
  const delays = [];
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.pairing.schedule = (fn, ms) => { delays.push(ms); const timer = { fn }; f.timers.push(timer); return timer; };
  for (let n = 0; n < 8; n++) {
    const socket = f.sockets.at(-1); socket.authState.creds.me = { id: '919000000000:1@s.whatsapp.net' };
    close(socket, n % 2 ? 503 : undefined); await tick();
    assert.equal(f.pairing.snapshot().status, 'reconnecting');
    f.timers.at(-1).fn(); await f.pairing.starting;
  }
  assert.equal(f.pairing.snapshot().status, 'reconnecting');
  assert.deepEqual(delays, [2000, 4000, 8000, 16000, 32000, 60000, 60000, 60000]);
  assert.equal(f.calls.length, 9);
});
test('reconnect open() failures retry with backoff instead of ending in error', async () => {
  let fail = false;
  const f = fixture(); const create = f.pairing.createSocket;
  f.pairing.createSocket = async (options) => { if (fail) throw new Error('offline'); return create(options); };
  await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].authState.creds.me = { id: '919000000000:1@s.whatsapp.net' };
  close(f.sockets[0], 408); await tick();
  fail = true; f.timers.at(-1).fn(); await f.pairing.starting;
  assert.equal(f.pairing.snapshot().status, 'reconnecting');
  fail = false; f.timers.at(-1).fn(); await f.pairing.starting;
  assert.equal(f.sockets.length, 2);
  f.sockets[1].ev.emit('connection.update', { connection: 'open' }); await tick();
  assert.equal(f.pairing.snapshot().status, 'connected');
});
test('logout (401) of a paired session is terminal; replaced (440) is not retried', async () => {
  const f = fixture(); await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].authState.creds.me = { id: '919000000000:1@s.whatsapp.net' };
  close(f.sockets[0], 401); await tick();
  assert.equal(f.pairing.snapshot().status, 'logged_out'); assert.equal(f.timers.length, 0);
  const g = fixture(); await g.pairing.connect(); await g.pairing.starting;
  g.sockets[0].authState.creds.me = { id: '919000000000:1@s.whatsapp.net' };
  close(g.sockets[0], 440); await tick();
  assert.equal(g.pairing.snapshot().status, 'error'); assert.equal(g.timers.length, 0);
});
test('a failed credential save is retried without dropping the connected socket', async () => {
  let saves = 0;
  const f = fixture(); const create = f.pairing.createSocket;
  f.pairing.createSocket = async (options) => { const r = await create(options); return { ...r, saveCreds: async () => { if (++saves === 1) throw new Error('disk'); } }; };
  await f.pairing.connect(); await f.pairing.starting;
  f.sockets[0].ev.emit('connection.update', { connection: 'open' }); await tick();
  f.sockets[0].ev.emit('creds.update', {}); await tick();
  assert.equal(f.pairing.snapshot().status, 'connected');
  f.timers.at(-1).fn(); await tick();
  assert.equal(saves, 2); assert.equal(f.pairing.snapshot().status, 'connected');
});
