import assert from 'node:assert/strict';
import type { AddressInfo } from 'node:net';
import { test } from 'node:test';

test('requests that cannot be read are the sender\'s mistake, not a server error', async () => {
  process.env.DATABASE_URL ??= 'postgresql://nobody@localhost:1/unused';   // these requests never reach the database
  const { createApp } = await import('../src/app');
  const server = createApp().listen(0);
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/api/waitlist`;
  const post = (body: string) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body });
  try {
    assert.equal((await post('{"email": ')).status, 400);
    assert.equal((await post(JSON.stringify({ email: 'a'.repeat(9000) }))).status, 413);
    const wrong = await post('{"email": "not-an-email"}');
    assert.deepEqual([wrong.status, (await wrong.json()).error.code], [400, 'invalid_email']);
  } finally {
    server.close();
  }
});
