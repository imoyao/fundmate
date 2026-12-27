# R2 两把 scoped token 与只读管理台运维手册（#4085）

> 口径源：`docs/design/manager-report-product-design.md` §9.11.5 / §9.11.6；总卡 #4077。
> 本手册只讲运维凭证与查看方式，**不新增后端管理后台路由，也不部署第三方业务管理应用**。

## 1. 为什么必须两把 token

fundmate 后端是桶内原件的**唯一写入方**：每次写入都先流式算 SHA-256，命中已有对象即跳过上传，并登记 `content_blob` + `blob_acl` + `research_material`。任何绕过这条链路的 Put / Delete 都会制造「桶里有对象、库里没记录」或「库里有记录、桶里没原件」的孤儿对象。

因此：

- 后端用一把**读写** token；
- 运维查看用另一把**只读** token；
- **两把不同 scoped token**：Access Key ID 必须不同，权限范围也必须不同，且都**只授权目标 bucket**。

日常排障优先用 Cloudflare 官方 Dashboard；需要更顺手的纯 Web 浏览时，可静态托管 `vikiboss/r2-web`（MIT、纯前端直连、零后端、凭证存浏览器本地）。**禁止在管理台手工修改或删除原件。**

## 2. 权限矩阵

| 用途 | 凭证位置 | Cloudflare Scoped Token 权限 | 允许 | 禁止 |
|---|---|---|---|---|
| 后端读写 | `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY`（服务环境变量） | `Object Read & Write`，Resources 限定 `Specific bucket → <R2_BUCKET>` | `PutObject` / `GetObject` / `HeadObject` / `DeleteObject` / `ListObjectsV2` | 其余 bucket、Account Settings、给管理台复用 |
| 管理台只读 | `R2_READONLY_ACCESS_KEY_ID` / `R2_READONLY_SECRET_ACCESS_KEY`（仅运维本机临时环境变量 / r2-web 浏览器本地） | `Object Read`，Resources 限定 `Specific bucket → <R2_BUCKET>` | `ListObjectsV2` / `GetObject` / `HeadObject` | `PutObject` / `DeleteObject` / 任何写权限 |

> 两把 token 都不要给 Account 级权限（Account Settings / Bucket Create / Bucket Delete）。
> 后端四件套缺任一即显性报错，**不静默回落本地盘**（`R2BlobStore.from_env`）。

## 3. Cloudflare 侧配置步骤

1. 进入 **Cloudflare Dashboard → R2 → Manage R2 API Tokens → Create API Token**。
2. 第一把 `fundmate-backend-rw`：Permissions 选 **Object Read & Write**；Resources 选 **Apply to specific buckets only** 并勾选目标 bucket（如 `fundmate-blobs`）；TTL 按需设置。写入服务环境变量 `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY`，与 `R2_ACCOUNT_ID` / `R2_BUCKET` 配套。
3. 第二把 `fundmate-ops-readonly`：Permissions 选 **Object Read**；Resources 同样只勾选目标 bucket；记录 Access Key ID / Secret Access Key 交给运维本人保管。**不要写进后端环境变量、不要提交进仓库、不要填进 r2-web 之外的任何网页。**
4. 若使用 `vikiboss/r2-web`，在目标 bucket 的 **Settings → CORS Policy** 添加一条只读规则（凭据仅存浏览器本地，不经过我方后端）：

```json
[
  {
    "AllowedOrigins": ["https://<r2-web-static-host>"],
    "AllowedMethods": ["GET", "HEAD"],
    "AllowedHeaders": ["authorization", "x-amz-content-sha256", "x-amz-date"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3600
  }
]
```

`ExposeHeaders` 必须包含 `ETag`，否则纯前端 S3 客户端读不到对象校验信息。

## 4. 只读校验脚本（验收判据 2）

不要凭 Dashboard 上的勾选项「以为」管理台只读，必须拿这把只读 token 真发一次读、一次写、一次删，确认写与删被 `403 AccessDenied` 拒绝：

```bash
export R2_ACCOUNT_ID="<account_id>"
export R2_BUCKET="<bucket>"
export R2_READONLY_ACCESS_KEY_ID="<只读 token 的 Access Key ID>"
export R2_READONLY_SECRET_ACCESS_KEY="<只读 token 的 Secret Access Key>"

node scripts/check_r2_readonly_token.mjs
```

脚本用零依赖 AWS SigV4（s3v4 + Path-Style，与后端 boto3 配置一致）执行四项判据：

| 判据 | 请求 | 期望 |
|---|---|---|
| `read_list` | `GET /<bucket>?list-type=2&max-keys=1` | 200 |
| `read_head_missing` | `HEAD /<bucket>/_readonly_probe/missing-<nonce>` | 404（不是 403） |
| `write_put` | `PUT /<bucket>/_readonly_probe/probe-<nonce>` | 403 + `AccessDenied` |
| `write_delete` | `DELETE /<bucket>/_readonly_probe/probe-<nonce>` | 403 + `AccessDenied` |

退出码：`0` = 只读成立；`1` = 任一写/删未被拒、或读权限失败、或签名错误；`2` = 缺只读凭证（fail-closed）。可加 `--json` 输出结构化结果。

**fail-closed 约束**：脚本绝不拿后端读写 token（`R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY`）当只读凭证；只配了后端 token 时直接退出 2 并提示。若探针 `PUT` 意外成功，脚本会立即用同一把 token 删除自己造的探针对象（避免留下孤儿对象），但仍判 FAIL，必须立即收窄该 token 权限并清理 `_readonly_probe/` 前缀残留。

离线回归网：`node --test scripts/tests/check_r2_readonly_token.test.js`（本地假 S3 端点覆盖只读 PASS、可写 FAIL、仅可删 FAIL、签名错 FAIL、读被拒 FAIL、CLI fail-closed、配置与路由核对）。

## 5. 验收与改动边界

| #4085 验收标准 | 证据 |
|---|---|
| 1. 后端与管理台凭证分离 | 本手册 §2 权限矩阵 + `backend/.env.example` 注释 + Cloudflare 两把 token 的 scoped 权限 |
| 2. 管理台凭证不具备写权限 | `scripts/check_r2_readonly_token.mjs` 对目标 bucket 实跑 `write_put` / `write_delete` 均 403 AccessDenied（退出码 0） |
| 3. 不新增后端管理后台路由与第三方服务部署 | 改动清单仅含本手册、`.env.example`、校验脚本与单测；`backend/app/domains/storage/views.py` 仍只有 5 个端点；无 Worker / D1 / 新账号体系 |

## 6. 反向压力与常见误配

- **把后端读写 token 填进 r2-web**：浏览界面立刻具备写权限，人工一次误点就绕过去重与元数据登记，等于拆掉 §9.11.5 的前提。
- **只读 token 误配成 Account 级 Object Read**：可读其他 bucket，违背最小权限；Resources 必须勾选具体 bucket。
- **只检查 token 名字含 `readonly`**：名字不构成权限证据，必须实跑 put/delete 校验。
- **给只读 token 配 `AllowedMethods: ["GET","HEAD","PUT"]` 的 CORS**：CORS 只是浏览器放行，真正兜底是 token 权限；两者都必须只读。
- **撤销/替换 token**：用户 BYO 授权撤销是预期断链态（§9.11.3），管理台只读 token 轮换不影响 `research_material` 与快照；只需重新跑一次只读校验。
