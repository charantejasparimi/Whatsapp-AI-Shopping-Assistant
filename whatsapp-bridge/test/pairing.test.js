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
