---
title: 连接器、认证与导入体系统一设计
---

# 连接器、认证与导入体系统一设计

> 状态：**持续更新中的设计文档**（2026-12-15 起）。本文是
> [`mcp-connection-management.md`](./mcp-connection-management.md) 的续篇与修订，
> 收拢「统一认证 / Skill 接入 / 解析导入 / 导入页 UI」的讨论结论。
> 每次讨论有结论变化，直接改本文并在 §7 记一笔。

## 0. 一句话结论

**认证方式、连接实例、凭据存储三者拆开；连接器用 Ports & Adapters（`ConnectorAdapter` + 声明式 `ConnectorCapability`）承接多源接入；Skill 只是连接器的一种认证/取数方式，不是独立体系；解析导入复用现有策略模式；导入页共用一套组件与尺寸/字阶规范。**
服务端可以为用户各自完成扫码登录并加密持有凭据，ttskill 原版 CLI 只是桌面端参考实现，不是唯一形态。

接入范围口径（2026-12-15 用户定调）：
- **只读能力不写死**：43 个业务包全部登记为能力声明，按 `tier` 排期（`core`/`optional` 第一期启用，其余只读档位后期按价值分位接入）；写操作（真实交易执行 / 下单 / 撤单）不做接入，由 `read_only` 门禁硬拦；
- **专属 / 特殊数据可直接使用**，不必等齐全部能力；
- 与盈米 / 万得重复的公共数据作**远期评估项**（数据价值与质量对照后再决定自建还是复用）；
- 投顾详情当前无可用取得路径，**先搁置**；已有全历史交易流水后，持仓对账以流水推导为主，账户持仓市值/收益用于对账校验。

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

- `user_mcp_credentials.auth_type` 已扩展为 `oauth2` / `static_token` / `cli_login`（P1 落地），
  凭据表继续作为唯一加密存储（未另起第三套表）；`mcp_providers.auth_types` 白名单同步加入 `cli_login`；
- 新增 `connector_login_sessions`（扫码会话：设备公钥/加密设备私钥、`device_code`、过期时间、归属用户）
  与 `connector_trade_cache`（上游详情缓存：唯一键 `(provider, trade_id)`，负缓存 TTL 6h）；
- 应用市场目录 `ttfund` 条目不再手写：由连接器注册表 + 已启用能力声明派生（见 §2.6 / §3.2）；
- 对 `mcp-connection-management.md` 旧结论的修订见 §2.5。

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

### 2.3e 全量 43 包评估与交易流水实测：能拿到流水，有条件接入（2026-12-15 晚）

**认证口径**：`GET /openapi/skill/docs` 返回 43 个业务包的完整 `SKILL.md`（无需本机安装，同一 access_token 可读）。
42 个包为「CLI 扫码登录，不需要 API Key」，仅 `TTFUND_DATA_VISUALIZATION` 为 `TTFUND_APIKEY`。
即**公共投研类包同样绑定用户登录态**：已用同一 token 调 `TTFUND_NAV_INFO` 返回真实净值数据，说明不能把它当免登录公共行情 API。

**请求形状（每包不同，P2 需按包适配）**：
- `TRADE_QUERY` / `ACCOUNT_PROFIT` 等账户包参数须放嵌套 `body` 对象：
  `{"skill_id":"TRADE_QUERY","_skill_version":"1.1.0","action":"trade_list","body":{...}}`；
  平铺 `tradeType` 或点号键 `body.tradeType` 会被静默忽略并回退默认值（近 30 天 8 条）——此前「参数不生效」的根因。
- 公共包如 `TTFUND_NAV_INFO` 用平铺字段（`{"fund_id":"001414","range":"n"}`）；
  `TTFUND_FAVOR_ZX` 用顶层对象 `zx_query`/`zx_add`/`zx_del`/`zx_groups`/`tg_query`。

**交易流水实测（`TRADE_QUERY`）**：
- `action=trade_list` 参数：`tradeType=all|fund|tg|hqb`、`dateType=7`（自定义区间）配 `startDate`/`endDate`（`yyyy-MM-dd`）、
  `pageSize=500`（BFF 自动分页汇总，单次最多返回 500 条；超过需按日期分段）、`busType/statu/account` 可选。
- **全历史可得**：`body={tradeType:"all",dateType:"7",startDate:"2019-01-01",endDate:"2026-12-15",pageSize:500}`
  → 446 条，时间跨度 **2022-08-04 08:29:10 ~ 2026-12-15 10:00:47**（账户首笔至今）：
  `fund` 164 条、`hqb` 85 条、`tg` 197 条。
- `action=trade_detail`（`body={tradeType,tradeId,fundCode?,workDay?}`）：
  - `fund`/`hqb` 抽样 15/15 成功，返回结构化字段：
    `confirmStatus/confirmed/applyAmount/confirmAmount/confirmVol/nav/confirmDate/charge/convertDetail/dividendLines`
    （金额单位元、份额单位份；例：`活期宝转入基金` 001414 → confirmAmount `3,919.95`、confirmVol `3,440.97`、nav `1.1392`、confirmDate `2026-06-17`、charge `0.00`）。
  - 转换单带 `convertDetail`（`redeemApplyVol/redeemConfirmAmount/redeemCharge/subscribeApplyAmount/subscribeConfirmVol/subscribeCharge`），可拆转出/转入两腿。
  - `hqb` 每日分红（`businessCode=743`）**必须带 `workDay`（= tradeTime 日期）**，否则 `firstError=网络不给力，请稍后重试`；
    详情 `dividendLines[]` 按子基金给 `fundCode/confirmVol/tradeTime`。
  - `tg` 投顾详情大面失败：抽样 12/12 失败；按类型抽测「投顾分红」94 条、「投顾调仓」12 条全失败
    （`未找到对应交易记录` / `投顾详情接口返回失败`），「投顾费收取」仅少数近期记录成功且无 `confirmVol/nav/confirmDate`；
    列表只有展示态字符串。**投顾无法从流水还原份额/成本。**
- 业务类型：列表出现 24 种 `businessType/businessCode`：普通基金（`22` 列表文案「活期宝转入基金」、详情 `businessType=买入`；
  `815/8151/830/831/832/143/142/24` 等转换/卖出/分红/强赎）、投顾（`8T0/8T1/8T3/8T5/8T21/7T3`）、
  活期宝（`743/704/802/801/831/832`）、活动发放（`861`，82 条 0.88 元级）。映射必须结合详情 `businessType` 与 `convertDetail`，
  不能只靠列表中文文案。

**持仓与可同步边界**：
- `ACCOUNT_HOLDING/holding_total`：total `7130.98` = fund `5983.50` + tg `1147.15` + hqb `0.33`；
  `holding_list` 10 条仅 `fundName/fundCode/assetValue/holdProfit/holdProfitRate/constantProfit/dailyProfit/ptype`，
  **无份额、成本、确认日、净值** → 只能对账/展示，不能直接建仓。
- 重建持仓必须全量流水 replay：`fund+hqb` 共 249 条（56% 交易、83% 资产）有结构化详情，可还原；
  `tg` 197 条（44% 交易、16% 资产）详情缺失，一期不支持流水级同步（只可按市值快照展示或显式排除，不得伪造交易）。
- 全历史自 2022-08-04 起（首两笔为 tg 银行卡支付转入，fund 首笔为活动发放 0.88 份）；P2 初始化须用
  `holding_total`/`holding_list` 与流水推导持仓做市值对账，验证期初无遗漏。

**配额约束**：一次初始全量同步 ≈ 1 次 `trade_list` + 249 次 `trade_detail` ≈ 250 次，逼近单用户 300 次/天上限
（会员 500 次）；必须本地缓存 + 增量拉取（只拉新增交易/详情）+ 分批续拉，公共投研调用不能与初始化同日耗尽预算。

**全量业务包清单与介入建议（43 包，7 组）**：

| 组 | skill_id | 能力 | 建议 |
|---|---|---|---|
| 我的账户 | `ACCOUNT_HOLDING` | 总资产分项 + 各资产类持仓市值/收益 | **接入**（对账/展示） |
| 我的账户 | `TRADE_QUERY` | 基金/投顾/活期宝交易列表、详情、银行卡、到账日历 | **接入**（流水主数据源，限定 fund+hqb） |
| 我的账户 | `TTFUND_FAVOR_ZX` | 自选基金/投顾查询、分组、增删 | **按需接入**（只读 `zx_query`，已实测可用；写操作不做） |
| 我的账户 | `ACCOUNT_PROFIT` | 区间总收益、单基金收益、贡献、日/月/年收益 | 暂缓（period 枚举未明，账本收益自算） |
| 我的账户 | `SUBACCOUNT` | 组合简表/持仓/收益表现/走势对比 | 暂缓（组合概念与账本重叠） |
| 我的账户 | `TTFUND_PORTFOLIO_ANALYSIS` | 组合 IRR、资产配置、牛熊表现分析 | 暂缓（与自有分析重叠） |
| 我的交易 | `RATION_PLAN` | 定投计划查询/交易结果 | 可选（提醒类，非同步必需） |
| 我的交易 | `CONDITION_ORDER` | 条件单查询/触发结果 | 可选（提醒类） |
| 我的交易 | `FUND_TRADE_ENTRY` / `TTFUND_AI_FUND_TRADE` / `FUND_CONDITIONAL_TRADE_ENTRY` / `FUND_FIXED_INVEST_ENTRY` / `BANK_GOLD_TRADE_ENTRY` | 真实下单/撤单/定投/条件单/黄金交易 | **不接入**（只读记账，不代交易） |
| 资产配置 | `TTFUND_SIM_TRADE` | 模拟组合买卖/收益/记录 | **不接入** |
| 资产配置 | `TTFUND_GROUP_BACKTEST` | 组合回测管理/收益走势/相关性 | 暂缓 |
| 详情诊断 | `TTFUND_BASE_INFOS` / `TTFUND_NAV_INFO` / `TTFUND_HOLDING_INFO` / `TTFUND_MANAGER_INFO` / `TTFUND_STRATEGY_INFO` / `TTFUND_PREMIUM_FINANCE` | 基金资料/净值/重仓/经理/投顾策略/高端理财 | 公共数据：不作为核心依赖；已登录后可按需挑 3~5 个给 agent（缓存+预算） |
| 选基工具 | `TTFUND_SEARCH` / `TTFUND_CONDITION_SELECT` / `TTFUND_EVENT_SELECT` / `TTFUND_THEME_SELECT` / `TTFUND_SIMILAR_FUND_SELECT` / `TTFUND_HUOQIBAO_LIST` | 搜索/条件选基/事件选基/主题选基/相似选基/活期宝池 | 同上；条件选基/搜索价值较高 |
| 行情观点 | `TTFUND_VALUATION_MAP` / `TTFUND_INDEX_INFO` / `TTFUND_INDEX_FUND_SELECTION` / `TTFUND_MACRO_DATA` / `TTFUND_STOCK_PRICE_QUERY` / `TTFUND_BOND_MARKET` / `TTFUND_GOLD_INFO` / `TTFUND_THEME_INFO` / `TTFUND_RESEARCH_VIEW` / `TTFUND_RESEARCH_SEARCH` / `TTFUND_DIVIDEND_TEMPERATURE` / `TTFUND_MARKET_OPPORTUNITY_SCANNER` / `TTFUND_CHIP_INDEX_QUOTE` / `TTFUND_NONFERROUS_INDEX_QUOTE` / `TTFUND_INNOVATIVE_PHARMA` | 估值地图/指数/宏观/股价/债市/黄金/主题/研报观点/新闻/红利温度/机会扫描/板块分析 | 公共数据：与 Wind/盈米重叠；按需挂 agent，不独立接入 |
| 其他 | `TTFUND_DATA_VISUALIZATION` | 查询结果渲染本地 HTML+JSON 报告（唯一 API Key 包） | 不接入（UI 由 FundMate 自绘） |

**结论**：
1. **有必要介入，但走「只读账户连接器」窄口**：核心价值是 `TRADE_QUERY` 全历史流水（含结构化确认份额/净值/日期/费用/转换明细），
   可支撑账户同步与账本重建；`ACCOUNT_HOLDING` 做对账；自选读接口可做导入。
2. **不做全账户承诺**：投顾 tg 详情接口不可用，一期显式排除；交易执行、模拟盘、回测、公共投研都不纳入连接器目录。
3. **公共投研不做独立立项**：42/43 包都要用户扫码登录、300 次/天配额、与既有数据源重叠；仅当账户连接已上线后，
   再按 agent 场景挑少量包，走缓存与每日预算，不进入核心数据链路。
4. 该结论推翻「天天基金只适合市值对照」的暂定判断（§2.3b）：**流水层面足以做同步，只是投顾覆盖不了**。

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

### 2.6 落地结果（P1 / P2 / 前端，2026-12-15）

**43 包评估结论**（2026-12-15 `GET /openapi/skill/docs` + 分组目录实测）：
- 账户类 6 个、交易类 4 个、资产配置 2 个、诊断 6 个、选基 6 个、行情观点 15 个；
- 42 包为 CLI 扫码登录态，仅 `TTFUND_DATA_VISUALIZATION` 为 API Key 包；公共包也绑定用户登录态；
- 价值分层：`core` = `ACCOUNT_HOLDING` / `TRADE_QUERY`；`optional` = `TTFUND_FAVOR_ZX`；
  其余只读包全部登记为 `evaluation`（公共投研观察池，远期评估是否与盈米/万得重复、数据质量如何）；
  写操作（`TTFUND_AI_FUND_TRADE` / 各交易入口）`excluded` 且 `read_only=False`，门禁 `assert_read_only` 拒绝。
- 投顾详情（`TTFUND_STRATEGY_INFO` 等）实测取不到预期字段，先搁置不投入。

**服务端扫码登录（`cli_login`）**：
- 协议：后端生成 Ed25519 设备密钥 → `session/start` 传外部 `callback_url` → App 扫码确认 →
  服务端轮询 `session/detail` → `session/token` 设备签名换 `access_token/refresh_token`
  （`expires_in≈2592000`，30 天）→ 加密落 `user_mcp_credentials`（`extra` 存设备私钥、`session_id`、账号摘要）；
- 回调端点 `POST/OPTIONS /api/mcp/connectors/cli-callback/` 免登录 CORS 应答（仅回执，不落数据）；
- 设备私钥绝不下发前端；`start_login` / `poll_login` 响应已脱敏；
- 真实浏览器跨域回调与真机扫码已完成端到端验证（初版 P0 本地 CLI 扫码 + 服务端自建会话链路）。

**交易流水（`TRADE_QUERY`）实测与取数层**：
- `trade_list` 参数：`tradeType=all|fund|tg|hqb`、`dateType=7` + `startDate/endDate`（`yyyy-MM-dd`）、
  `pageSize=500`（BFF 自动分页，单次最多 500，超出按日期二分）；
- 全历史 446 条（2022-08-04 ~ 2026-12-15：fund 164 / hqb 85 / tg 197），列表行含
  `tradeId/tradeType/fundCode/fundName/businessCode/applyCount/confirmCount/statusText/tradeTime`；
- `trade_detail`：`body={tradeType, tradeId, workDay?(hqb 必传)}`，返回
  `applyAmount/confirmAmount/confirmVol/nav/confirmDate/charge/convertDetail/dividendLines` 等；
  - 超级转换 `convertDetail` 同时有赎回腿与申购腿（拆两腿入账，转出/转入基金各自 symbol）；
  - `hqb 743` 每日分红 `dividendLines[]` 逐子基金生成再投行（nav 恒 1、amount = qty × 1）；
  - `tg` 详情不可用、`hqb` 非 743 详情返回上游「网络不给力」（统一记 unsupported / 跳过，不刷错误行）；
  - 失败申请（`confirmed=false` / `confirmStatus=failed`）跳过并计数，不生成可导入行。
- 配额 300 次/天（会员 500），全量 ≈ 1 次列表 + 最多 ~250 次详情 ⇒ 必须缓存：
  `connector_trade_cache` 按 `(provider, trade_id)` 永久缓存成功详情、失败负缓存 6h；
  单批新拉上限 `DETAIL_BATCH_LIMIT=120`、并发 `DETAIL_FETCH_WORKERS=4`、`pending` 续拉。

**流水映射与落库（`connector_flow.py`）**：
- 业务码映射：22/39/830/831→BUY、24/142/8151/832→SELL、143→DIVIDEND_REINVEST、861→DEPOSIT；
  转换拆两腿；未登记业务码进 `unsupported` 计数（不静默丢）；
- 指纹 `md5(provider|tradeId|腿标识)`；错误行携带 `raw` 上游原始字段（供前端 popover 展示）；
- 落库复用 `commit_import_rows`（`source=tiantian_fund`，强制来源、拒绝 opening 行与重复指纹、
  校验账本归属、幂等由 `(ledger_id, import_hash)` 唯一约束兜底）；
- 预览 / 落库 API：`POST /api/mcp/connections/<provider>/flows/preview/` 与 `/flows/commit/` 对连接器分派；
  账户发现 `POST /connections/<provider>/accounts/` 返回单一 `connector` 组；
- 普通卖出导入的 `source` 透传缺口已修（`position_sell_import.process_sell_or_withdraw_import`）。

**前端连接页**：
- `McpConnection.auth_type` 支持 `cli_login`；卡片刻度按认证方式出「扫码登录 / 重新扫码」；
- 新增扫码弹窗（`CliLoginDialog.vue`）：展示本地生成二维码（`qrcode-generator`，授权 URL 不发第三方）、
  `mm:ss` 倒计时、按 `interval` 轮询、网络抖动继续轮询、关闭/卸载停表、成功回调刷新连接列表；
- 卡片目录由 `provider_catalog` 派生 `ttfund`（`auth_types=['cli_login']`，`supports_sync=True` 暴露「去对账」）。

**连接器能力执行层与对账闭环（第一步，2026-12-15 夜）**：
- 能力执行层 `services/connectors/actions.py`：`@register_action(provider, capability)` 注册「能力 → 只读取数实现」，
  `run_action(provider, capability, user_id)` 统一过 `assert_read_only` 门禁（写操作/未启用 → `ConnectorError('forbidden')`）；
  产出契约 `HoldingSnapshot(provider, capability, summary, items, payload, reasons, family='connector', compare_dimension='market_value')`；
- 统一账户发现 `connectors/accounts.py` 返回 `connector` 组，补齐 `sync_flow.ACCOUNT_GROUPS['connector']` 与
  `account_link.AUTHORITY_BY_GROUP['connector']='upstream'`（修复用户关联系统内账号 422：此前该组不在白名单导致 `BindError`）；
  `fetch_accounts` 改遍历 `MCP_ACCOUNT_GROUPS`，不把 `connector` 组当 MCP 五组之一；
- `ttfund` 持仓归一化 `ttfund_holdings.build_holding_snapshot`：`holding_total` 取总资产/分项，`holding_list` 逐条换算
  （`--`/无数字 → `None`），无代码条目丢弃并计数，缺总资产/明细为空写 `reasons`；`quantity/costPrice/currentPrice` 上游无值留 `None`；
- 对账引擎泛化：`reconcile_rows(..., mode='market_value')` 新增 `market_value_diff` 状态（容差 `max(0.01, base×1%)`，任一侧缺市值即不一致），
  `_code_key` 保留非数字代码（`XCOVSEX` / `hqb`）匹配；`run_reconcile` / `validate_sync_request` 对连接器分派到
  `services/mcp/connector_reconcile.py`（绑定 → `run_action(ACCOUNT_HOLDING)` → 本地持仓对比 → 审计写入 `family='connector'`）；
  上游取数失败写 `error` 审计并上抛可读文案，`sync_task` 增 `ConnectorError` 终态；
- `sync_capabilities._connector_capabilities` 按已启用能力映射 `SYNC_KINDS`（`position/statement→ACCOUNT_HOLDING`、`flows→TRADE_QUERY`），
  目录 `supports_sync` 由 `capability_available(provider, HOLDING_CAPABILITY)` 派生；
- 前端对账页：`compare_dimension?: 'quantity' | 'market_value'`，新增「市值不一致」分组与文案（上游仅市值 `市值 ¥x`、本地追加 `· 市值 ¥x`、差值 `差 ±¥x`）；
- 此步明确：连接器期初建仓仍拒绝 `opening` 行（统一流水口径，见 §5），持仓仅用于对账校验不直接落库。

## 3. 目标架构

### 3.1 连接与认证三层（已落地）

| 层 | 职责 | 落点 |
|---|---|---|
| 连接定义（connector） | 上游是谁、支持哪些认证/动作 | `services/connectors/base.py` 的 `ConnectorAdapter` + `@register_connector`（`registry.py`）；`ttfund.py` 为第一家 |
| 认证方式（auth kind） | 怎么完成登录、怎么续期 | `cli_login`（扫码设备密钥，`connector_views.py` + `login_sessions.py`）/ `oauth2` / `static_token` |
| 凭据实例（credential） | 某用户在某连接上的加密凭据 + 状态 | 复用 `user_mcp_credentials`（`auth_type='cli_login'`，`extra` 存设备私钥/session/账号摘要）——不另起第三套表 |

- 能力声明集中在 `capabilities.py`：`ConnectorCapability(key,label,summary,read_only,tier,skill_id,skill_version,group,tag)`；
  `enabled = read_only and tier in ('core','optional')`。只读能力不写死、不搞封闭枚举，后续调 tier 即可开放；
- 应用市场目录 `provider_catalog.PROVIDER_CATALOG` 只保留非连接器静态条目；连接器条目由 `_connector_entries()`
  从注册表 + 已启用能力派生（写操作/未启用档位不进动作面）；
- 连接状态统一枚举沿用 `connectionState`，前端按 `auth_kind` 渲染交互（浏览器弹窗 / 扫码弹窗 / API Key 表单）；
- 登录会话与业务凭据分表：`connector_login_sessions` 独立短事务，避免长流程占写锁；`trade_cache` 缓存读失败不阻断主链路，
  `ConnectorAuthError` 必须上抛不被当单笔错误吞掉。

### 3.2 Skill 接入通用层（已落地 P1/P2）

- 协议层 `ttskill.py`：设备签名头（`X-Session-Id/X-Timestamp/X-Nonce/X-Body-SHA256/X-Signature`），
  `session_start/session_detail/exchange_token/invoke_skill` 收口在一处；
- 取数层 `ttfund_data.py`：`trade_list` 二分分页、详情 batch+并发+缓存/负缓存、`holding_total/holding_list`；
- 映射层 `importer/connector_flow.py`：声明式业务码映射（`_CODE_OPERATION`）、转换拆腿、hqb 分红子行，
  预览复用 `assign_hashes`/`mark_duplicates`，落库复用 `commit_import_rows`；
- 新接入一家只读连接器 = 新建 `ConnectorAdapter` 子类（`provider/auth_kind/name/description/icon_key/capabilities` +
  `start_login/poll_login/verify`）+ 注册能力声明，目录/前端入口自动跟随，不写新登录协议。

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

| 阶段 | 内容 | 状态 / 判据 |
|---|---|---|
| **P0 Spike** | 本机跑通 `ttskill status/login/invoke`，抽样 `ACCOUNT_HOLDING` / `TRADE_QUERY`；实测外部 HTTPS 回调（CORS）与 token 有效期 | ✅ 已完成；结论见 §2 / §2.6 |
| **P1 连接与凭据层（含前端扫码）** | `cli_login` 凭据扩展、会话表、扫码 API、应用市场目录派生、前端扫码弹窗与轮询 | ✅ 已完成（提交 `ce366616c` + 前端本轮）：多用户隔离、未登录返回可读文案、OAuth 既有流程不受影响；后端 391 passed / 前端 157 passed / 守卫全绿 |
| **P2 天天基金取数与解析** | `ttfund` 适配器、能力声明 tier、流水全历史取数、详情缓存/批次并发、映射预览与落库、账户发现 | ✅ 已完成（提交 `5fb95800b`）：全映射无静默丢行；未知/不可用带原始数据或计数；提交幂等；来源强制 `tiantian_fund` |
| **P2.5 连接器对账闭环** | 能力执行层（`connectors/actions.py`）、`ttfund` 持仓归一化、`market_value` 对账口径与审计、`connector` 组绑定修复、目录 `supports_sync=True` | ✅ 已完成：`run_reconcile` 对连接器分派并可产出「匹配/市值不一致/仅上游/仅本地」；上游异常写 error 审计；对账页可展示市值口径 |
| **P3 解析契约统一** | 统一行原语/预览收尾/提交闸门（`importer/flow_pipeline.py`）；判重键归一（`dup_type_key`）修复 142 派息重复；同形折叠改标注可见；港股 market/currency 按符号推导 + 存量迁移 | ✅ 已完成（2026-12-15）：`mcp_flow` 780→673 / `connector_flow` 715→642，行原语与收尾单实现；826 passed；「泛化 parser 入参 / mcp_flow 接入 registry」**降级不并入**——两套指纹契约刻意分离（内容指纹 vs 交易号），强行参数化造上帝模块，见 `connector_flow` docstring |
| **P4 导入前端合并** | 两套导入页共用组件与样式 token；错误行原始数据展示与补录入口；按钮/字阶守卫进 CI | 第一步已落地（2026-12-16，`import-ui-unification.md`）：共享 `ImportStatusTag`（mcp-import 三态换用）、错误行补录出口（复制 TSV + 跳手动记账）、`guard_import_ui` 基线守卫进 CI（small 档 84 处 / em 3 处 / el-button 高度覆盖 1 处零增长）；待做：import/ 页状态列收敛到同一组件、small 档清理、按钮同排混用检测 |

**下一阶段接入项（按价值排序）**：
1. ~~连接器对账入口~~（已完成，见 §2.6 / P2.5）；后续串起「对账 → 流水预览 → 落库」整链路（`flows/preview` → `commit` 已就绪）；
2. `TTFUND_FAVOR_ZX`（optional）只读自选查询端点接入；
3. `refresh_token` 轮转 / 刷新端点验证（30 天有效期到期前体验）；
4. 公共数据远期评估项：与盈米 / 万得重复的投研、行情、宏观包逐包做数据价值/质量对照，再决定是否接入；
5. 投顾详情：保持搁置，无可用取得路径前不投入。

## 5. 未决问题

- 多用户同出口 IP 调上游接口的限流/封禁风险与配额治理（当前 300 次/天，缓存 + 批次上限已缓解）；
- `refresh_token` 上游是否支持刷新端点 / 轮转，过期前提醒策略（到期前提醒 vs 失效后引导重扫）；`session/token` 已实测返回 `refresh_token`（§2.3d），刷新端点与是否轮转待验；
- 连接器对账已落 `market_value` 口径（上游无份额/成本，本地市值 = 持仓数量 × 最新价）；差异原因归因（缺行情 / 成本口径）与对账页「一键去导流水」引导待定；
- `user_mcp_credentials` 是否改名 / 拆连接器语义表（当前复用，迁移窗口另议）；
- 期初建仓是否改走持仓快照通道（`upsert_from_holding`）还是保留流水 + 互斥硬闸（当前连接器预览拒绝 opening 行）；
- 公共数据（盈米/万得重复项）价值与质量评估标准；
- 投顾详情是否有其他合规取得路径；
- **多币种汇率机制（技术债，2026-12-15 拍板）**：本卡只修「口径写错」（HK 持仓 → `CN_HK`/`HKD`，读侧 `EXCHANGE_RATES` 静态表 HKD 0.92 已可换算）；动态汇率源、历史汇率、按日估值换算与 #2139（多市场交易日历与时区）同属「非 CN_A 市场全链路」问题域，合并设计、单独排期；CRYPTO 计价口径未定（推导函数保守记 CNY），勿扩枚举；
- 调用配额（300 次/天，会员 500 次/天）的计数口径（`session/start`、`session/token`、`skill/invoke` 哪些计次）、超限返回码，以及缓存/增量同步的预算模型；
- 回调端点幂等（登录会话只能被消费一次）与 CORS 预检的边界细节；
- 天天基金接入的业务包范围：**已定**为只读三包 `ACCOUNT_HOLDING`/`TRADE_QUERY`/`TTFUND_FAVOR_ZX`（可选），不含交易执行/模拟盘/公共投研；`ACCOUNT_PROFIT` period 枚举与 `SUBACCOUNT` 组合口径未探明，暂不纳入（见 §2.3e 43 包评估）；
- `TRADE_QUERY`：嵌套 `body` 传参、`dateType=7` 全历史 446 条（2022-08-04 起）、`trade_detail` 对 fund/hqb 可用；投顾（tg）详情是否另有入参可修复（`serialNo`/`fundCode` 已试无效）、`活动发放`/份额调增调减等业务类型的账本映射口径、超过 500 条按日期分段策略、`trade_detail` 成功率与失败重试；
- 初始化全量约 250 次调用逼近单用户 300 次/天上限：分批续拉/缓存/增量同步的预算与退避策略。

## 6. 与既有文档的关系

- 本文取代/修订 `docs/dev/mcp-connection-management.md` 中关于 ttskill 凭据归属的结论；
- 导入/认证 API 约定沿用 `docs/dev/mcp-integration.md`、`docs/spec/integrations-plan.md`；
- 前端规范沿用 `frontend/design.md`（本文 §3.4 的按钮/字阶规则应回写进该文档并配守卫）。

## 7. 变更记录

- **2026-12-15**：初稿。记录 P0 协议分析结论（回调 URL 不限 localhost、服务端可自建登录客户端待真机验证）；统一三层连接/认证/凭据模型与分期计划；列出已知差异根因（142 派息重复、同形行折叠、美团港股币种）。
- **2026-12-15（续）**：补本机真机扫码与业务包抽样（§2.3b）：token 30 天无 refresh；`ACCOUNT_HOLDING` 仅市值/收益缺份额成本；`TRADE_QUERY` 列表字段为展示态字符串、参数契约待确认。
- **2026-12-15（续 2）**：记录授权页「请先登录后再确认授权」根因（需 App 内登录态/桌面浏览器无 fundH5 桥，与设备名无关）；补 43 个业务包与自选（`TTFUND_FAVOR_ZX`）能力、每日 300/500 次调用配额对缓存与预算模型的约束（§2.3c）。
- **2026-12-15（续 3）**：**服务端全链路实测通过**（§2.3d）：自生成设备密钥 + App 扫码确认 + 外部 HTTPS 回调（CORS 通过）+ 签名换 token（含 `refresh_token`）+ 服务端直接 `skill/invoke` 成功，确认纯 SaaS 可行；待验 refresh 接口与配额计数口径。PR #3669。
- **2026-12-15（续 4）**：**43 包全量评估 + 流水可得性实测**（§2.3e）：`GET /openapi/skill/docs|catalog` 拿全量文档（42/43 为 CLI 扫码、仅数据可视化为 API Key）；确认 `TRADE_QUERY` 嵌套 `body` 传参、全历史 446 条（2022-08-04 起：fund 164 / hqb 85 / tg 197）、`trade_detail` 对 fund/hqb 可给确认份额/净值/日期/费用/转换明细，tg 投顾详情大面失败。结论：**有必要介入，但只做只读账户连接器**（流水+市值对账+可选自选）；tg 显式排除；交易执行/模拟盘/公共投研不纳入；配额 250/300 次约束需缓存+增量+分批。PR #3669。
- **2026-12-15（夜间续）**：补 43 包全量评估与只读能力 tier 口径；记录 P1（连接器框架 + 服务端 `cli_login` 扫码认证 + 目录派生 + 前端扫码弹窗）与 P2（`ttfund` 取数/详情缓存/流水映射与落库/账户发现）落地结果；更新 §1.4 / §3 / §4 / §5：只读能力不写死按 tier 排期、写操作不接入、公共数据作远期评估、投顾详情搁置；明确连接器对账为下一阶段接入项。
- **2026-12-15（深夜）**：第一步落地（P2.5 连接器能力执行层与对账闭环）：`connectors/actions.py` 能力注册与只读门禁、`HoldingSnapshot` 契约、`ttfund_holdings` 归一化、`market_value` 对账口径与 `market_value_diff` 状态、`connector_reconcile` 编排与审计、`connector` 组绑定 422 修复（`ACCOUNT_GROUPS` + `AUTHORITY_BY_GROUP`）、目录 `supports_sync=True`、`sync_capabilities` 连接器分派、前端市值口径展示；更新 §4 状态与 §5 未决项。
- **2026-12-15（凌晨续）**：P3 落地：① `importer/flow_pipeline.py` 共享管道（行原语 `flow_row`/`fingerprint`/`iso_date`/`bad_flow_row`、预览收尾 `finalize_preview` 同序同口径、提交闸门 `prepare_commit` 收口账本归属/批内指纹/opening 空账本/history 闸/already_recorded/来源强制），`mcp_flow` 780→673、`connector_flow` 715→642；指纹**内容**策略与映射层留在两文件（契约刻意分离）；② 判重键归一 `mappings.dup_type_key`（`dividend_cash→dividend`、`tax→dividend_tax`；`dividend_reinvest` 不归一）修复 #142 派息重复，`flow_dedup` 与 `near_duplicate` 两链路共用（真库实证 dividend 459/dividend_cash 39/dividend_tax 205/tax 20 并存）；③ 同形折叠由静默删改**标注可见**（`is_duplicate` + `duplicate_reason`，保留 hash；默认不落库，勾选保留走 `:keep` 后缀，对齐 #3448「判据分不清只标注不拦」）；④ 港股口径：`core/markets.py` 新增 `market_currency`/`currency_for_market`（写入侧唯一入口），`orchestrator_parse`/`position_buy_command`/`position_recompute`/`dangling_ref_settle`/影子持仓全部收口推导（此前写死 `CN_A`/`CNY`，真库 HK03690 两行市值汇率失真），存量迁移 `migrations_positions_market.py`（HK 前缀 → `CN_HK`/`HKD`，幂等）；⑤ 汇率债登记 §5（关联 #2139，不扩本卡）。
- **2026-12-16**：P4 第一步落地（导入页 UI 统一，设计见 `docs/design/import-ui-unification.md`）：共享状态标签 `ImportStatusTag`（`import/components/`，mcp-import 三态换用，视觉单一真相源、业务映射留各页）；错误行补录出口（popover 内「复制原始数据」TSV + 「去手动记账补录」跳 `/investment/manual`，预填另开卡）；机器守卫 `guard_import_ui.py` 进 CI layout_guard job（`size="small"` 84 处 / em 字号 3 处 / el-button 高度覆盖 1 处，基线只减不增 + `--report` 回写，回归网 7 探针）。
