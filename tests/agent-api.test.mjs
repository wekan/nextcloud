import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { Readable } from 'node:stream';
import { callWeKanApi, handleAgentApi, validateAgentRequest } from '../ex_app/agent-api.mjs';

const config = {
  publicUrl: new URL('https://cloud.example/exapps/wekan/'),
  nextcloudUrl: 'https://cloud.example',
};
const context = { config, key: 'test-key', backendPort: 1234, userId: 'alice' };

test('API paths, methods, and bodies reject traversal and malformed requests', () => {
  assert.equal(validateAgentRequest({ method: 'GET', path: '/api/boards?archived=true' }).method, 'GET');
  for (const request of [
    { method: 'GET', path: '/api/../admin' },
    { method: 'GET', path: '/api/%2e%2e/admin' },
    { method: 'GET', path: '//evil.example/api/boards' },
    { method: 'GET', path: '/api/boards', body: {} },
    { method: 'POST', path: '/api/boards', body: [] },
    { method: 'TRACE', path: '/api/boards' },
  ]) assert.throws(() => validateAgentRequest(request), /Invalid/);
});

test('oversized Assistant requests are rejected before invoking WeKan', async () => {
  const request = Readable.from([Buffer.alloc(1024 * 1024 + 1)]);
  request.method = 'POST';
  request.headers = { 'content-type': 'application/json' };
  let status;
  const response = { writeHead(code) { status = code; }, end() {} };
  await handleAgentApi(request, response, context);
  assert.equal(status, 413);
});

test('API calls use the signed user, temporary token, and logout', async () => {
  const originalSocket = globalThis.WebSocket;
  const originalFetch = globalThis.fetch;
  const messages = [];
  let headers;
  class Socket extends EventTarget {
    constructor(url, options) {
      super();
      assert.match(url, /^ws:\/\/127\.0\.0\.1:1234\/exapps\/wekan\/sockjs\/000\//);
      headers = options.headers;
      queueMicrotask(() => this.message('o'));
    }
    message(data) { this.dispatchEvent(new MessageEvent('message', { data })); }
    send(data) {
      const request = JSON.parse(JSON.parse(data)[0]);
      messages.push(request);
      const response = request.msg === 'connect' ? { msg: 'connected' } :
        { msg: 'result', id: request.id, result: request.method === 'login' ? { token: 'temporary-token' } : {} };
      queueMicrotask(() => this.message('a' + JSON.stringify([JSON.stringify(response)])));
    }
    close() {}
  }
  globalThis.WebSocket = Socket;
  globalThis.fetch = async (url, options) => {
    assert.equal(url, 'http://127.0.0.1:1234/exapps/wekan/api/boards');
    assert.equal(options.headers.Authorization, 'Bearer temporary-token');
    assert.deepEqual(JSON.parse(options.body), { title: 'Test' });
    return new Response(JSON.stringify({ _id: 'board-id' }), { status: 200 });
  };
  try {
    const result = await callWeKanApi({ method: 'POST', path: '/api/boards', body: { title: 'Test' }, userId: 'mallory' }, context);
    assert.deepEqual(result, { status: 200, body: { _id: 'board-id' } });
    assert.equal(JSON.parse(Buffer.from(headers['x-wekan-nextcloud-user'], 'base64url')).userId, 'alice');
    assert.equal(headers['x-wekan-nextcloud-signature'], createHmac('sha256', context.key).update(headers['x-wekan-nextcloud-user']).digest('hex'));
    assert.deepEqual(messages.map(message => message.method || message.msg), ['connect', 'login', 'logout']);
  } finally {
    globalThis.WebSocket = originalSocket;
    globalThis.fetch = originalFetch;
  }
});

test('failed logout after a mutation is reported as an uncertain action', async () => {
  const originalSocket = globalThis.WebSocket;
  const originalFetch = globalThis.fetch;
  class Socket extends EventTarget {
    constructor() { super(); queueMicrotask(() => this.message('o')); }
    message(data) { this.dispatchEvent(new MessageEvent('message', { data })); }
    send(data) {
      const request = JSON.parse(JSON.parse(data)[0]);
      const response = request.msg === 'connect' ? { msg: 'connected' } : request.method === 'logout'
        ? { msg: 'result', id: request.id, error: { error: 500 } }
        : { msg: 'result', id: request.id, result: { token: 'temporary-token' } };
      queueMicrotask(() => this.message('a' + JSON.stringify([JSON.stringify(response)])));
    }
    close() {}
  }
  globalThis.WebSocket = Socket;
  globalThis.fetch = async () => new Response('{}', { status: 200 });
  try {
    await assert.rejects(callWeKanApi({ method: 'POST', path: '/api/boards', body: {} }, context),
      /cleanup failed.*may have completed/);
  } finally {
    globalThis.WebSocket = originalSocket;
    globalThis.fetch = originalFetch;
  }
});
