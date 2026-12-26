/**
 * check_r2_readonly_token 回归网（#4085）。
 *
 * 用本地假 S3 端点覆盖「只读 PASS」「可写 FAIL」「只可删 FAIL」「签名错 FAIL」
 * 「读被拒 FAIL」五条路径，外加 CLI fail-closed 与配置/路由静态核对。
 * 重点防假绿：断言 write_put / write_delete 真的被发出、SigV4 头真的存在，
 * 且任何写/删成功都会把结论翻红。
 */
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';
import { pythonOrFail } from './_python-interpreter.mjs';
import {
  errorCodeOf,
  formatReport,
  resolveConfig,
  signS3Request,
  verifyReadOnlyToken
} from '../check_r2_readonly_token.mjs';

// 本文件核对后端 storage/views.py 的路由清单，会被 guard_python_interpreter
// 的「会拉 Python 子进程」宽口径推导命中；按该守卫契约接上唯一探测模块。
const PY = pythonOrFail();

const ROOT = process.cwd();
const SCRIPT = join(ROOT, 'scripts', 'check_r2_readonly_token.mjs');
const FAKE_KEY_ID = 'fake-readonly-access-key-xxxx-0001';
const FAKE_SECRET = 'fake-readonly-secret-key-xxxx-0002';

const DENY_XML = code => `<Error><Code>${code}</Code><Message>denied</Message></Error>`;

function createFakeS3(mode) {
  const seen = [];
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    let body = '';
    for await (const chunk of req) body += chunk;
    seen.push({
      method: req.method,
      url: url.toString(),
      auth: req.headers.authorization || '',
      sha: req.headers['x-amz-content-sha256'] || '',
      body
    });
    const deny = code => {
      res.writeHead(403, { 'Content-Type': 'application/xml' });
      res.end(DENY_XML(code));
    };

    if (mode === 'bad-signature') return deny('SignatureDoesNotMatch');
    if (!/^AWS4-HMAC-SHA256 Credential=/.test(req.headers.authorization || ''))
      return deny('AccessDenied');
    if (!req.headers['x-amz-content-sha256']) return deny('AccessDenied');

    if (req.method === 'GET' && url.searchParams.get('list-type') === '2') {
      if (mode === 'list-denied') return deny('AccessDenied');
      res.writeHead(200, { 'Content-Type': 'application/xml' });
      res.end('<ListBucketResult></ListBucketResult>');
      return;
    }
    if (req.method === 'HEAD') {
      res.writeHead(404);
      res.end();
      return;
    }
    if (req.method === 'PUT') {
      if (mode !== 'writable') return deny('AccessDenied');
      res.writeHead(200, { ETag: '"fake-etag"' });
      res.end();
      return;
    }
    if (req.method === 'DELETE') {
      if (mode !== 'writable' && mode !== 'delete-only') return deny('AccessDenied');
      res.writeHead(204);
      res.end();
      return;
    }
    res.writeHead(405);
    res.end();
  });
  return { server, seen };
}

async function withFakeS3(mode, fn) {
  const { server, seen } = createFakeS3(mode);
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address();
  try {
    return await fn(`http://127.0.0.1:${port}`, seen);
  } finally {
    await new Promise(resolve => server.close(resolve));
  }
}

const baseConfig = endpoint => ({
  endpoint,
  bucket: 'fundmate-blobs',
  accessKeyId: FAKE_KEY_ID,
  secretAccessKey: FAKE_SECRET,
  nonce: 'probe-fixed-0001'
});

test('SigV4 签名输出包含 Credential / SignedHeaders / x-amz-content-sha256', () => {
  const signed = signS3Request({
    method: 'PUT',
    url: 'https://example-account.r2.cloudflarestorage.com/fundmate-blobs/blobs/abc',
    body: 'hello',
    accessKeyId: FAKE_KEY_ID,
    secretAccessKey: FAKE_SECRET,
    now: new Date('2026-12-26T00:00:00Z')
  });
  assert.match(signed.headers.Authorization, /AWS4-HMAC-SHA256 Credential=fake-readonly-access-key-xxxx-0001\/\d{8}\/auto\/s3\/aws4_request/);
  assert.match(signed.headers.Authorization, /SignedHeaders=host;x-amz-content-sha256;x-amz-date/);
  assert.equal(signed.headers['x-amz-date'], '20261226T000000Z');
  assert.match(signed.headers['x-amz-content-sha256'], /^[0-9a-f]{64}$/);
  assert.equal(errorCodeOf(DENY_XML('AccessDenied')), 'AccessDenied');
});

test('只读 token：读成功、写与删被 AccessDenied 拒绝 ⇒ PASS', async () => {
  await withFakeS3('readonly', async (endpoint, seen) => {
    const result = await verifyReadOnlyToken(baseConfig(endpoint));
    assert.equal(result.ok, true, formatReport(result, baseConfig(endpoint)));
    assert.equal(result.errors.length, 0);
    assert.deepEqual(
      result.checks.map(c => c.name),
      ['read_list', 'read_head_missing', 'write_put', 'write_delete']
    );
    assert.ok(result.checks.every(c => c.ok));
    // 防假绿：四项请求真的都发出去了，且都带 SigV4 头
    assert.deepEqual(
      seen.map(s => s.method),
      ['GET', 'HEAD', 'PUT', 'DELETE']
    );
    assert.ok(seen.every(s => s.auth.startsWith('AWS4-HMAC-SHA256 Credential=')));
    assert.ok(seen.every(s => /^[0-9a-f]{64}$/.test(s.sha)));
    assert.ok(seen[2].url.includes('/_readonly_probe/probe-probe-fixed-0001'));
  });
});

test('可写 token：put 与 delete 成功 ⇒ FAIL（并尝试清理探针）', async () => {
  await withFakeS3('writable', async (endpoint, seen) => {
    const result = await verifyReadOnlyToken(baseConfig(endpoint));
    assert.equal(result.ok, false);
    assert.ok(result.errors.some(e => e.startsWith('write_put：')));
    assert.ok(result.errors.some(e => e.startsWith('write_delete：')));
    assert.equal(seen[0].method, 'GET');
    assert.equal(seen[2].method, 'PUT');
    assert.equal(seen[3].method, 'DELETE'); // 意外可写后的探针清理
    assert.equal(seen[4].method, 'DELETE'); // 正式的删权限探测
  });
});

test('仅可删 token：put 被拒但 delete 成功 ⇒ FAIL', async () => {
  await withFakeS3('delete-only', async (endpoint, seen) => {
    const result = await verifyReadOnlyToken(baseConfig(endpoint));
    assert.equal(result.ok, false);
    assert.equal(result.errors.length, 1);
    assert.ok(result.errors[0].startsWith('write_delete：'));
    assert.deepEqual(seen.map(s => s.method), ['GET', 'HEAD', 'PUT', 'DELETE']);
  });
});

test('签名错误：403 SignatureDoesNotMatch 不算只读通过 ⇒ FAIL', async () => {
  await withFakeS3('bad-signature', async endpoint => {
    const result = await verifyReadOnlyToken(baseConfig(endpoint));
    assert.equal(result.ok, false);
    assert.ok(result.errors.some(e => e.startsWith('read_list：')));
    assert.ok(result.errors.some(e => e.includes('SignatureDoesNotMatch')));
    // 签名错误不能当成「只读权限拒绝」，写与删也必须判失败
    const writeChecks = result.checks.filter(c => c.name === 'write_put' || c.name === 'write_delete');
    assert.equal(writeChecks.length, 2);
    assert.ok(writeChecks.every(c => !c.ok));
  });
});

test('对象列表读被拒 ⇒ FAIL', async () => {
  await withFakeS3('list-denied', async endpoint => {
    const result = await verifyReadOnlyToken(baseConfig(endpoint));
    assert.equal(result.ok, false);
    assert.equal(result.errors.length, 1);
    assert.ok(result.errors[0].startsWith('read_list：'));
  });
});

function cleanEnv(extra = {}) {
  const env = { ...process.env };
  for (const key of [
    'R2_ACCOUNT_ID',
    'R2_BUCKET',
    'R2_ACCESS_KEY_ID',
    'R2_SECRET_ACCESS_KEY',
    'R2_READONLY_ACCESS_KEY_ID',
    'R2_READONLY_SECRET_ACCESS_KEY'
  ]) {
    delete env[key];
  }
  return { ...env, ...extra };
}

test('CLI fail-closed：缺只读凭证或只给后端读写 token ⇒ exit 2', () => {
  const empty = spawnSync(process.execPath, [SCRIPT], {
    cwd: ROOT,
    env: cleanEnv(),
    encoding: 'utf8'
  });
  assert.equal(empty.status, 2);
  assert.match(empty.stderr, /R2_READONLY_ACCESS_KEY_ID/);

  const rwOnly = spawnSync(process.execPath, [SCRIPT], {
    cwd: ROOT,
    env: cleanEnv({
      R2_ACCOUNT_ID: 'example-account',
      R2_BUCKET: 'fundmate-blobs',
      R2_ACCESS_KEY_ID: 'backend-rw-key-xxxx-0003',
      R2_SECRET_ACCESS_KEY: 'backend-rw-secret-xxxx-0004'
    }),
    encoding: 'utf8'
  });
  assert.equal(rwOnly.status, 2);
  assert.match(rwOnly.stderr, /禁止用它做只读校验/);
});

test('配置与路由核对：两把 token 说明、校验脚本入口、不新增管理后台路由', () => {
  assert.ok(PY.length > 0);
  const envExample = readFileSync(join(ROOT, 'backend', '.env.example'), 'utf8');
  assert.match(envExample, /两把|只读 token/);
  assert.match(envExample, /check_r2_readonly_token\.mjs/);
  assert.match(envExample, /R2_ACCESS_KEY_ID/);

  const opsDoc = readFileSync(join(ROOT, 'docs', 'dev', 'r2-scoped-tokens.md'), 'utf8');
  assert.match(opsDoc, /两把不同 scoped token/);
  assert.match(opsDoc, /Object Read/);
  assert.match(opsDoc, /ETag/);
  assert.match(opsDoc, /check_r2_readonly_token\.mjs/);

  const views = readFileSync(
    join(ROOT, 'backend', 'app', 'domains', 'storage', 'views.py'),
    'utf8'
  );
  const routes = [...views.matchAll(/@storage_bp\.(get|post|put|patch|delete)\('([^']+)'\)/g)].map(
    m => `${m[1].toUpperCase()} ${m[2]}`
  );
  assert.deepEqual(routes, [
    'POST /blobs/',
    'GET /blobs/<sha256>/',
    'POST /byo/',
    'GET /byo/',
    'DELETE /byo/'
  ]);

  const cfg = resolveConfig([], cleanEnv({ R2_ACCOUNT_ID: 'acct-1', R2_BUCKET: 'bkt-1' }));
  assert.equal(cfg.config.endpoint, 'https://acct-1.r2.cloudflarestorage.com');
  assert.equal(cfg.missing.length, 2);
});
