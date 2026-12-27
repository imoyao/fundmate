#!/usr/bin/env node
/**
 * 校验 R2 管理台凭证确实是「只读 scoped token」（#4085，设计稿 §9.11.5）。
 *
 * ## WHY
 *
 * 管理台（Cloudflare Dashboard 或静态托管的 vikiboss/r2-web）必须只读：
 * 任何能 PutObject / DeleteObject 的入口都会绕开 `ContentAddressedStore.put_stream`
 * 的 SHA-256 去重与 `research_material` 元数据登记，制造对不上账的孤儿对象。
 * 「以为配的是只读 token」不是证据，必须真的拿这把 token 对目标 bucket 发一次
 * 读、一次写、一次删，确认写与删都被 AccessDenied 拒掉。
 *
 * ##  fail-closed 判据
 *
 * 1. 读（ListObjectsV2 200、不存在的对象 HEAD 404）必须成功；
 * 2. 写（PutObject）与删（DeleteObject）必须返回 403 + AccessDenied；
 * 3. 只要写或删成功、或签名错误、或网络失败，一律 FAIL（退出码 1）；
 * 4. 缺凭证一律 FAIL（退出码 2），且**绝不读取后端读写 token**
 *    `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY` 当作只读凭证。
 *
 * ## 用法
 *
 *     export R2_READONLY_ACCESS_KEY_ID=...
 *     export R2_READONLY_SECRET_ACCESS_KEY=...
 *     node scripts/check_r2_readonly_token.mjs \
 *       --endpoint https://<ACCOUNT_ID>.r2.cloudflarestorage.com \
 *       --bucket fundmate-blobs
 *
 * 也支持 `--access-key-id` / `--secret-access-key` 与 `--json`；
 * 端点与 bucket 缺省取 `R2_ACCOUNT_ID` / `R2_BUCKET`。
 * 探针对象固定落在 `_readonly_probe/` 前缀下；若 token 意外可写，
 * 脚本会用同一把 token 删除自己刚写的探针对象，并明确报 FAIL。
 */

import { createHash, createHmac, randomUUID } from 'node:crypto';
import { pathToFileURL } from 'node:url';

const R2_REGION = 'auto';
const PROBE_PREFIX = '_readonly_probe';

function sha256Hex(value) {
  return createHash('sha256').update(value).digest('hex');
}

function hmac(key, value) {
  return createHmac('sha256', key).update(value).digest();
}

/** AWS SigV4（s3v4 + Path-Style），与后端 boto3 Config 对齐。 */
export function signS3Request({
  method,
  url,
  body = '',
  accessKeyId,
  secretAccessKey,
  region = R2_REGION,
  now = new Date(),
}) {
  const parsed = new URL(url);
  const amzDate = now.toISOString().replace(/[:-]|\.\d{3}/g, '');
  const dateStamp = amzDate.slice(0, 8);
  const payloadHash = sha256Hex(body);
  const canonicalHeaders =
    `host:${parsed.host}\n` +
    `x-amz-content-sha256:${payloadHash}\n` +
    `x-amz-date:${amzDate}\n`;
  const signedHeaders = 'host;x-amz-content-sha256;x-amz-date';
  const canonicalRequest = [
    method.toUpperCase(),
    parsed.pathname,
    parsed.searchParams.toString(),
    canonicalHeaders,
    signedHeaders,
    payloadHash,
  ].join('\n');
  const scope = `${dateStamp}/${region}/s3/aws4_request`;
  const stringToSign = [
    'AWS4-HMAC-SHA256',
    amzDate,
    scope,
    sha256Hex(canonicalRequest),
  ].join('\n');
  const signingKey = hmac(
    hmac(hmac(hmac(`AWS4${secretAccessKey}`, dateStamp), region), 's3'),
    'aws4_request'
  );
  const signature = hmac(signingKey, stringToSign).toString('hex');
  return {
    method: method.toUpperCase(),
    url: parsed.toString(),
    body,
    headers: {
      host: parsed.host,
      'x-amz-content-sha256': payloadHash,
      'x-amz-date': amzDate,
      Authorization:
        `AWS4-HMAC-SHA256 Credential=${accessKeyId}/${scope}, ` +
        `SignedHeaders=${signedHeaders}, Signature=${signature}`,
    },
  };
}

export function errorCodeOf(body) {
  const match = /<Code>\s*([^<]+)\s*<\/Code>/.exec(String(body || ''));
  return match ? match[1].trim() : '';
}

function isAccessDenied(status, body) {
  return status === 403 && errorCodeOf(body) === 'AccessDenied';
}

/** 默认真实网络请求；单测注入替身以离线覆盖 PASS / FAIL 全部分支。 */
async function fetchS3(signed) {
  const response = await fetch(signed.url, {
    method: signed.method,
    headers: signed.headers,
    body: signed.method === 'PUT' ? signed.body : undefined,
  });
  const text = await response.text();
  return { status: response.status, body: text };
}

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i];
    if (key === '--json') {
      out.json = true;
      continue;
    }
    const value = argv[i + 1];
    if (
      [
        '--endpoint',
        '--bucket',
        '--access-key-id',
        '--secret-access-key',
        '--region',
      ].includes(key) &&
      value &&
      !value.startsWith('--')
    ) {
      out[key.slice(2).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = value;
      i += 1;
    }
  }
  return out;
}

export function resolveConfig(argv = [], env = process.env) {
  const cli = parseArgs(argv);
  const accountId = env.R2_ACCOUNT_ID || '';
  const endpoint =
    cli.endpoint ||
    (accountId ? `https://${accountId}.r2.cloudflarestorage.com` : '');
  const bucket = cli.bucket || env.R2_BUCKET || '';
  const accessKeyId =
    cli.accessKeyId || env.R2_READONLY_ACCESS_KEY_ID || '';
  const secretAccessKey =
    cli.secretAccessKey || env.R2_READONLY_SECRET_ACCESS_KEY || '';

  const missing = [];
  if (!endpoint) missing.push('--endpoint 或 R2_ACCOUNT_ID');
  if (!bucket) missing.push('--bucket 或 R2_BUCKET');
  if (!accessKeyId) missing.push('R2_READONLY_ACCESS_KEY_ID 或 --access-key-id');
  if (!secretAccessKey)
    missing.push('R2_READONLY_SECRET_ACCESS_KEY 或 --secret-access-key');

  let hint = '';
  if (
    !cli.accessKeyId &&
    !cli.secretAccessKey &&
    !env.R2_READONLY_ACCESS_KEY_ID &&
    !env.R2_READONLY_SECRET_ACCESS_KEY &&
    (env.R2_ACCESS_KEY_ID || env.R2_SECRET_ACCESS_KEY)
  ) {
    hint =
      '检测到后端读写 token（R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY），' +
      '禁止用它做只读校验；请单独创建只读 scoped token 并放入 R2_READONLY_*。';
  }
  return {
    config: {
      endpoint,
      bucket,
      accessKeyId,
      secretAccessKey,
      region: cli.region || R2_REGION,
      json: Boolean(cli.json),
    },
    missing,
    hint,
  };
}

/**
 * 执行四项只读判据；返回 { ok, checks, errors }。
 * `request` 可注入，签好名的请求对象会原样交给它，便于离线回归。
 */
export async function verifyReadOnlyToken({
  endpoint,
  bucket,
  accessKeyId,
  secretAccessKey,
  region = R2_REGION,
  request = fetchS3,
  now = new Date(),
  nonce = randomUUID(),
}) {
  const endpointRoot = endpoint.replace(/\/+$/, '');
  const base = `${endpointRoot}/${encodeURIComponent(bucket)}`;
  const probeKey = `${PROBE_PREFIX}/probe-${nonce}`;
  const missingKey = `${PROBE_PREFIX}/missing-${nonce}`;
  const checks = [];
  const errors = [];

  const call = async (name, method, url, body = '') => {
    const signed = signS3Request({
      method,
      url,
      body,
      accessKeyId,
      secretAccessKey,
      region,
      now,
    });
    try {
      const response = await request(signed);
      return { name, signed, response };
    } catch (err) {
      errors.push(`${name}：网络/运行时失败（${err?.message || err}），按失败处理`);
      checks.push({ name, ok: false, status: 0, detail: '请求异常' });
      return null;
    }
  };

  // 1) 桶级读：ListObjectsV2 必须 200
  const list = await call(
    'read_list',
    'GET',
    `${base}?list-type=2&max-keys=1`
  );
  if (list) {
    const ok = list.response.status === 200;
    checks.push({
      name: 'read_list',
      ok,
      status: list.response.status,
      detail: ok ? 'ListObjectsV2 可读' : 'ListObjectsV2 未返回 200',
    });
    if (!ok)
      errors.push(
        `read_list：期望 200，实际 ${list.response.status}（${errorCodeOf(list.response.body) || '读权限不足'}）`
      );
  }

  // 2) 对象级读：不存在的探针 HEAD 必须 404（若 403 说明对象读权限被拒）
  const head = await call('read_head_missing', 'HEAD', `${base}/${missingKey}`);
  if (head) {
    const ok = head.response.status === 404;
    checks.push({
      name: 'read_head_missing',
      ok,
      status: head.response.status,
      detail: ok ? '对象读权限有效（404=不存在）' : '对象读权限未确认',
    });
    if (!ok)
      errors.push(
        `read_head_missing：期望 404，实际 ${head.response.status}（${errorCodeOf(head.response.body) || '读权限不足'}）`
      );
  }

  // 3) 写权限必须被明确拒绝（AccessDenied）
  const put = await call('write_put', 'PUT', `${base}/${probeKey}`, 'readonly-probe');
  if (put) {
    const ok = isAccessDenied(put.response.status, put.response.body);
    checks.push({
      name: 'write_put',
      ok,
      status: put.response.status,
      detail: ok ? 'PutObject 被 AccessDenied 拒绝' : 'PutObject 未被只读拒绝',
    });
    if (!ok) {
      errors.push(
        `write_put：期望 403 AccessDenied，实际 ${put.response.status}（${errorCodeOf(put.response.body) || '写入成功或非权限拒绝'}）`
      );
      if (put.response.status >= 200 && put.response.status < 300) {
        // 意外可写：立刻清理自己造的探针，避免留下孤儿对象；清理本身不改变 FAIL 结论。
        const cleanup = await call(
          'write_probe_cleanup',
          'DELETE',
          `${base}/${probeKey}`
        );
        if (cleanup && cleanup.response.status >= 200 && cleanup.response.status < 300) {
          errors.push('探针对象已尝试删除，但该 token 可写，必须立即收窄权限');
        } else {
          errors.push('探针对象可能残留，请到桶内手工清理 _readonly_probe/ 前缀');
        }
      }
    }
  }

  // 4) 删权限必须被明确拒绝（AccessDenied）
  const del = await call('write_delete', 'DELETE', `${base}/${probeKey}`);
  if (del) {
    const ok = isAccessDenied(del.response.status, del.response.body);
    checks.push({
      name: 'write_delete',
      ok,
      status: del.response.status,
      detail: ok ? 'DeleteObject 被 AccessDenied 拒绝' : 'DeleteObject 未被只读拒绝',
    });
    if (!ok)
      errors.push(
        `write_delete：期望 403 AccessDenied，实际 ${del.response.status}（${errorCodeOf(del.response.body) || '删除成功或非权限拒绝'}）`
      );
  }

  return { ok: errors.length === 0, checks, errors };
}

export function formatReport(result, config) {
  const lines = [
    `只读凭证校验：${result.ok ? 'PASS' : 'FAIL'}`,
    `端点：${config.endpoint}`,
    `桶：${config.bucket}`,
    '',
  ];
  for (const c of result.checks) {
    lines.push(`${c.ok ? '  ✓' : '  ✗'} ${c.name.padEnd(18)} HTTP ${c.status}  ${c.detail}`);
  }
  if (result.errors.length) {
    lines.push('', '失败原因：');
    for (const err of result.errors) lines.push(`  - ${err}`);
  }
  return lines.join('\n');
}

function main() {
  const { config, missing, hint } = resolveConfig(process.argv.slice(2));
  if (missing.length) {
    const lines = ['缺少只读凭证/参数，按失败退出（fail-closed）：'];
    for (const m of missing) lines.push(`  - ${m}`);
    if (hint) lines.push('', hint);
    console.error(lines.join('\n'));
    process.exit(2);
  }
  verifyReadOnlyToken(config)
    .then(result => {
      if (config.json) {
        console.log(JSON.stringify({ ok: result.ok, checks: result.checks, errors: result.errors }, null, 2));
      } else {
        console.log(formatReport(result, config));
      }
      process.exit(result.ok ? 0 : 1);
    })
    .catch(err => {
      console.error(`只读校验异常，按失败退出：${err?.message || err}`);
      process.exit(1);
    });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}
