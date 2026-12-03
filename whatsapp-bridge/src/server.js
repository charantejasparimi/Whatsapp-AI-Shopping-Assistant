import http from 'node:http';
import { timingSafeEqual } from 'node:crypto';

export function createServer(pairing, secret) {
  if (!secret) throw new Error('BRIDGE_SECRET is required');
  const expected = Buffer.from('Bearer ' + secret);
  return http.createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store, private');
    res.setHeader('Content-Type', 'application/json');
    const supplied = Buffer.from(req.headers.authorization ?? '');
    if (supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) {
      res.writeHead(401); res.end(JSON.stringify({ error: 'unauthorized' })); return;
    }
    try {
      const url = new URL(req.url, 'http://localhost');
      if (req.method === 'GET' && url.pathname === '/status') {
        res.end(JSON.stringify(pairing.snapshot()));
      } else if (req.method === 'POST' && url.pathname === '/connect') {
        res.end(JSON.stringify(await pairing.connect()));
      } else {
        res.writeHead(404); res.end(JSON.stringify({ error: 'not_found' }));
      }
    } catch {
      res.writeHead(503); res.end(JSON.stringify({ error: 'connection_failed' }));
    }
  });
}
