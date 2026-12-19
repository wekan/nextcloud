import http from 'node:http';

const port = Number(process.env.APP_PORT);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  console.error('Invalid APP_PORT');
  process.exit(1);
}
const host = process.env.APP_HOST;
const target = process.env.HP_SHARED_KEY
  ? { socketPath: '/tmp/exapp.sock' }
  : { hostname: !host || host === '0.0.0.0' || host === '::' ? '127.0.0.1' : host, port };
const request = http.get({ ...target, path: '/heartbeat', timeout: 3500 }, response => {
  response.resume();
  process.exitCode = response.statusCode === 200 ? 0 : 1;
});
request.on('timeout', () => request.destroy(new Error('Health check timed out')));
request.on('error', error => {
  console.error(`ExApp health check failed: ${error.message}`);
  process.exitCode = 1;
});
