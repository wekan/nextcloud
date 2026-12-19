import { createHmac, randomBytes } from 'node:crypto';

const METHODS = new Set(['GET', 'POST', 'PUT', 'PATCH', 'DELETE']);
const MAX_BODY = 1024 * 1024;

export function validateAgentRequest(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input) ||
      !METHODS.has(input.method) || typeof input.path !== 'string' ||
      input.path.length > 2048 || !/^\/api\/[A-Za-z0-9_/:.~-]+(?:\?[A-Za-z0-9_=&.%+~-]*)?$/.test(input.path) ||
      input.path.split('?')[0].split('/').some(part => part === '.' || part === '..') ||
      (input.body !== undefined && (!input.body || typeof input.body !== 'object' || Array.isArray(input.body))) ||
      (input.method === 'GET' && input.body !== undefined)) {
    throw new Error('Invalid WeKan API request');
  }
  return input;
}

function ddpConnection({ backendPort, prefix, userId, issuer, key }) {
  const payload = Buffer.from(JSON.stringify({ issuer, userId })).toString('base64url');
  const headers = {
    'x-wekan-nextcloud-user': payload,
    'x-wekan-nextcloud-signature': createHmac('sha256', key).update(payload).digest('hex'),
  };
  const session = randomBytes(12).toString('hex');
  const socket = new WebSocket(`ws://127.0.0.1:${backendPort}${prefix}/sockjs/000/${session}/websocket`, { headers });
  let nextId = 0;
  const pending = new Map();
  let connectResolve;
  let connectReject;
  const connected = new Promise((resolve, reject) => { connectResolve = resolve; connectReject = reject; });
  let failure;
  const connectTimeout = setTimeout(() => {
    fail(new Error('WeKan authentication timed out'));
    socket.close();
  }, 20000);
  const fail = error => {
    failure = error;
    clearTimeout(connectTimeout);
    connectReject(error);
    for (const { reject, timer } of pending.values()) {
      clearTimeout(timer);
      reject(error);
    }
    pending.clear();
  };
  socket.addEventListener('message', event => {
    try {
      if (event.data === 'o') {
        socket.send(JSON.stringify([JSON.stringify({ msg: 'connect', version: '1', support: ['1'] })]));
        return;
      }
      if (typeof event.data !== 'string' || !event.data.startsWith('a')) return;
      for (const raw of JSON.parse(event.data.slice(1))) {
        const message = JSON.parse(raw);
        if (message.msg === 'connected') {
          clearTimeout(connectTimeout);
          connectResolve();
        }
        if (message.msg === 'ping') socket.send(JSON.stringify([JSON.stringify({ msg: 'pong', id: message.id })]));
        if (message.msg !== 'result' || !pending.has(message.id)) continue;
        const { resolve, reject, timer } = pending.get(message.id);
        pending.delete(message.id);
        clearTimeout(timer);
        if (message.error) reject(new Error('WeKan authentication or logout was refused'));
        else resolve(message.result);
      }
    } catch (error) {
      fail(error);
      socket.close();
    }
  });
  socket.addEventListener('error', () => fail(new Error('WeKan authentication connection failed')));
  socket.addEventListener('close', () => fail(new Error('WeKan authentication connection closed')));
  const call = (method, params = []) => new Promise((resolve, reject) => {
    if (failure) return reject(failure);
    const id = String(++nextId);
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error('WeKan authentication or logout timed out'));
      socket.close();
    }, 20000);
    pending.set(id, { resolve, reject, timer });
    try {
      socket.send(JSON.stringify([JSON.stringify({ msg: 'method', method, params, id })]));
    } catch (error) {
      pending.delete(id);
      clearTimeout(timer);
      reject(error);
    }
  });
  return { connected, call, close() { clearTimeout(connectTimeout); socket.close(); } };
}

export async function callWeKanApi(input, context) {
  validateAgentRequest(input);
  const prefix = context.config.publicUrl.pathname.replace(/\/$/, '');
  const connection = ddpConnection({ backendPort: context.backendPort, prefix, userId: context.userId,
    issuer: context.config.nextcloudUrl, key: context.key });
  let loggedIn = false;
  let requestStarted = false;
  try {
    await connection.connected;
    const login = await connection.call('login', [{ nextcloud: true }]);
    if (!login || typeof login.token !== 'string') throw new Error('WeKan did not provide an authenticated session');
    loggedIn = true;
    const headers = { Authorization: `Bearer ${login.token}`, Accept: 'application/json' };
    if (input.body !== undefined) headers['Content-Type'] = 'application/json';
    requestStarted = true;
    const response = await fetch(`http://127.0.0.1:${context.backendPort}${prefix}${input.path}`, {
      method: input.method, headers, redirect: 'manual', signal: AbortSignal.timeout(20000),
      ...(input.body !== undefined ? { body: JSON.stringify(input.body) } : {}),
    });
    const chunks = [];
    let size = 0;
    for await (const chunk of response.body) {
      size += chunk.length;
      if (size > MAX_BODY) throw new Error('WeKan API response exceeds the 1 MiB limit');
      chunks.push(chunk);
    }
    const text = Buffer.concat(chunks).toString('utf8');
    let body;
    try { body = JSON.parse(text); } catch { body = text; }
    return { status: response.status, body };
  } catch (error) {
    if (requestStarted && input.method !== 'GET') {
      throw new Error('The WeKan action may have completed; verify it before retrying', { cause: error });
    }
    throw error;
  } finally {
    try {
      if (loggedIn) {
        try {
          await connection.call('logout');
        } catch (error) {
          throw new Error('WeKan session cleanup failed; the action may have completed, verify before retrying', { cause: error });
        }
      }
    } finally {
      connection.close();
    }
  }
}

export async function handleAgentApi(req, res, context) {
  const send = (status, data) => {
    res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
    res.end(JSON.stringify(data));
  };
  if (req.method !== 'POST') return send(405, { error: 'Method not allowed' });
  if (!/^application\/json(?:\s*;|$)/i.test(req.headers['content-type'] || '')) {
    return send(415, { error: 'JSON is required' });
  }
  try {
    const chunks = [];
    let size = 0;
    for await (const chunk of req) {
      size += chunk.length;
      if (size > MAX_BODY) return send(413, { error: 'Request is too large' });
      chunks.push(chunk);
    }
    let input;
    try { input = JSON.parse(Buffer.concat(chunks).toString('utf8')); }
    catch { return send(400, { error: 'Invalid JSON' }); }
    try { validateAgentRequest(input); }
    catch { return send(400, { error: 'Invalid WeKan API request' }); }
    const result = await callWeKanApi(input, context);
    return send(200, result);
  } catch (error) {
    console.error('Nextcloud Assistant API request failed:', error.message);
    return send(502, { error: 'WeKan API request failed or session cleanup failed; the action may have completed. Verify it before retrying and check the server logs.' });
  }
}
