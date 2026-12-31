# 演示账户（200 万）设计与实现方案

> 目标：一条命令生成/重置一个可登录、可遍历全部投资链路的演示账户。
> 状态：**已实现**（2026-12-09；文档先行，代码随后落地，§9 与实物一致）。
> 落点决策：同库独立家庭（用户 2026-12-09 选定）；登录方式：本地免登录旁路（同上）。

---

## 1. 口径先定死，否则数字永远吵不清

| 术语 | 本方案的定义 | 为什么这么定 |
|---|---|---|
| **投资资产 200 万** | **当前市值合计 = 2,000,000 元**（不含房产/保险/负债） | 「资产」在用户语境里是现在值多少钱，不是花了多少钱。成本合计约 193 万，**浮动盈亏约 +5 万（+2.6%）**——演示账户第一眼要给正收益；但正收益来自**权重分配**（真实历史买入价 + 当前价），不是改价格或直插持仓 |
| **演示账户** | 一个新的 `families` 行（名 `演示账户·200万`）+ 一个 `users` 行（`username=demo`）+ 7 个 `ledgers` | 全部业务表都带 `family_id`，隔离靠它，不靠库文件。**它是一个真实账户**：能独立记账、跑分析、留下对话记录，不是一次性演示壳 |
| 「一键重置」 | 默认**回初始状态**：先清 27 张业务表（`reset_ledger`）再立刻重播、跑判据；身份 / Pro 权益 / 家庭成员 / 对话与偏好**原样保留**；`reset --purge` 才是整户清除（不重播） | 「账回到初始」不等于「人回到初始」。删 `users` 行再重建会换 id：前端 `VITE_DEMO_USER_ID` 失效、历史会话与长期记忆永远读不回来。清完不播会留一个空账户，所以默认路径必须带重播 |
| 「seed」 | `reset`（账目）+ 身份 find-or-create + 重播 45 笔流水 | 身份复用 ⇒ 重播前后 `users.id` 不变，前端不用跟着改；`family_members` 幂等，不会攒出两个「本人」 |

**为什么不种房产/保险**：首页「总资产」= 投资持仓 + `assets` 表通用资产。再种一套房子，页面顶端就不再是 200 万，演示时每次都要解释一遍口径。需要时用 `--with-family-assets` 单独开。

---

## 2. 落点与隔离（为什么不是独立库）

实测：全库 95 张表里 **30 张带 `family_id`**，`users` / `families` 也在其中：

```
assets transactions ledgers watchlist_groups watchlist_tag_defs cleared_positions
portfolios users position_import_meta asset_snapshots discrepancies reconciliation_runs
adjustment_logs fund_company_observations watchlist dividend_targets notifications
ghost_duplicate_ignores entitlements family_members recurring_plans pnl_daily_snapshots
positions dividend_tax_acks watchlist_alert_settings asset_value_events
family_financial_plans periodic_review_reports target_allocations strategy_signal_states
```

选同库的三个理由：

1. **市场数据不用搬**。`funds`(26975) / `securities`(8367) / `daily_worth`(71.8 万行) / `price_history`(29.8 万行) / `money_fund_daily_worth`(16.4 万行) / `bank_wealth_products`(985) 都不带 `family_id`，是共享名录。独立库要么拷一份（体积+漂移），要么演示时全是 `no_price`。
2. **重置是行级删除，不是文件级操作**。不会因为删库文件失手，也不会把市场数据一起干掉。
3. **代价可控**：只需证明「家庭 1 的数字不因 demo 而变」，这是一条可机器化的判据（§7）。

**#1982 教训必须写进代码约束**：历史演示数据是直接插进真库的，复用了真实基金代码（`012345`/`023456`）却配了「示例」假名，最后要专门写 `clean_demo_fund_data.py` 去清。所以本次：

- 名称**一律从 `funds` / `securities` / `bank_wealth_products` / `advisor_portfolios` 实读**，禁止手写；
- 代码**一律先用 SQL 校验有行情**（`daily_worth` / `price_history` / `money_fund_daily_worth` 覆盖到最近交易日），无数据直接报错退出，不静默跳过；
- 所有行 `family_id` = 演示家庭 id，写入前断言 `demo_family_id != 1`。

---

## 3. 演示账户的 200 万结构

单位：元。目标市值合计 **2,000,000**。

### 3.1 账户（ledgers）

| 账户 | `ledger_type` | 承载 |
|---|---|---|
| 招商证券 | `stock` | 股票 / ETF / 可转债 |
| 天天基金 | `fund` | 场外基金 |
| 支付宝 | `fund` | 场外基金（QDII） |
| 腾讯理财通 | `fund` | 货币基金 |
| 招商银行 | `bank` | 银行理财 |
| 微众银行 | `bank` | 银行理财 + 活期 |
| 且慢 | `fund` | 投顾组合（平台原生码，`balance` 计价） |

### 3.2 持仓（20 只，全部用库里有行情数据的代码）

| 代码 | 名称（实读） | 类别 | 账户 | 目标市值 |
|---|---|---|---|---|
| SH600036 | 招商银行 | 股票 | 招商证券 | 38,304 |
| SH600519 | 贵州茅台 | 股票 | 招商证券 | 304,600 |
| SH601012 | 隆基绿能 | 股票 | 招商证券 | 19,260 |
| SH513130 | 恒生科技ETF | ETF | 招商证券 | 19,961 |
| SH512400 | 有色金属ETF | ETF | 招商证券 | 19,905 |
| SH515120 | 创新药ETF | ETF | 招商证券 | 29,946 |
| SH113048 | 晶科转债 | 可转债 | 招商证券 | 21,856 |
| 090013 | 大成竞争优势混合A | 基金 | 天天基金 | 370,000 |
| 377240 | 摩根新兴动力混合A | 基金 | 天天基金 | 25,000 |
| 000960 | 招商医药健康产业股票 | 基金 | 天天基金 | 420,000 |
| 161115 | 易方达岁丰添利债券(LOF)A | 债基 | 天天基金 | 360,000 |
| 161725 | 招商中证白酒指数(LOF)A | 指数 | 天天基金 | 20,000 |
| 160222 | 国泰估值优势混合(LOF)A | 基金 | 天天基金 | 40,000（由 161725 转换转入，无独立买入） |
| 118001 | 易方达亚洲精选股票 | QDII | 支付宝 | 25,000 |
| 003003 | 华夏现金增利货币A | 货基 | 理财通 | 46,168 |
| 80000247 | 浙银理财聚鑫赢A一年定开1号 | 银行理财 | 招商银行 | 80,000 |
| 80000248 | 浙银理财聚鑫赢A半年定开1号 | 银行理财 | 微众银行 | 60,000 |
| ZH012926 | 远足 | 投顾组合 | 且慢 | 40,000 |
| XCOVSEX | 越海 | 投顾组合 | 且慢 | 20,000 |
| —（活期） | 微众活期 | 银行存款 | 微众银行 | 40,000 |
| | | | **合计** | **2,000,000** |

> **权重为什么这样分**（2026-12-10 修订）：20 只标的、45 笔流水、18 个月剧本与
> 8 类资产覆盖**一只没删、一笔没减**。原先按「每只给个整块」分权重，隆基/恒科/
> 有色这些 2025~2026 买入的标的跌了 39~45%，整体浮亏 10.9%。现在只改
> `target_value`：跌幅大的压到 2 万上下的观察仓（仍可做持仓盈亏与已实现盈亏分析），
> 正收益的招商医药（+19%）/茅台（+9%）加权；**买入日期、买入价、费率、分红、
> 转换、赎回全部照旧**，流水仍逐笔经服务层生成，持仓仍由流水派生（判据 4 逐笔等值）。
> verify 实测 +2.56%，判据 3 会咬住「成本 193 万 / 浮盈 5 万」这个口径。
>
> 茅台的 304,600 = 1523 元/股 × 200 股（整手约束）：压到 151,000 会跨回 100 股档，
> 市值直接掉 15 万，整体就出不了 ±2% 容差。数量换算按**买入当日**的价格（非最新价），
> 合计仍以 verify 判据 2（±2%）兜底。

数量换算规则（脚本内）：
- 场内（股票/ETF）→ `floor(目标市值 / 最新收盘价 / 100) × 100` 股（整手约束，`price_basis=market` 会校验）；
- 场外 → `目标市值 / 最新净值` 份；
- `balance` 类（银行理财/投顾/活期）→ 直接 `market_value_override = 目标市值`，`quantity=0`。

### 3.3 交易剧本（18 个月，覆盖各链路）

| 链路 | 笔数 | 具体 |
|---|---|---|
| 场内买入/加仓 | 11 | 招商银行 2、茅台 1、隆基 2（左侧分批）、ETF 5、晶科转债 1 |
| 场内卖出（部分） | 1 | 恒生科技 ETF 卖 40%（2026-08-12，带印花税/过户费拆分） |
| 场外申购（分批建仓） | 14 | 090013 三期定投节奏（2025-06/12、2026-06）+ 其余 4 只权益/债基各 2 期 + QDII 2 期 |
| 货基申赎 | 3 | 003003 申购 2 + 赎回 1，其中 1 笔刻意 `confirm_date` 为空 → 演示「确认中」 |
| 场外赎回（部分） | 1 | 090013 赎回 20%（2026-09-09） |
| 基金转换 | 1 | 161725 → 160222（2026-05-13，走 `ConversionService.submit_conversion`，转入腿由服务按净额建仓） |
| 现金分红 | 2 | 招商银行股息 8,600 元（2026-07-10）、161115 债基分红 3,200 元（2026-09-16） |
| 红利再投 | 1 | 090013（2026-06-18，`op_type=dividend_reinvest`） |
| 红利税补缴 | 1 | 招商银行 2026-02 加仓后年内卖出补偿缴 860 元（2026-07-10） |
| 银行理财买入 | 2 | `valuation_mode=balance` + `maturity_date` |
| 投顾组合买入 | 2 | `asset_type=portfolio`、`valuation_mode=balance`、`symbol` 用平台原生码 |
| 活期存入 | 1 | 微众活期（`bank`，balance 计价） |
| 定投计划 | 2 | `recurring_plans` 绑定 090013 / 161725 |
| 目标配置 | 8 | `target_allocations`，权重合计 100% |
| 组合 | 3 | 成长 / 稳健 / 现金，持仓挂 `portfolio_id` |
| 自选 | 5 | 含 2 只未持仓标的（演示「观察中」；买入路径已静默建行，脚本先查后改） |
| 家庭成员 | 2 | 本人 + 配偶 |
| 对账 | 1 run + 1 差异 | `run_reconciliation()` 真跑；差异样本是**一条孤儿买入流水**（SZ000002，未挂持仓）——孤儿判据要求「净额>0 且无持仓」，用卖出造样本会被 `_find_holding` 早退、pending 恒 0 |
| 收益曲线 | 0 | **不种**。`pnl_daily_snapshots` 缺行时 as-of 现算（`services/pnl/pnl_snapshot_store.py` 明确保证），历史流水一落库曲线自然就有 |
| Pro 权益 | 5 | `entitlements` 五行全开（`pro-status` / `pro-risk` / `pro-allocation` / `pro-diagnosis` / `pro-insight`），`expires_at` 留空（永久），`source=demo` |

流水合计以 `seed` 输出为准（当前 45 笔）。

**为什么 Pro 权益要种**：`entitlements` 是权益的唯一真相（`services/entitlements/check.py`），
且作用域是 `family_id`——演示家庭是新起的 `families` 行，**不会继承家庭 1 的任何权益**；
`reset` 又会把演示家庭的 entitlements 一并删掉。不种的结果是「播种完的演示账户点开高级洞察
就是付费墙」，而且会被误读成「功能坏了」。写入走 `seed.py::_grant_pro`（表内 upsert），
**不加任何 dev 运行时分支**：真实家庭与演示家庭走同一个 `@require_pro_feature` 校验，
差别只在表里有没有行。`expires_at` 留空是刻意的——演示账户某天突然变付费墙，
那天没人会想到是权益过期。

**明确不做**：逆回购（`cash_like_settle.settle_reverse_repo` 有独立的配对/回款口径，硬凑会造假数据，列二期）；`asset_snapshots` 回填（`summary_service.py:1129-1135` 明令禁止，标签 ≠ 时点）。

---

## 4. 写入路径：只走服务层，绝不直插持仓

持仓份额是**流水派生**的（`services/position/position_service.compute_anchored_state`），直插 `positions` 会立刻造出「有持仓无流水」的失真数据——正是 #3127 里 104 条不自洽流水的成因。

脚本的每一步都走现有命令：

```
PositionCreate(dict) → PositionService.dispatch_position_op(db, data, op_type)
```

覆盖 `buy / sell / dividend / dividend_reinvest / deposit / withdraw`；转换走
`ConversionService.submit_conversion`；银行理财/投顾的 `balance` 约束由
`services/position/position_buy_command._BALANCE_ONLY_ASSET_TYPES` 强制（nav 模式会被拒，正好自证数据合法）。

写入后统一跑一次 `run_reconciliation(db, demo_family_id)`：**零差异**说明「持仓与流水自洽」，这是脚本的自检，也是演示时对账页的真实内容。

---

## 5. 重置的实现语义（回到初始状态 / 整户清除）

```bash
python backend/scripts/demo_account.py reset --yes              # 重置到初始状态（默认）
python backend/scripts/demo_account.py reset --yes --purge      # 整户清除（含身份与留痕，不重播）
python backend/scripts/demo_account.py seed                     # 首次生成 / 重建（结果同 reset 默认）
python backend/scripts/demo_account.py verify                   # 断言
```

**默认路径 = 清账目 + 立刻重播 + 跑判据**。对外只有一个语义：**重置 = 回到可演示的初始状态**。
「只清不播」会交付一个空账户，谁也不知道下一步该干什么（旧 `reset` 就是这个坑，现已去掉）：

| 阶段 | 做什么 | 代码 |
|---|---|---|
| 1. 清 | 删 27 张业务表（`BUSINESS_TABLES`），按依赖倒序 | `reset.reset_ledger()` |
| 2. 播 | 重播 45 笔流水 / 20 笔持仓 / 7 个账户 / Pro 权益 / 自选 / 对账样本 | `seed.seed()` |
| 3. 验 | 18 条判据（含 HTTP 真请求）；任一条红即非零退出 | `verify.verify()` |

清空范围（只有阶段 1 动数据，且只按 `family_id = <演示家庭>` 删）：

| 处理 | 表 | 理由 |
|---|---|---|
| **删**（27 张） | `BUSINESS_TABLES` = `FAMILY_TABLES` − `KEPT_ON_RESET`，按依赖倒序（positions/transactions → … → portfolios/ledgers） | seed 剧本会重播它们，留着就是重复行 |
| **留**（账户级） | `families` / `users` / `family_members` / `entitlements` | 身份 id、家庭成员档案、Pro 权益属于「这个账户是谁」；删了重建会换 id，前端 `VITE_DEMO_USER_ID` 失效 |
| **留**（用户留痕） | `agent_session` / `agent_memory` / `user_preferences` / `user_usage` / `auth_audit` / `mcp_*`（`USER_TABLES`） | 对话与偏好是用户产生的，重置账目不该抹掉 |

- 事务边界：清空与重播各自 `db.commit()`，失败整体回滚，不留半残家庭；
- 自选三张子表没有 `family_id`，按父行 `item_id` 先删（`_WATCHLIST_CHILD_SQL`）；
- **`--purge` 是唯一不重播的路径**：`FAMILY_TABLES` + `USER_TABLES` + `users` + `families` 全删，
  下次 `seed` 会建新 id——只在「演示账户被改乱、要从零重来」时用。

**seed 的身份是 find-or-create**（`_create_identity`）：有同名家庭就复用，`users.id` 不变；
`family_members` 幂等，重复播种不会攒出第二个「本人」。

**硬守卫**（写在代码里，不是写在文档里）：
- `demo_id == 1` → 直接 `SystemExit`（1 是真实主家庭）；
- 家庭名不匹配 `演示账户·200万` → 拒绝删除（防止手滑传错 id）；
- 静态不变量钉在 `test_demo_account_spec.py`：账目清单与保留清单必须严丝合缝、且不得含 `users` / `families` / `agent_session` / `entitlements`（漏一张留孤儿行，多一张删掉账户属性）。

### 5.1 对话记录：一个真实账户该有的样子

`agent_session` 的作用域是 **`user_id`**、不是 `family_id`（`domains/agent/models.py` 注释写明「越权校验唯一依据」）。
所以演示账户的对话记录遵循三条事实，不需要任何特判：

| 现象 | 是不是 bug |
|---|---|
| 演示身份看不到真实账户的对话 | ❌ 不是。跨 `user_id` 天然不可见，与「家庭偏好不共享」（D125）同一取舍 |
| 演示身份第一次进对话页，历史栏是空的 | ❌ 不是。空是因为**还没聊过**；聊完就落库，刷新可见。实测：以 `user_id=5` 建会话 → `GET /api/agent/sessions/` 返回 1 条、详情 200 |
| 以前聊过、重置后不见了 | ✅ **曾是 bug，已修**。旧 `reset` 把 `agent_session` 一起删了；现在默认只清账目并重播，会话与长期记忆不动 |

⚠️ 一个容易踩反的坑：`demoMode.ts::enterDemo()` 的兜底是 `demoUserId || "1"`。
只设 `VITE_DEMO_MODE=1` 而不设 `VITE_DEMO_USER_ID`，演示身份指向**真实用户 1**——
那时历史栏会冒出真实账户的对话（看起来「正常」，其实是串号）。启动参数必须带 id，
`seed` 的输出会打印正确的 `VITE_DEMO_USER_ID`。

---

## 6. 登录：编译期门禁的免登录旁路

后端 `core/auth.py:222-233` **已有** `X-User-Id` 旁路，且只在 `APP_ENV=development` 生效（且优先于 JWT：演示中即使带着真实 token 也不会串号）。本方案不新增后端免登录逻辑，只做两件事：

| 位置 | 改动 | 门禁 |
|---|---|---|
| `frontend/src/router/index.ts` | 演示**身份激活**时跳过 `supabase.auth.getSession()` 的登录分支 | `import.meta.env.DEV && VITE_DEMO_MODE === "1"` + localStorage |
| `frontend/src/utils/http/index.ts` | 演示身份激活时请求头注入 `X-User-Id`（并让位给 X-User-Id，不发 Authorization） | 同上门禁 |
| `frontend/src/views/login/index.vue` | 登录页 dev-only 按钮「演示账户进入」 | `isDemoMode` |
| `frontend/src/layout/components/lay-navbar/index.vue` | 顶栏「演示账户」徽章，点击退出回真实登录态 | `demoActive` |

**双态切换（不需要重启 `pnpm dev`）**：`VITE_DEMO_MODE=1` 只是**能力开关**；是否以演示身份运行由 localStorage（`fm-demo-active-user`）决定——

- 进演示：登录页点「演示账户进入」→ 写 localStorage + reload，此后请求带 `X-User-Id`；
- 出演示：顶栏点「演示账户」徽章，或头像下拉「退出系统」（演示态下同样走 `exitDemo`）→ 清 localStorage + reload，回到 Supabase 登录态。

为什么这样是安全的：`import.meta.env.DEV` 在 production 构建里是**编译期常量 false**，整段分支被 tree-shake 掉；再加 `scripts/check_demo_mode_guard.mjs` 在 CI 里断言「production 配置不得出现 `VITE_DEMO_MODE=1`」「判定唯一出口 demoMode.ts」，双保险。

为什么不建 Supabase 账号（用户已选此路）：不需要在云端留账号，也不依赖网络；代价是演示只能在本地跑——如果后面要对外演示，再补 §6 的可选分支（admin API 建号）即可，两者不冲突。

---

## 7. 验证判据（必须能红）

`verify` 子命令逐条断言（当前 19 条），任何一条不过就以非零退出。实测输出见 §9：

| # | 判据 | 反例会怎样 |
|---|---|---|
| 1 | 演示家庭存在（按名称找，id ≠ 1） | 名称改了 reset 就认不出 |
| 2 | 投资资产合计 ∈ 200 万 ±2%（`total_assets_cny`） | 目标值算错/漏一只持仓 |
| 3 | **持仓浮盈 > 0**：成本 = 均价×份额（balance 类余额即成本，收益记 0），市值走 `market_value_cents`。实测成本 193 万 / 浮盈 5 万 / +2.56% | 权重配回旧剧本 → 浮亏 10.9%，演示第一眼就是绿的，判据必须红 |
| 4 | 落库持仓数 = 20，覆盖 stock/etf/fund/bond/money_fund/bank_wealth/portfolio/bank 八类 | 某类没种上 |
| 5 | 每笔持仓 `compute_anchored_state` 份额 = `positions.quantity`（balance 模式除外） | 直插了持仓 → 断裂 |
| 6 | 对账 pending 差异 = 1（仅那条孤儿买入流水） | 流水与持仓不自洽 |
| 7 | **家庭 1 不受影响**：播种前后对家庭 1 取 count + sum 指纹，必须逐位相等。指纹**不含 updated_at**——价格回写会改时间戳但不改金额，拿时间戳当判据会天天假红 | 隔离失效——这条是 #1982 的机器化版本 |
| 8 | `GET /api/auth/me`（带 `X-User-Id`）返回 `username=demo` | 旁路映射错 |
| 9 | 10 个关键 GET 接口非空：总览 / 资产快照 / 持仓 / 交易流水 / 分红 / 对账差异 / 定投计划 / 组合 / 目标配比 / 自选（用 `app.test_client()` 真跑 HTTP，比直接调服务更接近用户看到的页面） | 某页空白 |
| 10 | 四项 Pro 权益全部 granted，且用运行时同一个 `check_entitlement` 判定 | 高级洞察/风险等页面 403、显示付费墙；自写判据只看 `granted=True` 会漏掉 `expires_at` 过期分支（假绿） |

幂等性不单列判据：`seed` 的第一动作就是 `reset`（找不到演示家庭时是空操作），
连续跑两次 seed 的结果由结构保证；`reset --yes` 是同一个结果（清 + 播 + 验），
`--purge` 才整户清除且**不重播**（留一个空库，下次 seed 从零建）。

spec / reset 的静态不变量（目标合计 = 常量、buys 权重和 = 1、转换目标存在、
重置清单无重复且不含账户级表、拒删家庭 1）钉在 `backend/tests/scripts/test_demo_account_spec.py`。

---

## 8. 已知风险

| 风险 | 处理 |
|---|---|
| 某页面用全表聚合而不带 `family_id`，导致 demo 数字混进真实视图 | 判据 6 兜底；发现即单开卡修那个接口（不是改演示脚本） |
| 行情没同步到最新，`balance` 类以外的持仓估值为空 | `seed` 前预检行情覆盖，缺失则报错并提示先跑 sync |
| 免登录旁路被误开在线上 | 编译期常量 + CI 守卫脚本（§6） |
| 演示数据被用户当真账记进家庭 1 | 账户名带「演示」，且演示模式页面顶部挂横幅（`--app-banner-height` 已有变量） |
| 演示账户被改乱（乱改持仓、资料），想回到干净状态 | `reset --yes`（回到初始状态，保留身份与对话）或 `--purge` + `seed`（连身份重来，`users.id` 会变，前端启动参数要同步改） |

---

## 9. 交付物

```
backend/scripts/demo_account.py             # CLI 入口：seed / reset / verify
backend/scripts/demo/spec.py                # 200 万配置（账户/标的/剧本），纯数据
backend/scripts/demo/store.py               # 名录实读：名称/价格/净值（禁止手写假名）
backend/scripts/demo/seed.py                # 播种（全部走服务层，绝不直插持仓）
backend/scripts/demo/reset.py               # 账目重置（27 张业务表）/ purge 整户清除
backend/scripts/demo/verify.py              # 18 条判据（§7）
backend/scripts/demo/cli.py                 # 子命令编排
backend/tests/scripts/test_demo_account_spec.py  # spec/reset 静态不变量回归（21 条）
frontend/src/utils/demoMode.ts              # 演示模式判定（唯一出口，DEV 编译期门禁）
frontend/types/index.d.ts                   # VITE_DEMO_MODE / VITE_DEMO_USER_ID 类型声明
scripts/check_demo_mode_guard.mjs           # CI：production 配置不得开演示模式（含 --self-check 四态变异）
scripts/tests/check_demo_mode_guard.test.js # 守卫回归网（真实仓库探针 + 3 条沙箱变异）
```

用法：

```bash
# 后端（APP_ENV 必须 development，X-User-Id 才生效）；seed 只需跑一次，之后数据一直在库里
cd backend && APP_ENV=development pdm run python scripts/demo_account.py seed
# 前端：带演示能力开关启动（也可以常开，不影响真实账户使用）
cd frontend && VITE_DEMO_MODE=1 VITE_DEMO_USER_ID=<打印出来的 id> pnpm dev
```

之后在页面里随时切换，无需重启前端：登录页点「演示账户进入」进演示；顶栏点「演示账户」徽章退出，回到 Supabase 真实登录。重置数据与登录无关（`seed` = 清空重播），只影响演示家庭的数据内容。

重置后再次 `seed`，前端刷新即可；不需要重启后端（数据在同一库，连接池无需重建）。
