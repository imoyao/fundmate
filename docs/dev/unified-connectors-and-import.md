---
title: 连接器、认证与导入体系统一设计
---

# 连接器、认证与导入体系统一设计

> 状态：**持续更新中的设计文档**（2026-12-15 起）。本文是
> [`mcp-connection-management.md`](./mcp-connection-management.md) 的续篇与修订，
> 收拢「统一认证 / Skill 接入 / 解析导入 / 导入页 UI」的讨论结论。
> 每次讨论有结论变化，直接改本文并在 §7 记一笔。

## 0. 一句话结论

**认证方式、连接实例、凭据存储三者拆开；Skill 是连接器的一种认证/取数方式，不是独立体系；解析导入复用现有策略模式；导入页共用一套组件与尺寸/字阶规范。**
服务端可以为用户各自完成扫码登录并加密持有凭据，ttskill 原版 CLI 只是桌面端参考实现，不是唯一形态。

## 1. 现状问题与已查明根因

### 1.1 两套导入通道（已有，但 MCP 选错了参照）

| 通道 | 入口 | 产出 |
|---|---|---|
| 持仓快照导入 | `orchestrator_holdings.commit_holdings` → `PositionService.upsert_from_holding` → `position_snapshot_command` | `positions` 锚点 + `position_import_meta`，不生成流水 |
| 交易流水导入 | `import_entry.commit_import_rows` → `ImportOrchestrator.commit` | `transactions`，逐笔增减持仓、算成本与已实现盈亏 |

- MCP 的 `mcp_flow.py` 有 `opening`（期初建仓）与 `history`（历史流水）两模式，**都走流水通道**；
  期初把持仓写成每只一笔 `deposit` 流水，后续再回放历史流水就会叠加（账本 34 翻倍根因）。
- PR #3667 已加互斥硬闸（opening 账本禁导建仓日及以前流水）；是否改走快照通道仍未决（见 §5）。

### 1.2 解析层未统一

- Excel 导入走 `services/importer/registry.py` 的 `PARSER_REGISTRY`（`BaseImportParser` / `BaseHoldingParser` 双轨）；
- MCP 流水在 `services/importer/mcp_flow.py` 里直接 `map_stock_row` / `map_fund_row` 产出预览行，**绕过 registry**；
- 两边的去重指纹、业务类型字符串口径不一致，导致以下已知差异（2026-12-15 盘点）：

| 现象 | 根因 |
|---|---|
| 142 条派息/缴税重复导入 | 预览行 `op_type` 为 `dividend_cash`/`tax`，库内 `txn_type` 为 `dividend`/`dividend_tax`，判重键不同形，近似判重匹配不上 |
| 4 组上游同形行被折叠成一条 | `assign_hashes` 同指纹一律折叠；实际是真实分笔（卫星 E 少 5000 份、通信 ETF / 联创转债 / 淳中转债残留），上游无流水号不能硬猜 |
| 美团 03690 持仓翻倍 | 同一买入导了两次（重复导入）+ 港股币种/市场口径不一致（本地 `market/currency=CN_A/CNY`，上游 `entryMoney` 12662.88 为人民币折算价）；不是单一「缺港股行情」 |

### 1.3 导入页 UI 两套各写各的

- `mcp-import` 与 `import` 两套页面各自造按钮/工具条/状态标签 CSS；
- 97 处显式 `size="small/default/large"` 混用（同一排 24px 与 40px 并排）；
- `--text-label` 被当通用字号用，残留 `0.85em/0.7em/0.65em` 绕过 token；
- 现有守卫不查按钮同高、字阶越级、尺寸混用，也没有视觉基线。

### 1.4 连接与凭据层现状

- `mcp_providers.auth_types` 只有 `oauth2` / `static_token`；
- `user_mcp_credentials` 表名与字段只覆盖 MCP OAuth，接入 Skill / 扫码登录后语义不成立；
- `docs/dev/mcp-connection-management.md` §1.2–1.3 的原结论「不能绕过 CLI 直接持有 token / 登录态不存库」已按 P0 实测修订（见 §2.5）。

## 2. ttskill 协议实测（P0 Spike，2026-12-15）

### 2.1 包与运行形态

- 基础包 `ttskill-base-win32-x64-0.1.2` 自带 `runtime/node.exe`（Node ≥ 18），不要求用户装 Node；
- 运行目录 `TTSKILL_HOME`（默认 `%LOCALAPPDATA%\TTFund\ttfund-skills`，macOS/Linux 类似），含 `auth/ skills/ cache/ config/ logs/ tmp/`；
- 凭据存储：macOS Keychain / **Windows DPAPI**；`credential-store.js` 在 **Linux 直接抛错**
  （「当前平台暂不支持安全凭证存储」），且 `token` 条目名按 token 路径 hash，依赖本地用户目录。

### 2.2 登录协议（从 `login-flow.js` 与前端 bundle `index-d0d29d4e.js` 确认）

1. 本地生成 Ed25519 device key（`device_public_key` = raw 32 字节 base64url；私钥 PEM 本地保存）；
2. 构造登录页 URL：`{webBase}/cli-login?client_name=...&client_version=...&platform=...&machine_name=...&machine_id=...&callback_url=...&device_public_key=...&sign_algorithm=ed25519&callback_payload=session&token_exchange=cli_signed&local_callback_timeout_seconds=300&local_callback_expires_at=...`；
3. 页面 `POST {apiBase}/openapi/cli-login/session/start` 创建会话，返回 `session_id` / `device_code` / `user_code` / `verification_uri_complete`（约 `expires_in=599s`、`interval=3s`）；
4. 用户扫码/确认授权（`/cli-approve` 页，`session/detail` + `session/approve`）；
5. 批准后页面执行 `fetch(callback_url, {method:'POST', headers:{'Content-Type':'application/json'}, body:{session_id, device_code, login_trace_id, status, callback_payload, token_exchange, ...}})`；**前端仅校验 `callback_url` 协议为 http/https，不限制 localhost**；
6. 回调接收方拿 `session_id` + `device_code`，`POST {apiBase}/openapi/cli-login/session/token`，带设备签名头换 `access_token`；
7. 业务调用 `POST {apiBase}/openapi/skill/invoke`，头：`Authorization: Bearer <access_token>`、`X-TTSkill-Env: prod`、以及设备签名头。

设备签名（`crypto-utils.js`）：

```text
payload = METHOD \n requestPath \n sha256_hex(body) \n timestamp \n nonce \n sessionId
X-Session-Id / X-Timestamp / X-Nonce / X-Body-SHA256 / X-Signature(base64url Ed25519)
requestPath = URL path 去掉 /ai-smart-skill-service 前缀（如 /openapi/...）
```

### 2.3 已实测与待实测

| 项 | 结果 | 证据 |
|---|---|---|
| 服务端接受非 localhost 回调地址 | **是** | `POST /openapi/cli-login/session/start` 传 `callback_url=https://example.com/ttfund-callback` 返回 200，`verification_uri_complete` 原样携带该回调地址 |
| 前端回调是否限制域名 | **否** | bundle `bL()` 只校验 `http:`/`https:`，然后 `fetch(callback_url, POST JSON)`，6s 超时；错误文案 `local_callback_unreachable` |
| 真实浏览器跨域 POST 到外部 HTTPS 回调 | **通过** | App 扫码确认后跨域 POST `https://httpbin.org/post` 成功（该端点返回 `Access-Control-Allow-Origin: https://skills.tiantianfunds.com`）；详见 §2.3d |
| token 有效期 / 过期行为 | **expires_in=2592000（30 天）**，返回 `refresh_token`（刷新接口待验） | 服务端签名换 token 返回 `expires_at` 约 30 天、`scope=skill.invoke`；`http-client.js` 401 只提示重登 |
| 业务包数据可用性（`ACCOUNT_HOLDING` / `TRADE_QUERY`） | **部分可用，字段偏展示态** | 见 §2.3b 抽样；缺份额/成本，数量金额是带单位字符串 |
| 多用户同出口 IP 调上游 | 待评估 | 风控/限流未知 |

### 2.3b 本机登录与业务包抽样（2026-12-15 实测）

- `ttskill login` 真机扫码成功（约 50s），token 存 Windows DPAPI，`scope=skill.invoke`，30 天后过期；
  `ttskill` 自带 Node 运行时，安装包 `install.ps1` 写入用户 PATH。
- `ACCOUNT_HOLDING`：
  - `holding_total` 返回总资产各分项（`total/fund/tg/hqb/gdlc/pension/gold`），抽样值约 7130.98 元；
  - `holding_list` 返回 10 条，字段仅 `fundName/fundCode/assetValue/holdProfit/holdProfitRate/constantProfit/constantProfitRate/dailyProfit/ptype`，**没有份额、成本、持仓日期、净值**；
  - 其余动作（`holding_hqb/holding_gold/holding_pension/holding_tg`）按资产类型分表。
- `TRADE_QUERY`：
  - `trade_list` 默认返回近约 30 天 8 条（`tradeType=fund|tg|hqb`），字段为 `tradeId/fundCode/fundName/businessType(中文)/businessCode/applyCount/confirmCount/statusText/tradeTime/onWay`；
  - `applyCount`/`confirmCount` 是带单位的字符串（如 `0.56元`、`0.01份`、`--`），无单价、无份额/金额分列；
  - 尝试 `start_date/startDate/dateType` 均未改变结果；`trade_detail` 猜测参数返回空结果，**参数契约未确认**（SKILL.md 本地读取被审批拦截，需另找入口确认 `dateType` 枚举、历史跨度上限、`trade_detail` 入参与分页上限）。
- 价值判断（暂定）：**持仓只有市值/收益，不足以直接建 FundMate 持仓（缺份额与成本）**；若交易流水能拉全历史并包含确认份额/金额，可用流水推导持仓；否则天天基金只适合做「市值对照/收益展示」，不适合作为主账本数据源。需在 P0 收尾确认流水历史范围与参数契约。

### 2.3c 授权页登录态、能力范围与调用配额（2026-12-15 续测）

- **授权页报「请先登录后再确认授权」的根因**（截图实测：页面「当前登录：未登录」）：
  `/cli-approve` 页点「确认登录」前要求浏览器侧已有天天基金 H5 登录态（`passportId`）；
  桌面普通浏览器没有 `window.fundH5` 桥，`yN({source:'cli-approve'})` 触发登录失败 →
  页面报 `user_not_logged_in`。正确路径是**用天天基金 App 扫授权二维码**（App 内 WebView 自带登录态），
  或先在同一个浏览器用已登录态的官方 `/cli-login` 页扫码。设备名（`machine_name`）仅展示，
  与 session/device_code/device_public_key 签名校验无关，换设备名不会导致该错误。
- **业务包面**：`skill-package/list` 当前 43 个包，除持仓/交易外还有自选（`TTFUND_FAVOR_ZX`）、
  基金筛选/条件选基/净值/指数/宏观等；其中「自选管理」可作为**自选列表导入**（关注列表数据对象，
  不同于持仓/流水），纳入连接器能力目录时按需登记，不暴露全量。
- **调用配额（用户提供）**：单个用户每天 300 次调用，会员 500 次/天。设计含义：
  不能按页面访问实时打上游，需要按 `(user_id, connector)` 的每日调用预算 + 本地缓存/快照 +
  增量拉取（差量时间窗）+ 定时任务；超预算时回落到本地缓存并显性提示。配额计数与调用日志
  需落在服务端（复用调用审计表），`session/start`、`session/token`、`skill/invoke` 是否统一计数待实测确认。

### 2.3d 服务端全链路实测：通过（2026-12-15）

用服务端自行生成的 Ed25519 设备密钥完成了一次完整 SaaS 登录链路（**全程无本机 CLI**）：

1. `POST /openapi/cli-login/session/start`（`callback_url=https://httpbin.org/post`，自生成 `device_public_key`）→ 得到 `session_id/device_code` 与 `verification_uri_complete`；
2. 把 `verification_uri_complete` 生成二维码，用户**用天天基金 App 扫码**打开 `/cli-approve`（App 内 WebView 有登录态，页面显示脱敏账号）→ 点「确认登录」→ 页面跨域 POST 到 `httpbin.org/post`（实测返回 `Access-Control-Allow-Origin: https://skills.tiantianfunds.com`，CORS 通过）；
3. `POST /openapi/cli-login/session/detail` 轮询到 `status=approved`；
4. 用我方设备私钥签名 `POST /openapi/cli-login/session/token`（`{session_id, device_code}`）→ **200**，返回 `access_token`、**`refresh_token`**、`expires_in=2592000`、`scope=skill.invoke`、`account_summary`（脱敏）；
5. 服务端直接调 `POST /openapi/skill/invoke`：`Authorization: Bearer <access_token>` + `X-TTSkill-Env: prod` + 设备签名头（`X-Session-Id/X-Timestamp/X-Nonce/X-Body-SHA256/X-Signature`，签名原文 `METHOD\nsignPath\nsha256(body)\ntimestamp\nnonce\nsession_id`，`signPath` 去掉 `/ai-smart-skill-service` 前缀）→ **200**，`ACCOUNT_HOLDING/holding_total` 返回真实数据（total 7131.13）。

- 结论：**纯服务端 SaaS 登录与取数可行（方案 A 成立）**，不依赖用户本机 CLI 与 127.0.0.1 回调；
- 关键约束：① 扫码必须用天天基金 App（桌面浏览器打开授权页无登录态且无 fundH5 桥，报 `user_not_logged_in`）；② 登录会话 10 分钟有效，需在前端展示二维码并提示时效；③ 服务端必须按 `(user, connector)` 生成并加密保存 device key，`session_id` + `access_token` + `device key` 绑定同一用户；
- 待验：`refresh_token` 的刷新接口/有效期（CLI 无自动刷新逻辑）；`session/detail`、`session/start`、`skill/invoke` 哪些计入每日配额。

### 2.4 服务端自建登录客户端的可行性

如果 §2.3 的外部回调实测通过，FundMate 后端可以按上述协议自行完成扫码登录：

1. 按 `(user_id, connector_id)` 生成并加密保存 device key（Ed25519）；
2. 构造 `callback_url = https://<saas>/api/connectors/ttfund/login/callback?state=...` 与登录链接，前端展示二维码/跳转按钮；
3. 用户扫码批准后，ttfund 页面跨域 POST 到我们的 HTTPS 回调端点（返回 CORS 头、校验 `state`）；
4. 后端用 device key 签名调用 `session/token` 换 `access_token`，与 `session_id` 一起加密存入统一凭据表；
5. 后续取数直接服务端签名调用 `skill/invoke`，不依赖本地 CLI / 本地回调。

若浏览器侧跨域被拦截或上游有隐藏校验，退路是本机 bridge（本机助手转发回调），而非纯 SaaS。

### 2.5 对旧文档结论的修订

`mcp-connection-management.md` §1.2–1.3 基于官方文档原文写「Fund Mate 不能绕过 CLI 直接持有
天天基金的 token，也不应该替用户管理它」「登录态不存库」。P0 实测表明：

- 放宽为：**协议可服务端实现，token 应进统一凭据存储（加密）**；
- 原版 CLI 的桌面定位（OS 密钥链、本地 127.0.0.1 回调）使其无法直接当 SaaS 后端，但它作为本机执行器/兜底仍可用；
- 具体实现方式在 P0 外部回调实测后定稿。

## 3. 目标架构

### 3.1 连接与认证三层

| 层 | 职责 | 内容 |
|---|---|---|
| 连接定义（connector） | 上游是谁、支持哪些认证/动作 | `tzzb`、`ttfund`、`yingmi`... |
| 认证方式（auth kind） | 怎么完成登录、怎么续期 | `oauth2`、`static_token`、`qr_login`（设备码/扫码） |
| 凭据实例（credential） | 某用户在某连接上的加密凭据 + 状态 | access token、device key、refresh token、expires_at、status |

- 统一凭据服务与表：将 `user_mcp_credentials` 泛化为 `user_connector_credentials`（新增
  `connector_id` / `auth_kind` / `upstream_account` 等，按 `(user_id, connector_id, upstream_account)` 唯一），
  OAuth token 与扫码登录 token 共用加密与状态管理，按 `auth_kind` 走不同刷新/重登策略；
- 每次讨论/接入新来源时，不允许再起第三套凭据表；
- 连接状态统一枚举：`connected / needs_login / expired / not_installed / error`，前端按 `auth_kind` 渲染交互。

### 3.2 Skill 接入通用层

- 新增通用 Skill 执行器（服务端签名直调 HTTP 协议；本机 CLI 模式作为适配器）；
- `connector` 目录只登记需要用的包与动作（如 `ACCOUNT_HOLDING`、`TRADE_QUERY`），不暴露 40+ 包；
- 新接入一个 Skill 只加配置/目录条目与字段映射，不写新的登录流程。

### 3.3 解析与导入统一策略

拆成三段，找出可共享与必须分叉的边界：

| 段 | 职责 | 规划 |
|---|---|---|
| decoder | 原始 payload → 标准行 | 按来源实现（Excel/JSON/MCP row） |
| mapper | `opName → BusinessType`、单位、币种/市场、拆行折叠 | 共享规则 + 来源覆盖钩子（先出同花顺股票 / 投资账本 / 天天基金 / Excel 对照表再定） |
| dedupe + commit | 指纹公式、幂等键、落库、错误行原始数据 | **先统一**（修 142 派息重复、同形行折叠口径、港股币种口径） |

- `PARSER_REGISTRY` 入参从 `bytes` 泛化为 `bytes | dict`，将 `mcp_flow` 映射注册为解析器；
- 沿用既有业务日/归属日口径（`today_shanghai()`、`dates.txn_day()`），不得新写副本；
- 错误行必须携带上游原始字段（`raw`），用户可查看原因与数据，并能补录。

### 3.4 导入页 UI 统一

- 共享壳与组件：`ImportWizard`（选择来源 → 预览 → 确认 → 结果）+ 共享 `PreviewTable` / `Toolbar` / `Button` / `StatusTag`；
- 按钮只允许两档高度（行动区 40px / 工具条 32px），同排同高，禁止页面级自造按钮样式与混用 `el-button size`；
- 字号只允许语义 token（标题/正文/小字/标签），禁止 `em` 与裸 px；错误行 popover 内含原因 + 上游原始数据；
- 增加机器守卫：按钮同高、同一父容器 size 一致、字阶越级、禁止组件内覆盖控件高度/字号；关键页面加几何断言。

## 4. 分期计划与验收判据

| 阶段 | 内容 | 完成判据 |
|---|---|---|
| **P0 Spike（当前）** | 本机跑通 `ttskill status/login/install/invoke`，抽样 `ACCOUNT_HOLDING` 与 `TRADE_QUERY`；实测外部 HTTPS 回调（CORS）与 token 有效期 | 记录真实返回样本与字段缺口、回调是否可行、token 过期时间；本文档更新实测结论 |
| **P1 连接与凭据层** | 泛化凭据表/服务与连接状态；实现 `qr_login` 认证方式（服务端生成登录链接/二维码 + 回调端点 + 换 token + 加密存）；前端连接页支持扫码卡片与状态轮询 | 不同用户登录态隔离；未登录时取数返回「需扫码登录」而非 500；OAuth 既有流程不受影响 |
| **P2 天天基金取数与解析** | 注册 `ttfund` connector；实现持仓与流水取数；解析器（decoder+mapper）落库前预览可查 | 样本全量映射无丢行；未知行带原始数据；重复导入幂等；导入后可对账 |
| **P3 解析契约统一** | 泛化 parser 入参；`mcp_flow` 接入 registry；统一指纹/幂等键；修复 142 派息重复、同形行折叠、港股币种口径 | 现有 52+39 用例全绿或按新契约更新；重复导入零新增；对账差异归零或可解释 |
| **P4 导入前端合并** | 两套导入页共用组件与样式 token；错误行原始数据展示与补录入口；按钮/字阶守卫进 CI | 两套页面共享组件；a11y/几何/守卫通过；截图目视一致 |

## 5. 未决问题

- `callback_url` 在已登录态/App 扫码下已验证通过；仍需处理 CORS 预检与回调端点幂等（`session` 只消费一次）；
- token 有效期 30 天，返回 `refresh_token`：刷新端点、是否轮转、过期前提醒 vs 失效后重登体验待确认；
- `TRADE_QUERY` 参数契约与历史跨度（`dateType` 枚举、分页、`trade_detail` 入参）及是否能拿到全历史确认份额/金额；
- 多用户同出口 IP 调上游接口的限流/封禁风险；
- `user_mcp_credentials` → 统一表改名的迁移窗口与兼容；
- 期初建仓是否改走持仓快照通道（`upsert_from_holding`）还是保留流水 + 互斥硬闸；
- 天天基金接入的业务包范围（建议先 2~3 个：`ACCOUNT_HOLDING`、`TRADE_QUERY`，自选按需加 `TTFUND_FAVOR_ZX`）；
- 调用配额（300 次/天，会员 500 次/天）的计数口径（哪些接口计次）、超限返回码、以及缓存/增量同步的预算模型。

## 6. 与既有文档的关系

- 本文取代/修订 `docs/dev/mcp-connection-management.md` 中关于 ttskill 凭据归属的结论；
- 导入/认证 API 约定沿用 `docs/dev/mcp-integration.md`、`docs/spec/integrations-plan.md`；
- 前端规范沿用 `frontend/design.md`（本文 §3.4 的按钮/字阶规则应回写进该文档并配守卫）。

## 7. 变更记录

- **2026-12-15**：初稿。记录 P0 协议分析结论（回调 URL 不限 localhost、服务端可自建登录客户端待真机验证）；统一三层连接/认证/凭据模型与分期计划；列出已知差异根因（142 派息重复、同形行折叠、美团港股币种）。
- **2026-12-15（续）**：补本机真机扫码与业务包抽样（§2.3b）：token 30 天无 refresh；`ACCOUNT_HOLDING` 仅市值/收益缺份额成本；`TRADE_QUERY` 列表字段为展示态字符串、参数契约待确认。
- **2026-12-15（续 2）**：记录授权页「请先登录后再确认授权」根因（需 App 内登录态/桌面浏览器无 fundH5 桥，与设备名无关）；补 43 个业务包与自选（`TTFUND_FAVOR_ZX`）能力、每日 300/500 次调用配额对缓存与预算模型的约束。
- **2026-12-15（续 3）**：**服务端全链路实测通过**（§2.3d）：自生成设备密钥 + App 扫码确认 + 外部 HTTPS 回调（CORS 通过）+ 签名换 token（含 `refresh_token`）+ 服务端直接 `skill/invoke` 成功，确认纯 SaaS 可行；待验 refresh 接口与配额计数口径。PR #3669。
