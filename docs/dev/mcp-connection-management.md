---
title: MCP 连接管理与用户凭据设计
---

# MCP 连接管理与用户凭据设计

> 状态：**设计待评审**（2026-11-27）。本文是 `mcp-integration.md` 的续篇，
> 补的是 S5 缺口（用户私有凭据）与「连接管理页面」的边界。
> 2026-12-15 起，连接/认证/Skill/导入的统一架构见
> [`unified-connectors-and-import.md`](./unified-connectors-and-import.md)；本文 §1.2–1.3
> 关于 ttskill 凭据归属的结论已按实测修订，以新文档为准。
> 适用对象：给 Fund Mate 接第三方数据服务（同花顺投资账本、天天基金等）的开发者。

## 0. 一句话结论

**传输层已经够了，缺的是凭据层。** `services/mcp/` 的 `transport.py` / `base.py` /
`registry.py` 已经把「怎么和 MCP 说话」做完了；同花顺接不进来的唯一硬阻塞是
`credentials.py:101` 对 `USER_PRIVATE` 直接抛 `McpUserTokenMissing('用户凭据表尚未接入（S5）')`。
做完 S5，OAuth 2.1 授权码、扫码登录、静态 API Key 三种方式共用同一张表、同一条解析路径。

## 1. 两条真实路径（实测，不是推测）

用户提到的两个服务看起来都是「浏览器/扫码拿授权」，但协议形态完全不同，
**不能共用一套授权编排**。

| 维度 | 同花顺投资账本 | 天天基金 ttskill |
|---|---|---|
| 形态 | 远程 MCP server（streamableHttp） | **本地 CLI 基础包 + 业务 Skill 包** |
| 接入点 | `https://tzzb.10jqka.com.cn/mcp` | `ttskill invoke`（子进程，本机签名调用） |
| 认证 | OAuth 2.1 授权码 + PKCE S256 + DCR | **CLI 登录态**（`ttskill login` 扫码），明确禁用 `TTFUND_APIKEY` / `X-API-Key` |
| 用户在浏览器做什么 | 登录同花顺 + 同意授权 → 跳转回调 | 打开页面 → 用天天基金 App 扫码 → 确认授权 |
| 凭据持有方 | 我们拿到 `access_token` + `refresh_token`，自己存 | **CLI 自己存登录态**，我们只管进程调用与登录状态 |
| scope | `tools.read`（实测授权端点接受） | 无 scope 概念，按 `skill_id` 授权 |
| 数据归属 | `USER_PRIVATE`（个人账本持仓） | `USER_PRIVATE`（个人持仓查询） |

### 1.1 同花顺端点实测证据（2026-11-27）

```
POST https://tzzb.10jqka.com.cn/mcp  (initialize)
→ 401
WWW-Authenticate: Bearer resource_metadata="https://tzzb.10jqka.com.cn/.well-known/oauth-protected-resource"

GET /.well-known/oauth-protected-resource
→ authorization_servers: ["https://tzzb.10jqka.com.cn/"]
  tls_client_certificate_bound_access_tokens: true

GET /.well-known/oauth-authorization-server
→ authorization_endpoint: /oauth2/authorize
  token_endpoint: /oauth2/token
  registration_endpoint: /oauth2/register       (DCR，RFC 7591)
  code_challenge_methods_supported: ["S256"]
  grant_types: authorization_code, refresh_token, token-exchange
  response_types: ["code"]

POST /oauth2/register  (无 scope，redirect_uri=本机回环)
→ 200 {"client_id": "...", "token_endpoint_auth_method": "none"}

GET /oauth2/authorize?...&scope=tools.read
→ 302 Location: /pc/mcpAuth.html?...   （授权页存在，参数被接受）
```

**未验证的风险**：元数据声明 `tls_client_certificate_bound_access_tokens: true`。
注册阶段不需要客户端证书，但**签发的 token 是否强制 mTLS 绑定尚未验证**——
这决定我们拿到的 Bearer token 能否直接调通 `/mcp`。必须在首次授权完成后实测：
拿 `access_token` 直接 `POST /mcp`，看是 200 还是 401/证书错误。
若强制绑定，退路是用 DPoP（元数据也声明支持）或要求用户证书，需另开卡评估。

### 1.1b 且慢（盈米 partner 网关）实测证据（2026-11-28，#3304）

且慢原有 API Key 通道打 `stargate.yingmi.com/mcp/v2`（平台公开数据，x-api-key）；
用户账户级数据走 **partner OAuth 网关**，两条通道端点、语义都不同，按凭据
`auth_type` 路由（`oauth_connection_routes.py`）。

```
POST https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman  (initialize)
→ 401
WWW-Authenticate: Bearer resource_metadata=".../.well-known/oauth-protected-resource/mcp/v2/oauth/qieman"

GET /.well-known/oauth-protected-resource/mcp/v2/oauth/qieman
→ authorization_servers: ["https://stargate-partner.yingmi.com"]
  resource: "https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman"
  scopes_supported: ["oapqieman:level1", "oapqieman:level2", "oapqieman:level3"]

GET /.well-known/openid-configuration
→ authorization_endpoint /oauth/authorize, token_endpoint /oauth/token,
  registration_endpoint /oauth/register, revocation_endpoint /oauth/revoke
  code_challenge_methods_supported: ["S256"]
  token_endpoint_auth_methods: none, client_secret_*, private_key_jwt

POST /oauth/register  (RFC 7591 JSON，scope=oapqieman:level2 offline_access)
→ 200 {"client_id": "dcr_...", "token_endpoint_auth_method": "none",
       "dpop_bound_access_tokens": false, "require_pushed_authorization_requests": false}
```

**资源指示（RFC 9728 发现 → RFC 8707 携带）**：上游强制 authorize 带 `resource`，
缺失直接 `invalid_target`；值取上面元数据声明的 `resource`，authorize、code 换
token、refresh 三处一致，DCR 不带（RFC 8707 未登记该参数位置）。

**scope 现为 `oapqieman:level2`——升档的消费者是自选同步（#4005）**：

| scope  | `tools/list` | 新增内容 |
|--------|--------------|----------|
| `level1` | **71** | 全部公开数据：基金研究 / 投顾策略研究 / 投资规划 / 资讯 / 交易与业务规则 |
| `level2` | **86** | + **用户数据 15**：`GetUserAccountsAndProducts`、`GetUserM4FundDetail`、`GetUserAssetTree`、`GetUserM4ProdGroup`、`GetUserProfitCalendar`、`GetUserProfitData`、三条曲线（`Asset` / `Nav` / `ProfitRate`）、`GetUserAssetAnalysis`、`GetUserAccountDiagnosis`、`GetUserAccountHierarchyProfit` / `...Drawdown`、`GetAssetAnalysisReports`、`GetUserFollowProductCodes` |
| `level3` | 92（按目录 92 − 86 推得，未采样） | 仅多「私募研究 6」 |

- **为什么先只有 level1、后来又升 level2**：工具面只是**钥匙**，没有消费它的门就先不申请。
  逐字段测绘见 §1.1c：账户档**没有交易流水**、持仓**没有成本价**（只能「市值 − 持有收益」
  反推）、收益类按既有口径**不落第二份**。升档条件写死为：① 接「关注产品 → 自选同步」；
  ② 接「持仓只读对账」。**条件① 已于 #4005 落地**（`services/watchlist/watchlist_sync.py` 调
  `GetUserFollowProductCodes`），故 scope 取 level2；条件② 仍未做。
- **不要回退成 level1**：回退会让自选同步在上游 403。
- 判据：`backend/tests/services/mcp/test_mcp_oauth.py::test_begin_qieman_uses_partner_gateway_and_business_scope`
  （断言取 level2，且 `level1` / `level3` 都不出现，防两个方向漂移）。

**已实测的边界（别再把这三条当"未验证"）**：①level1/level2 的工具数如上表，账户档按
scope 解锁；②`refresh_token` **能落库**（`refresh_cipher` 非空），但**能否成功续期仍未
验证**——tzzb 那边是 `invalid_grant`（#3286），到期后才知道；③partner 网关的账户档
**没有交易流水**：15 条用户数据工具逐条读过、四条实调过，无一返回成交 / 申赎记录。

**仍未验证**：且慢是否支持增量授权（保留旧 `refresh_token`、只加 scope）。本仓不依赖它
——只申请一档；若将来要升 level2，先验这条再谈"按需升级"的交互（`unique(user_id,
provider)` 决定了二次授权在本仓只能是**覆盖式重授权**）。

### 1.1c 且慢账户数据 15 工具：逐字段测绘与「暂不接」的决策（2026-12-23 实调）

真机一次 `level2` 授权 + `tools/call`（`GetUserAccountsAndProducts` / `GetUserAssetTree` /
`GetUserM4FundDetail` / `GetUserM4ProdGroup`，四条均成功返回）。**这张表是为了不让下一个人
再采样一遍**——要不要接，看这里就够。

#### 一、返回结构（逐字段）

| 工具 | 入参 | 关键返回字段 | 对本地能干什么 |
|---|---|---|---|
| `GetUserAccountsAndProducts` | 无 | `rootAccount{serviceAccountId,assetName}`、`subAccounts[]{serviceAccountId,accountName,accountType=WALLET_ACCOUNT}`、`products[]{prodCode,prodName,parentAccountId}` | 账户发现；id 可映射 `mcp_account_links.upstream_account_id` |
| `GetUserAssetTree` | 可空（`keyword`/`type`/`includeZeroHolding`） | `totalAsset`、`accounts[]{accountName,accountType,totalAsset,percent}`、`strategies[]{strategyName,prodCode,paymentMethodName,totalAsset,percent,processingAsset}`、`funds[]{fundCode,fundName,totalAsset,totalShare,avaiShare,percent}` | **有份额**（`totalShare`）可与 `positions.quantity` 直接对账 |
| `GetUserM4FundDetail` | 无 | `fundAssetGroupList[]{fundCode,staticShare,staticShareAsset,profitDate,latestDailyProfit,accumulatedProfit,holdingProfit,holdingAssetCount}` | 直接持有的基金层；**无成本价** |
| `GetUserM4ProdGroup` | 无 | 四笔钱分组（`M4_SPARE`/`M4_STEADY`/`M4_LONGTERM`…）→ `holdingStrategyAssetList[]`（组合）与 `holdingFundAsset.holdingDetails[]`（非组合基金） | 分组视图；**与上面三处存在重复条目** |

**三条硬缺口**：

1. **没有成本价**：全部 15 条里没有任何 `cost` / `avgPrice` 字段。唯一可推的是
   `成本 ≈ staticShareAsset − holdingProfit`，且 `holdingProfit` 是否已剔除历史已实现部分、
   是否含分红再投**未验证** ⇒ 它是**推导值**，不是可录入口径。
2. **没有交易流水**：`holdingAssetCount` / `profitDate` 只是汇总与日期，没有逐笔。
3. **同一基金会在三处出现**（资产树组合内、四笔钱组合内、M4FundDetail 直接持有），落库前
   必须先按 `(fundCode, capitalAccountId/umaId)` 去重，否则金额翻倍。

⚠️ **敏感字段**：`paymentMethodName` 是「浦发银行7239」这类**银行卡后四位**，属个人隐私，
将来真接的话必须在归一化层白名单剔除，不得入库、不得进日志。

#### 二、与本地口径的对照

| 且慢 | 本地 | 结论 |
|---|---|---|
| `totalShare` | `positions.quantity` | ✅ 直接可比（对账主键） |
| `totalAsset` / `staticShareAsset` | `quantity × current_price` | ✅ 可比，但上游含 `processingAsset`（在途），口径要写清 |
| （无成本价） | `positions.avg_price` | ❌ 只能反推，不可作录入成本 |
| `holdingProfit` | `pnl_service` 的未实现盈亏（市值 − 成本基数） | ⚠️ 概念近、算法不同，只作对照 |
| `latestDailyProfit` | `today_pnl` / `pnl_calendar` 当日 | ✅ 对照 |
| `profitDate`（毫秒） | 日期字段 | ✅ 归一工具已有 `utils/qieman_nav_dates.py` |
| `GetUserProfitCalendar` | `pnl_calendar.build_daily_pnl_series` | ⚠️ **不落第二份日线**（同 `sync_capabilities` 的 pnl 条） |
| `M4_SPARE/STEADY/LONGTERM…` | 五笔钱 `allocation` | ⚠️ `QIEMAN_BUCKET_TO_ALLOCATION` 只有 3 档（`constants.py:96-100`），**「保钱」没有对应词** |

#### 三、决策：账户数据整体**暂不接**（三条都有具体理由，不是"以后再研究"）

| 类别 | 结论 | 理由 |
|---|---|---|
| 收益类（收益日历 / 分层 / 报告 / 累计收益） | **不落库，最多作对照** | 已有先例（`sync_capabilities` 的 pnl 条：本地按流水复算，上游只对照）；两套收益并存必然分裂成两套真相 |
| 四笔钱分组 → `allocation` | **不落库** | 要动的不止一处：词表缺口（保钱）、`allocation_source` 只认 `form`/`import` 两条写入路径且未知路径**直接抛错**（`core/allocation_rules.py:148-151`）、来源标记不接受前端写入（`core/allocation_source_stamp.py:60`）、`/api/summary/distributions/` 的 `allocation_distribution` 与五笔钱卡片会立即受影响、还要过数据准入四问。**收益：看到一个平台的分组；成本：改分类体系** |
| 持仓 → 期初锚点 | **不做** | 反推成本会成为移动加权平均成本法（`pnl_service.py:13-15`）的地基，而**没有流水可纠正** ⇒ 把"未知"固化成"看起来精确的错值"；且 `positions` 里 `anchor_kind` / `snapshot_quantity` / `snapshot_avg_price` 是给**真实来源**用的锚，不该拿来存推导值 |

**唯一还有边际价值、且零口径之争的候选**：`GetUserFollowProductCodes`（关注产品）→
同步到自选。前置成本：`watchlist` 没有来源标记列（`domains/watchlist/models.py` 只有
`source_cycle_id`），要加 provenance 才能区分「手加」与「同步来」并支持解除同步。

**结论一句话**：且慢 MCP 对我们是**公开数据源**（温度 / 组合 / 研报），不是个人账本数据源；
个人成交流水只有同花顺投资账本一条路（`importer/mcp_flow.py`）。


### 1.2 天天基金 ttskill 实测证据（官方文档原文要点）

安装指南 `https://skills.tiantianfunds.com/ttfund-skills/ttfund-skill-cli-install.md` 明确：

- `ttskill` 是 **CLI 登录型 Skill 的本地基础包**，负责基础包安装、业务包同步、
  扫码登录、本机签名调用；
- **「不需要配置 `TTFUND_APIKEY`」「不要使用 `X-API-Key` 调用 CLI 登录型能力」**；
- 用户只完成扫码或确认授权；Agent 主动 `ttskill login` 拉起；
- 调用走 `ttskill invoke`，请求体必须带 `skill_id` 与 `_skill_version`；
- 登录态失效返回 `cli_login_required` ⇒ 重新 `ttskill login`。

含义：**Fund Mate 不能绕过 CLI 直接持有天天基金的 token**，也不应该替用户管理它。
我们要做的是「CLI 生命周期管理 + 登录态探测 + 调用编排」，不是 OAuth 凭据表。

### 1.3 关键区别：为什么不能合并成一套

同花顺：凭据是**我们持有的 bearer token**，可以加密入库、刷新、跨请求复用。
天天基金：凭据是**CLI 进程持有的登录态**，我们只能通过 `ttskill` 命令间接使用，
进程/用户目录状态才是真相源。

把它们塞进同一张 `user_mcp_credentials` 表会导致「表里有一行但 CLI 没登录」的假连接。
故两条路分开：

- 同花顺 → S5 凭据表（`auth_type='oauth2'`）
- 天天基金 → CLI 连接状态（`connector_type='cli'`，记录安装版本与登录探测结果，不存 token）

## 2. 凭据层设计（S5）

### 2.1 表：`user_mcp_credentials`

对齐 `mcp-integration.md` §8 的预留形状，按**多用户**（不是多租户）隔离：
隔离键用 `user_id`，即 `users.id`。Fund Mate 的 `users` 表已是 Supabase Auth 的本地映射，
不需要引入 `tenant_id` 层。

```python
class UserMcpCredential(Base, PrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'user_mcp_credentials'
    __table_args__ = (
        UniqueConstraint('user_id', 'provider', name='uq_user_mcp_user_provider'),
    )

    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'),
                     nullable=False, index=True, comment='归属用户（多用户隔离键）')
    provider = Column(String(50), nullable=False, comment='mcp registry 的 provider 名')
    auth_type = Column(String(20), nullable=False, default='oauth2',
                       comment='oauth2 / static_token（cli 型不进本表）')

    cipher_text = Column(Text, nullable=False, comment='Fernet 加密的凭据 JSON（token / key）')
    refresh_cipher = Column(Text, nullable=True, comment='Fernet 加密的 refresh_token')
    expires_at = Column(DateTime, nullable=True, comment='过期时间；空表示不过期')
    token_endpoint = Column(String(500), nullable=True,
                            comment='刷新端点；只允许 https + 白名单域名（SSRF）')
    key_version = Column(Integer, nullable=False, default=1,
                         comment='加密密钥版本，支持轮换')

    status = Column(String(20), nullable=False, default='active',
                    comment='active / expired / revoked')
    last_refreshed_at = Column(DateTime, nullable=True)
    last_error_kind = Column(String(40), nullable=True,
                             comment='对应 McpErrorKind；不存 token/明文')
```

**硬约束**：

1. `cipher_text` 解密后才是 token；本模块任何日志、异常、API 响应**不得出现明文**。
   沿用 `mcp/credentials.py` 的「绝不记录 token」纪律。
2. `user_id` 是隔离键，`family_id` **不参与**——授权是个人行为，不随家庭共享。
   这与 `UserPreference` 的选择一致（`users/models.py` 的注释已写明理由）。
3. 表里**没有 `url` 列**（继承 §8 决定）：用户不能自带 MCP 地址。
   新增服务只在 registry 里登记常量地址，避免 SSRF。
4. `token_endpoint` 若允许来自服务端元数据（DCR 场景），必须是 https 且域名在
   provider 白名单内，否则视为配置错误。

### 2.2 加密

`MCP_CREDENTIAL_KEY`（env）→ Fernet。注意 `cryptography` 目前只是 `pdm.lock` 的传递依赖，
**必须在 `pyproject.toml` 显式声明**后才能 import。
`key_version` 支持轮换：解密按行内版本取密钥，加密永远用当前版本。

### 2.3 `resolve_token` 改法

`credentials.py:82` 的 `resolve_token(provider, scope, user_id)` 保持签名不变，
只把 S5 分支从抛错改为查表：

```python
if normalized is DataScope.USER_PRIVATE:
    if not user_id:
        raise McpUserTokenMissing('缺少用户标识', provider=provider)
    cred = load_credential(user_id, provider)   # 解密 + 过期检查 + 必要时刷新
    if cred is None:
        raise McpUserTokenMissing('用户尚未连接该服务', provider=provider)
    return cred
```

**绝不回退系统 Token** 这条不变（D1 红线）。调用点无需改动。

## 3. 授权编排层（新增）

放在 `services/mcp/oauth.py`（同花顺型）。职责：

| 阶段 | 动作 |
|---|---|
| `begin(provider, user_id, browser_token, origin)` | DCR 注册（按 provider 缓存 client_id）→ 按 `origin` 选同源回调地址 → 生成 PKCE verifier/challenge + state → state 行落库（含浏览器绑定因子哈希与选定回调地址）→ 返回授权 URL；HTTP 入口同时下发绑定 cookie |
| `callback(provider, state, code, browser_token, callback_host)` | 校验 state + 浏览器绑定 → 用 state 里冻结的回调地址换 token → 加密入 `user_mcp_credentials` |
| `refresh(provider, user_id)` | 过期前刷新 → 更新密文；失败转 `McpAuthError` |
| `revoke(provider, user_id)` | 调 `revocation_endpoint` + 标记本表 `revoked` |

**回调地址**：后端固定 `/api/mcp/oauth/callback/`（provider 从 state 行反查，
不信查询参数），不要每个用户一个。state 落库绑定 user_id、provider、`used_at`
一次性标记与 5 分钟过期——这些只证明「哪次授权合法」，**不能单独防 CSRF**：
回调是免登录的，攻击者可以把自己的 `authorization_url` 发给受害者完成授权，
token 就会写到攻击者的 `user_id` 下。

**回调地址必须与用户访问地址同源**（2026-12-10 事故，#3373 遗留项）：

- 候选地址配在 `MCP_OAUTH_REDIRECT_URIS`（逗号分隔，兼容旧的单值
  `MCP_OAUTH_REDIRECT_URI`）；`begin` 按请求的 `Origin` 挑**同源**那一条，
  挑不到当场 400 列出白名单，绝不"先跳过去再说"。
- DCR 注册时把**全部**候选写进 `redirect_uris`，并把注册时的集合随 client_id
  一起落库（`mcp_oauth_clients.registered_redirect_uris`）。之后改配置由
  `services/mcp/oauth_registry.py` 比对集合并**自动重新 DCR**、原子更新同一行，
  不再要求人工删库；旧凭据同步标为 `oauth_registry_drift`（需重连），因为
  refresh_token 绑定原 client_id。上游未提供 RFC 7592 更新端点，这是唯一解。
- 选定的地址随 state 一起加密落库，`callback` 换 token 时**原样复用**——
  RFC 6749 §4.1.3 要求 authorize 与 token 两处一致，按"当前配置"重算会让
  存量 state 全部 `invalid_grant`。

为什么必须同源：绑定因子是 host-only cookie（`path=/api/mcp/oauth`），
Cookie 不隔离端口、但**隔离 host**。从 `localhost:8848` 发起、回调落在
`127.0.0.1:8000` 时浏览器不会带上它，绑定校验必然失败——用户会反复重授权、
解绑重连都没用，因为失败发生在凭据落库之前。

**失败文案必须给真因**（同一次事故的第二处缺陷）：`McpError` 的
`user_message` 允许被调用点覆盖（`message=` 参数），OAuth 编排里每一类失败
都有自己的文案与 warning 日志（state 缺失/超时/已用/浏览器不匹配分别一句，
上游 4xx 带 RFC 6749 的 `error` 与脱敏后的 `error_description`）。此前所有失败
都被压成「授权已失效，请更新 Token」——用户手里没有 Token 可更新，运维也只能
反查数据库才知道卡在哪一步。

**浏览器绑定（防 account-linking CSRF）**：`begin` 时 HTTP 入口下发随机
`mcp_oauth_browser` cookie（HttpOnly + Secure + SameSite=Lax；`Strict` 会在上游
跨站回跳的 top-level GET 里丢 cookie）；它的哈希与 PKCE verifier 一起加密存进
`mcp_oauth_states.verifier_cipher`。回调用当前浏览器 cookie 比对，不匹配即 400
且**不消费** state——否则攻击者拿别人的 state 乱点一次就能让真正发起者的回调作废。
前端与后端跨源部署时，`frontend/src/api/mcp.ts` 的 begin 请求带 `withCredentials`，
后端 `create_app` 全局 CORS 开 `supports_credentials=True`；两者任一缺失浏览器都
不会存下这枚 cookie。若后端不在 `duoduobei.com` 的同站子域下，还需把 cookie 的
`SameSite` 改为 `None`（并保持 `Secure`）。

**安全**：state 一次性、5 分钟过期；PKCE verifier 与浏览器绑定哈希都加密落库，
不落日志；client_secret 若 DCR 返回，随凭据一起加密，不写 env。

## 4. CLI 连接层（天天基金型）

放在 `services/mcp/cli_connector.py`。职责：

- 探测 `ttskill` 是否安装（`ttskill skill list --json`）；
- 发起 `ttskill login`（子进程，**需要能打开浏览器/二维码**——见 §6 限制）；
- 调用 `ttskill invoke`，把 `skill_id` / `_skill_version` 传进去；
- 探测 `cli_login_required` → 标记为需要重新登录。

**不存 token**。表里另建一张轻量 `mcp_cli_connection(user_id, connector_type, version,
login_status, last_checked_at)` 记录状态，供管理页显示。

## 5. 连接管理页面

**前端入口**：设置页新增「数据连接」区块，列出已登记服务 + 连接状态
（`未连接 / 已连接 / 需要重新授权`），每个服务三个动作：连接、刷新、断开。

**状态口径（2026-12-03 修正）：徽章表达凭据健康度，不是 token 倒计时。**

| 展示 | 判据 | 含义 |
|---|---|---|
| 已连接 | `active` 且未过期 | 直接可调 |
| 已连接（弱化） | `active` + 已过期 + 有 refresh_token | 下次调用自动续期，用户无需动作 |
| 需要重新授权 | `active` + 已过期 + 无 refresh_token；或 verify / 同步真的收到 `McpAuthError` | 换不到新 token，只能重新授权 |
| 未连接 | 无记录 | — |

同花顺 access_token 实测约 5 分钟（15:08:58 签发 / 15:13:57 到期）。若按倒计时判
健康度，这张卡每 5 分钟红一次、反复催用户重新授权，而同步一直能成功——后端
`user_token_with_refresh` 在 access_token 过期时会先用 refresh_token 换新。
故 `GET /api/mcp/connections/` 额外返回 `has_refresh_token`（**布尔，不解密、不回
内容**），前端据此区分「过期可自愈」与「真过期」；判定仍是展示态，不回写库。

**API 端点**（新增，需走 `check_api_conventions.py --write`）：

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/mcp/connections/` | 当前用户的连接列表与状态 |
| POST | `/api/mcp/connections/<provider>/authorize/` | 发起 OAuth，返回授权 URL |
| POST | `/api/mcp/connections/<provider>/callback/` |  OAuth 回调（可 PUBLIC） |
| POST | `/api/mcp/connections/<provider>/refresh/` | 手动刷新 |
| DELETE | `/api/mcp/connections/<provider>/` | 断开/撤销 |
| POST | `/api/mcp/cli/<connector>/login/` | 拉起 CLI 登录（天天基金） |

**权限**：所有端点按 `g.current_user.id` 取用户，禁止接受 body 里的 `user_id`
（否则水平越权）。这是多用户隔离的落点。

### 5.1 工具目录落库与能力标注（S5g，新增）

连接校验（S5f）拿到的 `tools/list` 只活在响应里，页面一刷新就没了；
上游 15 个工具的名字和描述必须持久化，才能支撑「能力高亮」与后续对账。

**表：`mcp_provider_tools`**（provider 级共享缓存，服务级一行一工具）

| 列 | 说明 |
|---|---|
| provider | 服务名（tzzb / ttskill…） |
| tool_name | 工具名（如 `queryAssetChangeSummary`） |
| description | 上游给的描述原文 |
| fetched_at | 最近一次采样的 UTC 时间 |

约束：`(provider, tool_name)` 唯一。**无 user_id** —— 工具清单是服务的属性，
不是用户数据（与 `mcp_oauth_clients` 同理），任何用户 verify 成功都会刷新这份缓存。

**写入时机**：`POST /connections/<provider>/verify/` 成功后 upsert 全量工具
（新增的插入、描述变化的更新、上游已下线的删除 —— 以当次响应为准做全量对齐）。

**能力标注**：provider 模块登记 `TOOL_CAPABILITIES`（工具名 → Fund Mate 内部能力标签），
沿用「没有真机采过样的工具名不进映射」纪律（tzzb §注释）。典型登记：

- `queryAssetChangeSummary` → 交易对账（与内部流水逐笔核对，对账落地的候选工具）
- `queryDayProfitSummary` → 每日收益
- `queryDayCalendarSummary` → 收益日历
- `queryClearedPosition` → 清仓周期
- `queryFundAccount` / `promptAccountSelection` → 账户管理

**读取端点**：`GET /api/mcp/connections/<provider>/tools/` 返回库里的工具清单，
每项附 `capabilities`（命中的内部能力标签数组）。前端在连接卡片上展开展示：
未命中的工具正常列出，命中的高亮「Fund Mate 已支持」徽章 —— 高亮语义是
**「这个上游工具对得上我们的某个内部能力」**，不是已经完成了对账。

## 6. 已知边界与必须先拍板的事

1. **CLI 扫码的宿主限制**：`ttskill login` 需要打开本机浏览器并等待扫码。
   在云服务器 / 无桌面环境的 Fund Mate 部署里这一步不可用。
   本地开发可行；生产 SaaS 形态需另做「远程扫码代理」（把二维码传给前端展示、
   轮询登录态）——这是独立工程，不在本期。
2. **SSRF 决策变更**：`mcp-integration.md` §11 写死「不允许用户自带 MCP URL」。
   本文保持这条。管理页只展示 registry 里登记的服务，不提供 URL 输入框。
   若将来要开放，需先走 `decisions.md` 记录决策 + SSRF 白名单 + 出站代理，属显式变更。
3. **mTLS 风险**：见 §1.1，首次授权后必须实测 token 是否可用于 `/mcp`。
4. **PRO 门禁**：S5 原计划与 `PRO_FEATURES` 绑定（`entitlement_check.py`）。
   本期是否付费化未定，凭据表本身不依赖门禁，可独立落地。

## 7. 分阶段施工（每阶段可独立合并/回滚）

| 阶段 | 内容 | 完成判据 |
|---|---|---|
| S5a | `user_mcp_credentials` 表 + Fernet 加密 + `resolve_token` 接表 | 用户无凭据 ⇒ `McpUserTokenMissing`；绝不回退系统 Token（变异探针） |
| S5b | 同花顺 provider + OAuth 编排（begin/callback/refresh） | 授权后 `resolve_token` 返回可用 token；`POST /mcp` 实调一次成功 |
| S5c | 连接管理 API + 前端设置页 | A 用户看不到 B 用户的连接；断开后再调用抛 `McpUserTokenMissing` |
| S5d | 天天基金 CLI 连接层 | `ttskill login` 可拉起；`cli_login_required` 能被探测并提示 |
| S5e | 付费门禁（若决定做） | 无 Pro 时连接页提示升级，凭据表不写明文 |
| S5g | `mcp_provider_tools` 落库 + `GET tools/` 端点 + 前端能力高亮 | verify 后表里有全量工具；断网后端点仍能从库里返回上次采样 |

## 8. 与现有文档的关系

- `mcp-integration.md` §8/§9 的 S5 → 由本文展开；
- `oauth2.md` → 本文的 OAuth 编排遵循其中的 state/PKCE 约定；
- 本文不改变 `transport.py` / `base.py` / `registry.py` 的任何契约（§10 三条判据仍成立）。
