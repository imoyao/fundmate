---
title: 核心数据模型完整规范（data-model）
---

# 核心数据模型完整规范（data-model）

本文件收录核心数据模型完整规范（原 SPEC 第 5 章），属于**随代码演进**的事实标准。模型字段以 `backend/app/domains/*/models.py` 为准；本节描述关键字段与设计意图。

## 1. 核心数据模型完整规范（原 SPEC 第 5 章）

### 5.1 positions 可交易持仓资产

核心存储用户股票、基金、ETF 持仓，记录成本、数量、配置目标、归属账户，是收益计算、配置分析的核心数据源。关键字段：symbol、symbol_norm、name、market、asset_type、account_name、quantity、avg_price、current_price、confirm_date、allocation、snapshot 相关审计字段。

**精度规范**（v4.4）：`quantity` 为 Integer，存储最小份额单位（份×10000）；`avg_price` 和 `current_price` 为 Integer，存储分（元×100）。所有读写通过 `Money` 工具类转换。

**symbol 形态与身份（#1662 / 决策 D35 + D36）**：

| 字段 | 角色 | 形态 | 例 |
|---|---|---|---|
| `symbol` | **对外展示**形态 | 按 venue 分述：场内 `{MARKET}{CODE6}`、场外**裸 6 位码** | `SH600519` / `004369` |
| `symbol_norm` | **身份**形态（唯一约束挂它） | `{VENUE}:{venue 规范形态代码}` | `EXCHANGE:SZ159915` / `OTC:004369` / `NO_VENUE:MGR_xxx` |

- 两者都由 `backend/app/core/venues.py` 唯一决定（禁止各模块自行拼 / 剥前缀）；身份构造见 `core/symbol_utils.symbol_identity(symbol, asset_type, venue=None)`，落库前由 ORM `before_insert` / `before_update` 事件自动填充。
- 唯一约束：`uq_positions_ledger_symbol`（**字面量** `(ledger_id, symbol)`，历史遗留、保留）+ `uq_positions_ledger_symbol_norm`（**身份** `(ledger_id, symbol_norm)`，`#1677` 新增）。后者挡住 `SZ004369` / `sz004369` / `SZ004369` 这类写法变体 —— 字面量约束挡不住，那是「同一基金两行」的根因。
- 完整形态约定见 [`conventions.md`](./conventions.md) §2.7；一致性由 `scripts/audit_symbol_venue_conformance.py` 守卫。

### 5.2 transactions 交易流水

存储每一笔买入、卖出、分红、定投记录，保留 position_name、account_name 快照。新增 `symbol` 字段作为资产代码快照（不可更改），新增 `asset_type` 字段作为资产类型快照，用于过滤和统计。目的：持仓删除后，历史流水不丢失，保证复盘数据永久可追溯。

| 字段 | 类型 | 说明 |
|------|------|------|
| symbol | String(30) | 资产代码快照，不可更改，用于关联查询和盈亏曲线 |
| asset_type | String(20) | 资产类型快照，用于过滤和统计 |
| position_name | String(100) | 持仓名称快照 |
| account_name | String(100) | 账户名称快照 |

**精度规范**（v4.4）：`price`、`amount`、`fee` 为 Integer，存储分；`quantity` 为 Integer，存储最小份额单位。

### 5.3 assets 通用资产负债表

承载全量非交易资产与负债，是资产全景视图的底层支撑。核心区分：amount（用户原始录入正数）、signed_amount（系统计算唯一统计字段）。负债统一归入此类，不进入持仓体系。

**精度规范**（v4.4）：`amount` 为 Integer，存储分。

### 5.4 金融元数据体系

securities、funds、fund_companies、managers、fund_managers、daily_worth 全套基础金融数据，支撑搜索、行情刷新、净值获取、持仓穿透。

**精度规范**（v4.4）：`daily_worth.unit_nav` 和 `acc_nav` 改为 `DECIMAL(18,6)`，避免浮点误差。

#### 5.4.1 基金公司主数据（fund_companies）语义与不变式

**表定位**（market 域）：`FundCompany` 承载基金公司主数据，东财链路提供基础身份、AMAC 链路提供权威全称。

| 字段 | 语义 |
|------|------|
| `code` | 东财 `jjjz_gs` 8 位代码 |
| `name` | **简称**（界面默认展示） |
| `full_name` | **AMAC 权威全称** |
| `register_addr` / `office_addr` / `website` / `phone` / `is_active` | 来自 AMAC |

> 死表 `fund_management_companies` 已并入本表并 DROP，禁止再登记或引用。

**写入权归属（硬约束）**

- **唯一写入口**：`services/sync/company_resolver.get_or_create_fund_company()`，由 4 个同步 job 共用。禁止各 job 自行构造 `FundCompany(name=...)`。
- 配套函数：`normalize_company_name` / `company_business_family` / `match_fund_company`。
- **不变式**：全仓**只有 1 处**写 `fund_companies.name`（建行时，无 UPDATE）→ 同步只建行、绝不改存量行；形态修复必须走显式脚本。
- 字段写权分离：`name` / `code` / `scale` 归东财链路；`full_name` 与 AMAC 字段**仅 AMAC job 写**。

**身份解析（`resolve_company_identity()`）**

返回「（东财 code, 东财简称）」，匹配顺序：手动映射 → 东财原文名精确 → **归一化名 + 业务族**。

> **归一化键必须带业务族**：东财名录含券商资管，若只按名称归一，会让「招商基金」与「招商证券资管」（同为键 `招商`）互相取错 code。

**归并规则**

- 简称行与全称行的**名称键永远收敛不了**（中邮 / 东方红 / 中银 / 浦银），典型形态是「简称行持经理、全称行持基金」。
- 因此归并**必须用 code 兜底**；合并时须把冗余行的 AMAC 字段提升到规范行，否则会随冗余行 DROP 一起丢失。

**与持仓链路的衔接**

- E 账户导入**以 6 位基金代码定身份**；导入文件中的「基金名称」只落 `positions.name`（纯展示），「销售机构」经 `source_broker` 路由到 `sales_institution_id`。
- **持仓 → 公司**链路：`positions.symbol → funds.fund_code → funds.company_id → fund_companies`，**不经过 fund_manager**。

**已知设计态与遗留**

- `position_import_meta.fund_manager` **全为 NULL 属设计使然**（影子记录的唯一匹配键 + 部分索引；归因到渠道后按设计置 NULL）。原值不可回溯（已扫遍 16 个库与备份）→ **「补 fund_manager FK」一项应取消**。
- `fund_list_job` 对 `company_id` 的贡献**恒为 0**：`ak.fund_name_em()` 不返回公司名，其公司处理分支为死代码，且该 job 只增不改（docstring 谎报，见 #1402）。这是公司覆盖率仅 11% 的成因。
- #1386 遗留：`中科沃土基金管理有限公司` 占位行**已拍板保留**；`国联证券资产管理` / `众盈基金` 无 AMAC 全称可用。
- **直销 vs 代销**：基金管理人直销自家产品无需另行取得销售牌照（证监会令第 175 号第八条）→ **直销 = 基金公司本体**；独立成行的是基金公司设立的销售子公司（9 家）。当前**不建**「销售机构 ↔ 基金公司」关联表。

**相关符号命名空间**：基金经理 `MGR_<mgr_code>`，投顾组合为平台原生码（`ZHxxxx` / `CSIxxxx`）。回查须**大小写不敏感**——实测 `managers.mgr_code` 存小写，等值匹配必漏查。

### 5.5 自选关注体系

分组、标签、资产关联、异动提醒、清仓持仓快照，支撑用户自定义资产监控体系。

### 5.6 数据分析扩展模型

price_history 历史行情、benchmark_indices 基准数据、user_preferences 用户偏好、review_notes 复盘笔记，为年化、回撤、对比回测提供数据底座。

### 5.7 代码标准化工具

所有市场代码统一归一化，自动识别沪/深/港/美基金代码，统一格式后再请求数据源，避免多格式导致的数据丢失。**注意：基金代码（6 位纯数字且 asset_type=fund）不进行标准化，直接保留原代码。**

### 5.8 费率与规则模型

#### 5.8.1 purchase_rules（申购费率规则）

存储按金额区间的申购/认购费率阶梯。关键字段：start_quota（起始金额，包含）、end_quota（结束金额，不包含，NULL 表示正无穷）。**精度规范**（v4.4）：`start_quota`、`end_quota` 为 Integer，存储分。

#### 5.8.2 redeem_rules（赎回费率规则）

存储按持有天数区间的赎回费率阶梯。关键字段：start_day（起始天数，包含）、end_day（结束天数，不包含，NULL 表示正无穷）。

#### 5.8.3 fee_ratios（基金费率关联表）

关联基金与费率规则，存储具体费率值。关键字段：fund_code、fee_type（purchase/redeem/management/custody/sales_service）、rate（费率百分比；场外运作费用与申购/赎回同为百分数口径，写库除以 100）、fee_amount（固定金额，与 rate 互斥）、purchase_rule_id、redeem_rule_id。**精度规范**（v4.4）：`rate` 改为 `DECIMAL(10,6)`，`fee_amount` 改为 Integer 存储分。

**设计要点**：

- 相同区间的规则被多只基金复用，减少冗余。
- 创建规则前先查询是否已存在完全相同的规则，存在则复用，不存在则新增。
- 修改规则时检查引用计数：引用数 > 1 时创建新规则，引用数 = 1 时可原地修改。

### 5.9 基金表新增字段

- `is_active`：是否参与净值同步，默认 True。连续失败 3 次后自动标记为 False。
- `last_nav_check`：最后一次净值检查时间。
- `nav_fail_count`：连续获取净值失败次数。
- `pinyin_abbr`：拼音首字母简拼（仿天天基金规则），用于搜索。
- `equity_position` / `equity_position_period`：近似股票仓位（%）及其对应报告期。口径为
  **行业配置合计**（非「前十大之和」），详见 §5.16。

### 5.10 货币基金独立净值模型

#### 5.10.1 money_fund_daily_worth（货币基金每日万份收益）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | Integer | 主键 |
| fund_code | String(6) | 基金代码 |
| date | Date | 日期 |
| nav_per_10k | **Integer** | 万份收益（分） |
| annual_return_7d | Float | 七日年化收益率（暂不计算），精度校验 round(value, 4) |

**万份收益计算**：从 `xalpha.mfundinfo().price` 的累计净值反向计算 `(今日累计净值 - 昨日累计净值) × 10000`，四舍五入保留 4 位小数。

**设计原因**：

- 货币基金无单位净值概念，与普通场外基金的数据结构完全不同。
- 混合存储会导致字段语义混乱，影响后续收益率计算和统计。
- 独立建表可复用普通基金的去重、分批写入等基础设施。

**精度规范**（v4.4）：`nav_per_10k` 改为 Integer 存储分。`annual_return_7d` 保留 Float，但写入前强制 `round(value, 4)` 控制精度。

### 5.11 投资组合 (Portfolio)（目标态设计定稿 2026-08-24，D20；分期实施中）

**设计定位**：回答"我的钱按什么策略投资"。组合是**持仓级**概念：用户按投资目的（稳健/进取/养老等）将持仓划入不同组合，与渠道解耦——同一账户（如支付宝）内的持仓可分属不同组合。与 Ledger（账户：钱放哪里）和 Allocation（五笔钱：风险等级）互补。

**核心约束（D20 修订，废除旧「不拆分持仓」约束）**：

- 组合成员 = 持仓：一个持仓最多归属一个组合（多对一）；同一账户内的持仓可分属不同组合。
- 账户绑定降级为「默认组合」：`ledgers.portfolio_id` 语义 = 新建持仓未显式指派时的继承默认值，不再是组合成员资格的判定依据。
- 渐进暴露，默认隐藏入口，不侵入记账主流程（不变）。

**三层 XIRR 口径**：

| 层 | 口径 | 状态 |
|----|------|------|
| 持仓 XIRR | 单持仓现金流归因 | ✅ 已实现（`calculate_position_xirr`） |
| 账户/Ledger XIRR | 账户现金流合并 | ✅ 已实现（performance 域） |
| 组合 XIRR | 组合内持仓的现金流归因（分红/费用/内部划转规则见实施计划） | 📦 二期；过渡期组合详情页 XIRR 区块隐藏，避免展示旧口径数字 |

#### 5.11.1 portfolios 表（已实现，字段不变）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | Integer | 主键 |
| name | String(100) | 组合名称（必填） |
| description | String(500) | 组合描述 |
| purpose | String(200) | 投资目的，如"养老金"（原 Objective 概念降级并入） |
| target_return | Numeric(5,2) | 年化目标收益率（%） |
| target_amount | Numeric(15,2) | 目标金额 |
| target_date | Date | 目标日期 |
| benchmark | String(50) | 基准指数（如 CSI300） |
| is_deleted | Boolean | 软删除标记（默认 False） |
| created_at / updated_at | DateTime | 时间戳 |

> 注：原计划中的 `risk_level` 字段已移除，`purpose` 已能表达风险偏好，避免概念重叠。

#### 5.11.2 持仓与账户的组合绑定（✅ 已实现：一期归属 + 二期收益口径）

| 表.字段 | 类型 | 说明 |
|--------|------|------|
| `positions.portfolio_id` | Integer (FK)，nullable | 持仓所属组合；NULL = 继承账户默认组合（✅ 已实现，存量回填 = 所属账户的组合） |
| `ledgers.portfolio_id` | Integer (FK) | 语义调整为「默认组合」：新建持仓未显式指派时继承；`ON DELETE SET NULL`（已实现） |
| `ledgers.linked_cash_ledger_id` | Integer (FK) | 关联的现金账户（仅 stock/fund 类型可用），`ON DELETE SET NULL`（已实现，不变） |

**注**：原计划添加的 `objective` 字段已移除，语义与 `Portfolio.purpose` 重叠，精简模型。

**聚合口径变更（一期）**：组合持仓聚合从「按关联账户取全部持仓（历史实现按 `account_name` 字符串匹配，存在改名断链/重名串仓隐患）」切换为「按 `positions.portfolio_id` 直接归属」，账户名匹配隐患随一期修复。

**组合可见性（D20 二期 A0，2026-10-29）**：组合**不要求先关联账户**。只要存在显式 `positions.portfolio_id` 指向该组合，组合详情即可见；`ledger_ids` 为空时只失去「继承路径」与「账户级资产（现金）」，不再整块返回空。历史实现 `if not ledger_ids: return []` 会让「成长组合」这类不绑账户的组合彻底看不见——而 `ledgers.portfolio_id` 是单值，一个账户只能有一个默认组合，绑不了第二个。

**收益口径（D20 二期 A1，2026-10-29）**：组合 XIRR 的市值与现金流统一按持仓归属取（显式 `portfolio_id` 优先，未指派继承账户默认组合），**组合口径恒为持仓口径**：买入 = 投入，卖出/分红 = 回收，入金/出金（L1）不进组合现金流。D67 曾定的「有入金走账户口径 / 无入金降级」随「组合 = 账户集合」前提作废。取持仓算现金流时**不筛** `quantity > 0`——已清仓持仓的历史流水仍属本组合；市值端只统计 `quantity > 0`。详见 `decisions.md` D71。

#### 5.11.3 策略标签（持仓风格分析）（2026-12-01 下线）

**结论：整页与两张表已删除**，本节保留结论，防止后来者按旧稿重造一遍。

下线依据是 `data-strategy.md` 的准入四问在真实库上答不出前三问：

| 问 | 实测答案 |
|---|---|
| 谁在用 | 真库 8 条绑定里 7 条 `position_id`（3~9）指向已删持仓，有效覆盖 **1/258** |
| 什么场景 | `PositionStrategyTag` 只被 `build_strategy_overview` 读、只被标签接口写，二者都只服务 `/asset/tags` 这一页；打标签的唯一入口也在这页 ⇒ **闭环孤岛** |
| 缺了会怎样 | 零影响：L1 持仓 / L2 收益都不在这里，「分组看持仓」由投资组合承接（可加总、能算 XIRR） |
| 成本 | 1506 行代码 + 2 表 + 8 接口，换 1 条有效绑定 |

更根本的原因：标签是**多对多**，各组不可加总、不参与收益率——而用户唯一会问的问题
「哪类钱在赚钱」被这个结构本身排除，页面只剩「换一种切法看同一批行」。

删除内容：`strategy_tags` / `position_strategy_tags` 两表（迁移
`migrate_drop_strategy_tag_tables`，先清孤儿再 DROP，幂等）、`domains/strategy/views.py`、
`services/strategy_service.py`、`/asset/tags` 页与全部标签接口。
`/api/strategy/` 前缀下的**目标配比（allocation）与策略引擎（engine）保留**，它们是独立子包。

> 若要重做「按自定义维度分组看持仓」，先答三问，并把维度接到**可加总**的聚合上
> （标签内持仓单独算 TWR / 按市值权重分摊重复归属），否则仍是清单而非分析。

### 5.12 账户类型与资产归属规范（v4.3.1 基线；账本模型以权威文档为准）

> **账本数据模型唯一权威说明**：账户结构、`ledger_type`/`channel_category` 正交、`sales_institution_id`、
> `external_account_code`、`frontend_app`、`is_aggregation` 等字段语义，一律以
> `docs/working-notes/ledger-channel-category-redesign-2026-08-28.md` 为准。本节仅保留"资产归属规则"这一通用约定。

#### 5.12.1 账户类型定义（基线，语义以权威文档对齐）

系统账户类型标识（`ledger_type`，内部资产类键，用户不可见）沿用以下集合；其**用户可见分组**由
`channel_category` 承载（如微众银行 `ledger_type=fund` 但 `channel_category=bank`）。详见权威文档 §2。

| 类型 | ledger_type 标识 | 含义 | 示例 |
|------|------|------|------|
| 银行账户 | `bank` | 银行机构下的资金账户，承载活期、货基、理财、该行购买基金等 | "微众银行" |
| 证券账户 | `stock` | 券商账户，承载股票、ETF、可转债等交易所资产 | "华泰证券""银河证券" |
| 场外基金平台 | `fund` | 独立基金销售平台，承载场外公募基金 | "支付宝基金""天天基金" |
| 实物资产 | `property` | 房产、车辆、黄金、收藏品等非金融资产 | "家庭房产" |

> 同一机构可因"外部资金账户"（`external_account_code`）不同拆为多个物理账本（如银河证券普通账户 vs 两融账户）；
> 同一账本可持有多种 `asset_type` 持仓。详见权威文档 §1 / §2.5 / §6。

#### 5.12.2 核心规则（硬规则，无智能判断）

1. **同账户内操作**：用户在同一个 `bank` 账户内记"买入理财"，系统视为**资产形态转换**（活期→理财），不生成出入金流水。
2. **跨账户操作**：资金离开当前账户时，用户必须使用"转账"操作关联两个账户，系统生成标准转账流水。
3. **用户自主决策**：系统不判断"银行体系内外"。用户通过选择账户和操作类型，自然决定资金流向规则。

#### 5.12.3 银行渠道买基金的归属

用户通过银行 App 直接购买的基金（钱未离开银行卡），持仓直接记录在该银行卡账户下，不单独创建 `fund` 账户。交易记录的 `source` 字段标记购买渠道（如"招商银行"）。

#### 5.12.4 交易类型（固定，不膨胀）

`bank` 账户仅支持 5 个通用操作：`存入活期` / `取出资金` / `买入理财` / `赎回理财` / `转账`。

用户选择"买入理财"后，自由输入：资产名称（如"朝朝宝"）、资产类型（从 6 个通用标签中选择）、金额。

#### 5.12.5 资产类型标签

> **现状核查（2026-11-19）**：下列 6 个标签在代码中**从未存在**（全仓 `定期理财` / `活期存款` 仅命中本文与一处基金业绩基准文案）。
> 实际生效的口径是 `core/asset_types.py` 的 `ASSET_TYPE_LABELS`——其中 `bank`=银行存款、
> `bank_wealth`=银行理财是两个品类（前者保本计息，后者不保本进投资收益）。
> 本节保留为历史设计描述，待 #931 收尾时统一清理，**不要按本节实现**。

预设 6 个通用标签：`活期存款` / `货币基金` / `定期理财` / `债券基金` / `股票基金` / `混合资产`。用户可在设置中手动新增自定义标签（如"黄金积存"），系统不自动新增。

#### 5.12.6 防错提示原则

仅对不可逆操作（删除账户、删除持仓、大额转账）进行二次确认。日常记账操作不弹出"你是不是想选另一个操作"类提示——用户选什么就执行什么。

### 5.13 乖离率（BIAS）数据模型（新增，v4.5.9）

乖离率模块为独立技术指标，支持申万一级行业、宽基指数、ETF、场外基金、股票等多种品种类型，采用刘晨明减法版乖离率算法：`BIAS = (ln(close) - EMA20(ln(close))) × 100`。

乖离率计算结果统一存入 `market_multi_items` 表（与温度模块共享），不独立建表：

| 字段 | 类型 | 说明 |
|------|------|------|
| `source` | String(30) | 固定值 `'bias'` |
| `item_type` | String(30) | 品种类型：`industry` / `index` / `etf` / `fund` / `stock` |
| `item_code` | String(20) | 品种代码（如 `801120.SI` 为申万一级行业代码） |
| `item_name` | String(50) | 品种名称 |
| `data` | JSON | 乖离率数据：`{bias, label, position, position_label, close, ema20, data_date}` |
| `collected_at` | Date | 数据日期 |

**品种列表**：

- 31 个申万一级行业（代码格式 `801XXX.SI`）
- 6 个宽基指数（沪深 300、中证 500、创业板指、科创 50、上证 50、中证 1000）
- 用户持仓/自选品种（动态获取，不写入静态配置）

**计算频率**：午间（12:00）一次 + 盘后（15:30）一次

**数据保留**：30 天（乖离度为短期技术指标，超过 30 天的数据对当前判断无参考价值）

**信号阈值**（刘晨明/广发策略）：

| 乖离率值 | 信号标签 |
|----------|----------|
| ≥ 15% | 极度高位(止盈) |
| ≥ 5% | 高位区(绿卖) |
| ≥ -5% | 中性区 |
| < -5% | 低位区(红买) |

### 5.14 温度模块三表设计（新增，v4.5.9）

温度模块采用三表设计，已全量落地：

| 表名 | 用途 | 数据保留 |
|------|------|----------|
| `market_single_values` | 单值指标（综合温度、恐贪指数、股债性价比、成交额等） | **永久** |
| `market_composites` | 复合指标（集思录估值指标、自算估值分位、二鸟说手抄报） | **1 年** |
| `market_multi_items` | 多维列表数据（乖离率、行业拥挤度、热门赛道拥挤度、Wind 估值） | **1 年** |

### 5.15 分红与股息（新增，源 #872 / 决策 D41）

**分红事件本身没有独立表**——这是本期刻意的取舍：现金分红 / 红利再投资 / 送股 / 红利税的事实来源已经是
`transactions`（列名 `type`，属性名 `txn_type`），再建一张事件表等于同一事实存两遍，必然出现
「流水有、事件表没有」的漂移。统计口径的唯一出口是 `services/dividend/dividend_service.py`。

| `transactions.type` | 含义 | 金额落点 |
|---|---|---|
| `dividend`（无配对 `buy`） | 现金分红 | `amount` = 分红金额（分） |
| `dividend`（同 `link_group_id` 有 `buy`） | 红利再投资的分红入账 | `amount` = 分红金额；份额在同组 `buy` 流水 |
| `dividend_tax` | 红利税 | `amount` 为**负值**（展示取正） |
| `split` | 送股 / 拆分 | `amount = 0`，只增份额、只计事件数 |

> 判据注意：红利再投靠「同 `link_group_id` 存在 `buy` 流水」识别，**不是**靠
> `link_group_id` 非空（那是通用配对列）；`txn_type='dividend_reinvest'` 从不落库。
> 债券兑付 `bond_redeem` 不计入分红统计（还本付息不是股息收入）。

本期新增的**唯一**一张表是本域的用户私有配置：

| 表名 | 归属域 | 字段 | 不变式 |
|------|--------|------|--------|
| `dividend_targets` | user | `id / family_id / target_yield_pct(Numeric(6,2)) / notes / created_at / updated_at` | 一家庭一条（`uq_dividend_target_family`）；逐持仓的**实际**股息率实时从流水算、**不落库** |
| `notifications` | user | `id / family_id / level(P0\|P1\|P2) / category(strategy\|watchlist\|system) / title / body / dedup_key / source_type / source_key / is_read / read_at / created_at / updated_at` | 家庭级（一人已读即家庭已读）；`(family_id, dedup_key)` 唯一（`uq_notification_family_dedup`）保证幂等与「一天至多一条」。**本表不生产消息**，由各业务域调 `notification_service.emit_many` 写入 |

口径（详见 `decisions.md` D41）：股息率 =（现金分红 + 红利再投 − 红利税）/ 当前持仓成本；
`totals` / `by_year` 走**全量流水**口径（含已清仓与孤儿分红），`portfolio` / `holdings` 走**在管持仓**口径；
分母非正返回 `null` 而非 0。API 见 `api.md`（`GET /api/dividends/summary/`、`PUT|DELETE /api/dividends/target/`）。

### 5.16 基金持仓明细与行业配置（新增 2026-09-30，源 #870）

两表都是**报告期快照**，不是日期序列：东财只提供报告期粒度（`季度`），**没有**任意日期查询接口。
版本键统一用 `report_period`（如 `2026Q2`），不用日期。

| 表名 | 域 | 唯一键 | 来源 |
|------|-----|--------|------|
| `fund_holdings` | market | `(fund_code, report_period, holding_basis, stock_code)` | 东财基金档案-投资组合（ccmx） |
| `fund_industry_allocs` | market | `(fund_code, report_period, industry_code)` | 东财 `api.fund.eastmoney.com/f10/HYPZ/` |

**为什么 `holding_basis` 进唯一键**：季报（Q1/Q3）只披露前十大，半年报/年报（Q2/Q4）披露全量
（东财服务端硬上限 100 条）。两者**并存落库、不做单值覆盖**——一旦合并成单一口径，季报期数据就会
"凭空缩水"，被误读成大幅减仓。取值 `full` / `top10`。

**为什么行业配置独立成表**：值是「占净值比例」而非持仓数量，分类体系也与个股不同。`scheme` 标记体系
——东财同一端点**混用两套且不做任何标记**：境内股票走证监会门类（`csrc`，单字母 A~S），港股等走
GICS 板块（`gics`，两位数字）。两套体系语义不重叠（GICS 的「非必需消费品」在证监会门类里并入
「制造业」），**聚合时必须按 `scheme` 分区各自求和，禁止跨体系相加**，否则会得出两者同级并列的荒谬结论。

**`funds.equity_position` 的口径自本表起改为「行业配置合计」**，并新增 `equity_position_period`
记录对应报告期。理由：

- 「前十大之和」对分散型基金系统性低估——实测 `005827` 前十大 38.95% vs 全量 76.43%（偏差 −37.5pp）、
  `000001` −36.2pp、`110022` −19.6pp；
- 证监会要求季报**也**披露行业分类比例（个股只要求前十大），故**行业层在任何报告期都是全量口径**、
  不随报告期跳变；实测与持仓全量合计交叉吻合到小数点后两位（110022: 87.18% vs 87.19%；
  005827: 76.42% vs 76.43%）；
- 无源数据时**不覆盖原值**——明细是源、标量是派生，无源即不派生，不用 0 掩盖缺失
  （部分 QDII 无行业配置数据，写 0 就是假数据）。

> ⚠️ **口径边界**：`equity_position` 是**直持股票**口径。ETF 联接基金（如 `000961`）该值仅 ≈2%——
> 它持有的是 ETF 份额而非股票，其股票暴露需先经 `channel_links`（ETF↔联接）落到 ETF 再穿透。

**已知上限**（不可对外宣称"全量穿透"）：个股明细最多覆盖前 100 大持仓（半年报/年报）或前十大（季报）；
**行业层不受此限**。

调度：`fund_position` 已注册进本机调度，但 cron 是**每周一次**（周一 23:00）而非每日——持仓是季报数据、
日变更量恒为 0，每日跑只浪费外部请求并叠加东财限流风险（#1403 的原始形态）。

### 5.17 区间收益 vs 基准指数同期口径（新增 2026-10-23，源 #2134）

**唯一实现**：`services/analytics/benchmark_excess.py`（端点 `GET /api/summary/benchmark-excess/`，
前端两处容器 `portfolio/detail.vue` / `LedgerDetailOverview.vue`）。三条口径与服务 docstring
互为镜像，**改一处须同步另一处**：

1. **scope 区间收益率 `range_rate`**：一律复用 `pnl_calendar.build_daily_pnl_series`
   （= 区间盈亏 ÷ 区间前一天净资产，%）——**唯一口径，前端禁止二次计算**。
   - 账户级 / 家庭级直接取引擎返回值；组合级 = **Σ成员区间盈亏 ÷ Σ成员区间前一天净资产**
     （成员各自走同一引擎，分母取引擎 payload 的 `range_baseline` 字段——#2134 起新增，
     与 `range_rate` 的分母同源）。**不是**成员收益率做平均（平均无视资产规模：
     10 万跌 50% 与 1 千涨 50% 平均出 +25% 是错数）。
2. **「同期」= 同一区间 `[start, end]`**（#2134 拍板口径）：指数侧取 `index_daily` 在区间内
   **首、末两个可得交易日收盘**之比 − 1。降级条件（任一命中 → `range_return=null`，不造 0）：
   - 区间内不足 2 个可得收盘点（`index_insufficient_data`）；
   - 首 / 末点距区间边界 > **7 天容差**（`coverage_start_insufficient` /
     `coverage_end_insufficient`——该指数在区间边界没有报价，涨跌幅覆盖的不是整段；
     7 天吸收周末与节假日，也拦得住「2015 年查 2019 年才上市的科创50 拿 2020 年涨幅冒充」）。
   响应带 `bench_start_date` / `bench_end_date`，供复核实际取数首末日。
3. **超额 `excess_return` = range_rate − 指数区间涨跌幅**（百分点）；任一侧为 null → null，
   前端显示「--」。清仓周期的「同期基准」不走本节（清仓明细表已死列，周期级走
   `cleared_cycles` 活算，见 #2131）。
4. **`range_rate` 的失真下限（`baseline_not_representative`）**：本口径是**简单区间
   收益率**（区间盈亏 ÷ 区间前一天净资产），只有当分母代表「这段时间的资本规模」时
   它才叫收益率。区间起点净资产被入金稀释到极小时比值会被放大到无意义量级——真库
   实测家庭**全期**窗口（2020-08-29 起）期初净资产仅 **519.38 元**、区间盈亏
   −53054.60 元 ⇒ `range_rate=-10214.99`，流进 `excess_return` 就成了
   「跑输 10199 个百分点」的假结论（agent 会原样说给用户）。故 `range_rate < -100`
   ⇒ 降级 `null` + `baseline_not_representative`，**超额与逐日曲线一并降级**
   （不拿两个不可比基期的数相减，也不让曲线末点与单值打架）。下限取 **−100%**
   而不对称设上限：无杠杆多头口径下亏损不可能超过期初净资产的 100%，而 +N% 是
   可能真发生的（长期 10 倍），给上限设闸会把真实暴涨判成脏数据。
   `range_baseline` / `range_pnl` 等事实字段仍如实回填，供复核降级原因。
5. **区间档位只有一份真相源（#3107）**：档位集合与「档位 → 起止日」的换算全在
   前端 `frontend/src/utils/chartRange.ts`（近1月/3月/6月/1年/2年/3年/5年/今年来/成立来），
   控件是 `components/ChartRangeTabs`（`SegmentedControl` + 「更多」下拉）。组件里
   **不得再出现天数常量**——此前超额走势写死 90 天、资金流动写死 180/365/1095、
   收益归因自带 `1m/3m/ytd/1y/all` 五档枚举，同一个「近1年」在三处落在不同起点。
   - 「成立来」发 `start_date=inception` 哨兵：由后端按**作用域**解析最早资金流水
     （`services/analytics/excess_range.resolve_scope_start` → `scope.first_investment_date`，
     含出入金），无流水时回落 `end − 90 天`；响应里的 `start_date` 回写解析出的
     **实际起点**，前端据此提示「（自 X 起）」——不靠前端先查首笔再发第二次请求
     （冷启动鸡生蛋）。
   - 区间值由页面持有并同时喂给指标卡与曲线（`v-model:range`）：**曲线末点 ≡ 卡片单值**
     是硬约束，两处各存一份区间迟早对不上。
6. **组合级成员规范化（#3107）**：`baseline is None` 有两种完全不同的成因，处置不同：
   | 形态 | 判定 | 处置 |
   |---|---|---|
   | 清仓后闲置的成员（持仓数 0） | 区间内没有任何持仓 | **剔除**（贡献恒 0） |
   | 区间中途才加入的成员 | 存在性证据不早于区间首日 | **基线归 0**（期初资产就是 0） |
   | 真缺口（老成员缺净值 / 缺价日 / 流水与持仓错配） | 其余全部 | 原样保留 ⇒ **整组降级**（不拿部分成员冒充整组） |
   存在性证据取两种里**更早**的那个：买入流水日 `first_txn_date`，或持仓锚点
   `positions.snapshot_date`——账本 21 是「30 笔导入持仓 + 21 笔分红 + 零买入流水」，
   `first_txn_date` 恒 None，只看流水会把它永久拖成 `baseline_missing`。两种证据都没有
   ⇒ 不猜、继续降级。组合收益率 = Σ成员区间盈亏 ÷ Σ成员期初净资产，新成员对分母贡献 0
   是数学结果，不是补 0。
7. **长区间的成本必须前移到运维动作（#3107）**：逐日序列是懒物化
   （`pnl_daily_snapshots`），首次查长区间会把整段历史现算——真库实测近5年 50.1s /
   成立来 76.4s，而前端全局 timeout 是 10s ⇒ **点长档必超时**，超时又把请求连同物化
   写入一起中断（永远学不会）。上线 / 换库后**必须先跑**
   `python backend/scripts/backfill_pnl_snapshots.py --apply`（幂等，只写物化表）；
   请求内再用 `core/request_memo` 复用与成员无关的家庭级派生查询（**默认关闭**，
   只在上下文内生效）。同一份数据只允许**一个所有者**：卡片与曲线曾各自请求同一端点，
   切一次档后端把同一个聚合计两遍（真库 3.06s + 5.80s），现由页面取一次、props 下发。

**基准选取链**（`resolve_benchmark_code`，降级一律不顶替）：

| 顺序 | 条件 | 结果 |
|---|---|---|
| 1 | scope 持仓含非 `CN_A` 市场（`CN_HK` / `US` / `CRYPTO` 及未识别值） | `null` + `non_cn_a_holdings`（宽基表没有对应序列，拿沪深300 代表港美持仓是造数） |
| 2 | `Portfolio.benchmark` 非空 | 按 code / 中文名 / 别名（`CSI300`/`CSI500`/`HS300`/`ZZ500`…）归一到 `bias/constants.BENCHMARK_INDICES`；**认不出（恒生/标普…）→ `null` + `unrecognized_benchmark`** |
| 3 | 空（组合未设 / 账户级无此字段） | 默认 `000300.SH` 沪深300 |

> `BENCHMARK_INDICES` 是映射**唯一真相源**；`benchmark_excess._BENCHMARK_TEXT_ALIASES`
> 只是 text→code 的归一化糖，归一结果必须落在 `BENCHMARK_INDICES`——**不是第二份指数映射表**。

**数据准入**：零新增表、零新增外部请求——指数序列复用 `index_daily_job` 已同步的
`index_daily`（公开市场数据、已在本地库）。

### 5.18 收益归因（pnl-attribution，派生口径，源 #2135）

**不新增任何表 / 列**——区间收益归因是 pnl 日历引擎的派生视图，端点
`GET /summary/pnl-attribution/`（`start_date` / `end_date` 必填缺省同日历；`ledger_id` 与
`portfolio_id` 互斥，同时传 400 / `error_code 1001`）。

- **唯一口径**：与 `build_daily_pnl_series` 的月合计走**同一次** `_compute_days` 遍历、同一条
  基准推进（`prev_level` 与 `prev_total_pnl` 同条件冻结）、同一套状态门控；日历主路径
  `attribution=None` 零额外分配、零行为变化。故同窗全现算下
  **`Σ positions[].pnl ≡ month_total` 由构造保证**，不是对账出来的——不存在第二套算账。
- **强制全现算**（`loop_start = start`，不读不写物化行）：物化只有日级 `daily_pnl`，没有逐持仓
  水平值；从日级差分反拆品种不可逆（同日多品种一涨一跌互相抵消）。
- **门控三则**：`daily_pnl is None` 的日不折（与月合计同口径）；全建仓强制 0 日不折（其逐笔原始
  差分之和 = −prev_total_pnl，与强制值不等，照折破坏 Σ）；建仓水平值经 `day_opening_level`
  剔除（「今天新出现的」不是「今天赚的」）。
- **已实现含在水平值内**（`level = 市值 − 成本 + 累计已实现`，`transactions.realized_pnl` 单位为分）：
  区间内部分清仓的品种不丢失贡献。
- **响应**（`ApiResponse` 信封）：`total_pnl`（元；整窗无可算日 = **null** 不造 0——0 会被读成
  「没赚没赔」）、`positions[]`（pnl + pct，`|pnl|` 降序；**pct = pnl ÷ |区间合计| × 100**，
  符号恒随 pnl、不随合计方向翻转；合计为 0 时 pct = null 不是 0%）、
  `categories[]`（asset_type 聚合）、`unpriced_positions[]`（整窗无价，**不进合计**，前端折叠提示）、
  `has_any_computable`。
- **组合口径**与 `portfolio_service.build_portfolio_holdings` 一致：持仓显式 `portfolio_id` 归属 +
  成员账本（`Ledger.portfolio_id`）继承归属，显式覆盖继承。
- **已知边界**：引擎「部分清仓抹浮盈」的既有口径怪癖不在本卡范围（归因镜像同门控故 Σ 仍成立，
  单品种数值与经济真相的偏差沿用引擎口径，另行开卡登记）。
