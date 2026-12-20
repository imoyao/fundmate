---
title: 技术债务与开口项明细（tech-debt）
---

# 技术债务与开口项明细（tech-debt）

> 🔒 **状态权威（2026-11-10 治理）**：本文件自本节起降级为**历史归档**，只保留「发现过程 / 决策依据 / 实测证据」，**不再承载债务状态**。
> STATUS_AUTHORITY: tech-debt-register.toml
> 当前状态的唯一权威是 [`tech-debt-register.toml`](./tech-debt-register.toml)，由 `scripts/guard_tech_debt_register.py` 在 CI 中判定；状态机与判据 DSL 见 `docs/working-notes/tech-debt-register-design-2026-11-10.md`。新增或变更债务状态一律改登记表，只写进本文件正文等于没登记。
> 最后核实日期：**2026-11-10**（逐条回代码 / issue 实证；头部旧值 2026-10-11 已失实，git 最后提交为 11-09）。历史条目逐字保留（请勿删除）。
>

**2026-11-10 批量状态更正**（正文里的 🔴 / 「待排期」等旧标记不再作准，以登记表为准）：

| 原条目 | 旧标记 | 实证 | 登记表 |
|---|---|---|---|
| §79 / §128 货币基金每日收益链路 | 🔴 上线前必查「无任何代码读取 `nav_per_10k`」 | `money_fund_income.py:19` 等 13 个文件已消费 | TD-001 `done` |
| §80 暗黑模式 | 🔴 上线前必查「前端未实际接入」 | `style/dark.scss:4` + `useDataThemeChange.ts` | TD-002 `done` |
| §84 账户卡片当日盈亏 | 「前后端均无能力」 | `services/pnl/today_pnl.py` + 首页 `TodayPnlCard.vue` | TD-003 `done` |
| §121–127 五张高红旗 | 「完全未落地」 | #937/#933/#934/#825 全部 CLOSED，#913 于 08-12 关闭 | TD-004 `done` |
| §81 H2 `group_by=account` 手写 dict | 「待排期」 | 已下沉 `services/position_display.py` | TD-005 `done` |
| §985 U+FFFD 自证文件被守卫硬拦 | 「任何 PR 触碰即红灯」 | 该文件字面替换符已清零 | TD-006 `done` |
| #2803 workflow 定义来源 | 首轮盘点误报「8 个 workflow 仍用 `pull_request_target`」 | 真实触发器只剩 2 个依赖 bot 豁免，其余 6 个是注释；`guard_workflow_definition_source.py` exit 0 | TD-025 `blocked`（等发版同步 main 后关单） |

> **看板同步（2026-08-14）**：本文档技术债务已全量同步至 GitHub Project 看板（多多贝·投资账本 #3）并按四象限赋级——补登被引用但未进看板的 #796/#230/#507/#911；将 §1/§9–§12 中无 issue 编号的独立债务条目提升为 issue #948–#976 并赋象限；其余被引用的 issue（#821/#825/#869/#894/#898/#912/#913/#820/#824/#933/#934/#937/#947 等）统一补挂象限。交叉引用以 issue 编号为准。
>
> **占位 issue 复盘清理（2026-08-14，用户复核）**：同步时批量提升的 #948–#976（另 #947）共约 30 个占位 issue 未经实质验收、且未标注 AI 身份，经用户指出。已关闭其中 15 个冗余/无行动项——#952/#953/#954/#956/#957/#958/#959/#960/#961/#962/#963/#964/#969/#970/#971（与 #899 重复，或债务本身写明「暂不处理 / 放弃追踪 / 当前方案够用 / 待实现」）；保留 15 个可执行项 #947/#948/#949/#950/#951/#955/#965/#966/#967/#968/#972/#973/#974/#975/#976 并补「AI 创建」标注。关闭项的债务明细仍以本文档为准，不在看板另行占卡。AI 创建/关闭须标注身份的规则已写入记忆（#14890672）。

## 1. 技术债务 & 开口项明细（原 SPEC 第 10 章）

| 问题描述 | 优先级 | 产生原因 | 处理策略 |
|---|---|---|---|
| ~~基金代码被错误标准化（如 001414 变成 SZ001414）~~ | ~~🔴 严重~~ **✅ 已修复 (v4.6.0)** | ~~标准化逻辑未区分基金与股票~~ | ~~修改 `normalize_and_infer_venue`，要求显式传入 asset_type/venue，场外基金直接保留原代码~~ |
| ~~自选列表筛选条件不生效~~ | ~~🟡 中~~ **✅ 已修复 (v4.6.0)** | ~~前端 `setVenueFilter` 调用了不存在的方法~~ | ~~修正为统一调用 `fetchData`~~ |
| ~~添加自选弹窗直接裸写 http 请求~~ | ~~🟡 中~~ **✅ 已修复 (v4.6.0)** | ~~未封装 API~~ | ~~新增 `createWatchlistItem` API 封装，并在 `AddToWatchlistModal` 中使用~~ |
| 自选模块视图层业务逻辑过重 | ~~🟡 中~~ **✅ 已修复 (v4.6.0)** | ~~`list_items`、`create_item` 等直接在 views 中处理 ORM 查询~~ | ~~抽取至 `app/services/watchlist_service.py`~~ |
| ~~（保留原 4 个后端 BUG：市值放大）~~ | ~~🔴 致命~~ **✅ 已修复 + 文档纠偏 (v4.5.3/v4.5.7)** | ~~原描述"`/10000` 导致放大 100 倍、分母应为 1,000,000"系 SPEC 笔误~~ | **事实更正（重要）**：当前 `Money.multiply_price_quantity` 以 `price_cents × quantity_units / SHARE_FACTOR(10000)` 计算，**单位换算正确，不存在 100× 放大**；该实现已被 `tests/core/test_money.py` 锁死（`1050×1001234 → 105130`）。**禁止依据旧 SPEC 把代码改为 ÷1,000,000，否则会引入真实的 100× 错误**。SQL 市值聚合已移除，统一走 Python 聚合 + `Money.cents_to_yuan`。 |
| **成交价格与净值自动填充及校验接口** | 中 | 目前买入/卖出仅依赖手动输入价格。为提升用户体验并防止误操作，需要后端提供股票/基金的当日价格区间（股票需要最高/最低价校验，基金需要按确认日净值自动回填）。 | **P2 阶段细化实现**。设计接口：股票（`GET /api/securities/{symbol}/price-range/?date=...`），基金（`GET /api/funds/{code}/nav/?date=...`）。前端在 `BuyForm` 和 `SellForm` 选中产品后调用，自动填入默认值，并限制用户输入的数值在价格区间内（用于股票）。 |
| ~~（保留原 `get_ledger_summary` 问题）~~ | ~~🔴 严重~~ **✅ 已修复** | ~~bank/property 分支写在 `if ledger_type in ('stock','fund')` 的 elif 中，永远不执行~~ | ~~将 bank/property 提升为与 stock/fund 同级的独立分支~~ |
| ~~（保留原前端 API 路径问题）~~ | ~~🔴 严重~~ **✅ 已修复** | ~~后端返回 `{data: [...], total, page}`，前端解析为 `res.data.data`~~ | ~~后端统一包裹为 `{data: {items, total, page, per_page}}`~~ |
| 腾讯理财通格式复杂 | 中 | 理财通导出格式非标准 CSV，需专门解析器 | P2 实现 |
| **投顾调仓「同一次动作被拆成多条」**（展示形态，非推导错误） | 🟢 低 | 推导按「相邻快照逐日比较」记账（`advisor_portfolio_job.py` 的 `_derive_adjust_from_snapshots`）：主理人若把一次调仓**分多日执行**、且每天都超过 0.5pp 阈值，会落成多条独立记录。**2026-11-03 实测**本机库 1378 条中仅 **2 段**符合「同基金连续 ≥3 次同向、间隔 ≤3 天」——`ZH012926` 的 `016234` 减仓 2026-10-26→30 共 3 次（11.31→10.70→10.19→9.60），另一组合 `000509` 减仓 3 次。**不是普遍形态**；但详情页只取最近 10 组（2026-11-25 从 3 组放宽），同一次动作拆成的 3 条只是 10 组里的前三条，不再独占整块；抽屉仍是 3 组，风险留在抽屉里 | 展示层合并（同基金 ±N 天内同向折叠为一条并显示累计幅度），或推导时给同一次动作打 `episode_id`。**不要动 0.5pp 阈值**——它有 #1622 的 p99 标定（取 2×p99；市值漂移 p99=0.23pp），调低即把漂移记成调仓。**2026-11-04 起**且慢走官方接口（D77），本条仅对仍需推导的计划型组合成立 |
| ~~孤儿交易无自动回填机制~~ | ~~中~~ **✅ 已实现 (2026-10-07)** | ~~需定时任务扫描并关联后续新增的持仓~~ | **#950 已闭环**：新增 `sync/jobs/orphan_backfill_job.py` 定时扫描 `position_id IS NULL` 的交易，按 `symbol_norm` 身份键（#1662 建立的唯一身份，**不按字面量 symbol**）挂回既有持仓；只补 `position_id`、不改金额/确认日；歧义候选宁可不挂。已注册进编排器与本机每日调度（默认 `30 23 * * *`）。写入层的货基挂回（#863 口径 A）保持不变——两者互补：写入层管建仓那一刻，本 job 管此后所有孤儿 |
| ~~持仓分布可视化缺失~~ | ~~中~~ **✅ 已实现 (2026-08-09)** | 原描述：仪表盘仅有总资产展示，无配置结构图 | **实证回填**：仪表盘资产分布饼图基于 `summary.market_distribution` 渲染（`welcome/index.vue:741-767`）；账户详情页资产配置环形图基于持仓前端聚合（`ledgers/detail.vue:862-889`），与 roadmap §1.4「资产配置环形图已实现」吻合。 |
| 货币基金识别依赖关键词硬编码 | 中 | 元数据同步未完全覆盖所有货币基金名称，临时使用关键词匹配兜底 | 待元数据同步覆盖率足够后移除关键词逻辑 |
| 持仓详情页单持仓 XIRR 前端展示 | 低 | 页面路径未确定 | 后端接口已可用，前端延后至 P2 |
| 导入时出现 SAWarning: Identity map already had an identity for... | 低 | 同一 Session 内多次加载同一持仓后尝试 flush，导致 ORM 身份映射冲突 | 后续优化 PositionService 会话管理，当前不影响数据正确性 |
| ~~PDF 解析器对无效日期行的处理~~ | ~~低~~ **✅ 已修复 (2026-08-09)** | 原行为：`alipay_pdf.py::_row_to_record` 对无效确认日期静默 `return None`，整行无记录被丢弃且不产生任何错误提示 | **实证回填**：改为 `raise ValueError('确认日期无效: ...')`，由 `parse()` 的异常分支统一收集为 `SBImportError`（含行号），无效日期行**被报告**而非静默丢失；`test_invalid_confirm_date` 同步锁定 `errors` 非空断言（14 passed）。 |
| **`Ledger.ledger_type` 缺少 `property`（实物资产）类型** | **低** | **早期设计优先覆盖金融资产，实物资产通过 `Asset` 表快速兼容，未在账户类型体系中显式支持。用户录入房产等固定资产时无法选择匹配的账户类型，只能变通使用 `family` 类型。** | **P2 阶段新增 `property` 类型，统一 `LEDGER_TYPE_LABELS` 映射，前端账户创建页同步添加选项。届时需同步校验 `linked_cash_ledger_id` 仅对 `stock/fund` 有效。当前变通方案：引导用户使用 `family` 类型。** |
| ~~前端 `Inventory.vue` 虽经轻量重构，仍有 800+ 行，未完全拆分~~ | ~~中~~ **✅ 已修复 (2026-09-14, #955)** | ~~功能迭代优先级高于重构，拆分延后~~ | **已拆分**：`frontend/src/views/asset/inventory/index.vue` 1237 → 251 行（注意：该条目写于 800+ 行时，此后实际已增长到 1237 行，债务在恶化）。按职责拆为：`constants.ts`（大类目录 / 快捷录入类型 / 表格基线样式）、`helpers.ts`（颜色换算 / 标签解析 / 投资分组口径，纯函数）、`useInventoryData.ts`（汇总 / 分布 / 分组 / 明细分页 / 分类缓存 / `usePageRefresh` 订阅 / 资产删除）与 `components/` 下 8 个区块组件（`CategoryTabs` / `CategoryDescBar` / `InvestmentDistribution` / `QuickActionGrid` / `InvestmentPositionTable` / `OtherInvestmentTable` / `CategoryAssetTable` / `AssetEditDialog`），单文件均 ≤ 300 行。顺带闭环验收条款里的既有缺陷：**`defineOptions.name` 由 `InventoryHome` 改为与路由 `router/modules/home.ts` 一致的 `Inventory`**（此前不一致，keep-alive 无法命中）；移除死代码 `allAssets` 与页面级 `loading`（仅写不读）。行为与视觉零变化；`pnpm typecheck` 零错误，eslint / prettier / stylelint 通过，`pnpm build` 通过，且已不再命中 `check_vue_size.mjs` 的 400 行页面规模门禁（拆分前在列）。<br>**视觉残留项已由 #1501 闭环（2026-09-14, PR #1505）**：① 手写卡片容器收敛到 `CardBlock`（空状态虚线占位框除外，它不是区块卡）；② 6 处手写 `<h4>` 区块标题改用 `SectionHeader`，区块间距交给 `.inventory-shell` 的 flex `gap`；③ 页头改用 `PageHeaderBar`，内容区随之收口到 `.inventory-shell`（`max-width:1280px` + `padding:0 var(--space-standard)`，与 `PageHeaderBar` / `PageFooter` / 探市页同宽——页头自带 1280 居中，内容若继续全宽铺开会左右错位）；④ 删除三个表格组件内全部 `:deep(.el-table ...)` 覆盖，表格视觉基线回归 `src/style/el-table.css` 单一维护点。<br>**仍保留**：`INVENTORY_TABLE_HEADER_STYLE` / `INVENTORY_TABLE_CELL_STYLE` 对应的 `:header-cell-style` / `:cell-style`（只含字号字重，`el-table.css` 未定义该两项；删除会回落到 Element Plus 默认 `font-weight:600 / 14px`，属更大的视觉变更，待单独评估）。 |
| 按平台分组盈亏缺失 | 低 | 用户无法与平台账单对账 | P2-14 实现 |
| ~~交易记录导出功能缺失~~ | ~~低~~ **✅ 已实现 (2026-08-09)** | 原描述：用户无法备份数据 | **实证回填**：P2-15 已于 2026-08-07 上线（roadmap §2.6）——后端 `export_transactions`（`transactions/views.py:102`，`GET /api/transactions/export/`）；前端交易流水页导出按钮 + blob 下载（`TransactionList.vue:22,449`，`api/transactions.ts:27`）；`test_transactions_export_csv` 通过。 |
| 支付宝解析器对特殊格式（引号内逗号）的容错性 | 低 | 实际用户导出格式已稳定，当前方案够用 | 若未来出现新格式再适配 |
| 余额宝背后货币基金无法准确识别具体代码 | 低 | 支付宝不公开具体基金代码，且可能变化 | 统一归入活钱，放弃追踪具体货基 |
| 导入成功后净值自动同步（静默回填）已实现但依赖元数据同步 | 低 | 若用户从未同步过基金数据，`daily_worth` 表为空 | 导入前引导用户执行元数据同步，或导入后手动触发 |
| 桑基图资产负债交叉显示问题（ECharts 底层限制） | 低 | 图表原生不支持正负双流向分层 | 记录技术债务，暂不处理 |
| ~~交易流水全量加载无分页~~ | ~~低~~ **✅ 已实现 (2026-08-09)** | 原描述：交易流水全量加载，大数据量无分页筛选优化 | **实证回填**：后端 `list_transactions` 已 `paginate` + `page/per_page`（`transactions/views.py:28-29,75,98`）；前端交易流水页 `el-pagination` + 分页参数（`TransactionList.vue:169-177,415`）。 |
| 基金经理信息未同步 | 低 | ~~`ak.fund_manager_em` 接口不稳定~~ **归因错误（2026-10-10 实测修正）** | **实证**：接口稳定（单次返回 36,468 行 / 36468 条，偶发 `IncompleteRead` 已有重试覆盖）。真实根因是 `fund_manager_job._save_data` 的 `mgr_records` 只写 `mgr_code`/`name`/`company_id`，把适配器已拿到的「现任基金资产总规模 / 现任基金最佳回报 / 累计从业时间」三列**在 `_filter_managers` 阶段就丢弃了**；`fund_managers.start_date`/`end_date` 从未写入。**模型列已存在，修复为纯写入侧改动、零 DB 迁移**。详案见 `docs/working-notes/manager-profile-card-phase1-design-2026-10-10.md` |
| 指数行情同步不可用 | 低 | 新浪接口不支持指数代码 | 改用 `xa.indexinfo`，待实现 |
| 全量同步时 `stock_list` / `fund_list` 需传入占位 `["__full__"]` | 低 | 重构遗留问题 | 后续优化为在 Job 中声明不需要 targets |
| `Transaction.confirm_date` 存在 NULL 值 | **已消除** | 早期写入源头未统一赋值 | 所有写入入口已堵上；存量仅 1 条，已手动修复 |
| `positions.type` 列存在 NULL/空值 | **已消除** | 部分导入解析器/手动录入未写入 `asset_type` | 数据库验证已清零，所有入口均已适配 |
| `get_money_fund_stats` 调用传入 `ledger.name` 而非 `ledger.id` | ~~🟡 中~~ **✅ 已验证** | 原怀疑参数类型错误 | 代码审查确认已传入 `ledger.id`，货基统计正常 |
| `delete_ledger` / `migrate_positions` 未跟随 `ledger_id` 迁移 | ~~🟡 中~~ **✅ 已验证** | 原怀疑仍用字符串过滤 | 已改为 `Position.ledger_id == ledger_id`，迁移同步更新快照 |
| **`GET /api/ledgers/` 未返回账户摘要数据** | ~~🔴 严重~~ **✅ 已修复** | 列表页卡片依赖 `total_market_value`、`pnl`、`position_count` 等字段，但接口只返回基础字段 | 在 `list_ledgers` 中为每个账户附加摘要统计 |
| **`position_ratio` 返回类型不一致** | 🟡 中 | `get_position_page` 中 `round()` 结果可能因单位混用而异常，且类型可能是 float 或 str | **✅ 已验证，已修复。在 v4.4.1 中强制转为 `float(0.0)` 兜底，消除了前端解析歧义。** |
| **同花顺解析器操作类型映射不完整** | ~~中~~ **✅ 已化解 (2026-08-09)** | 原描述：`test_ths_otc_cash_format` 测试中 `OTC现金宝交` 的操作类型无法从映射表确定方向，测试被跳过 | **实证回填（描述失真修正）**：资金划转方向已在解析器层兜底解决（`parser.py:231-241` / `ths_stock.py:237-245` 先做 OTC 正则剥离，再按 `net_amount` 正负映射 `deposit`/`withdraw`、标 `is_cash_transfer=True`），不依赖映射表（`THS_OP_TYPE_MAP` 中 `OTC现金宝交` 标 `None`，`constants.py:122`）。`test_ths_otc_cash_format` 为**已删除**（非"被跳过"），当前由 `test_ths_cash_transfer`（test_importers.py:332/641）与 `test_parse_cash_transfer_integration`（test_ths_stock_parser.py:151）覆盖。 |
| **`get_ledgers_overview` 中总资产计算依赖净资产的推导** | ~~低~~ **✅ 已修复 (2026-08-09)** | 原描述：总资产通过 `net_worth + liability_total` 反推，而非直接从各组市值汇总 | **实证回填**：`ledger_service.py:87-88` 已正向聚合（`total_assets = sum(g['total']...)`，`net_worth = total_assets - liability_yuan`）；后端 API 不下发 `total_assets`，前端亦正向汇总（`ledgers/index.vue:395-401`）。**无反推入口**，债务已消除。 |
| **导入模块视图层仍较厚** | ~~低~~ **✅ 已化解 (2026-08-09)** | 原描述：`app/domains/importers/views.py` 未完全拆分，部分校验逻辑耦合在视图函数中 | **实证回填**：当前 views.py 仅 160 行 / 3 个视图函数（`download_import_template`/`parse_file`/`confirm_import`），业务逻辑已委托 `ImportOrchestrator`/`template_config`，文件自标"薄视图"。**债务已化解**。 |
| **`positions.source` 语义边界确认 + 分红/除权来源开口项** | 低（开口项，非缺陷） | 2026-08-19 归一化 `PositionSource` 枚举 + `@validates` 约束（提交 c8ca9ef/833edaf）后，旧测试中出现 `dividend`/`broker_ht` 等非白名单字符串被拦截。经代码查证：`dividend` 属 **`op_type`/`txn_type` 体系**（`THS_OP_TYPE_MAP`、`OP_TYPE_LABEL`、`txn_type='dividend'` 分红流水），并非 `positions.source`（持仓来源渠道）的合法取值；`broker_ht` 在 backend 全量代码中不存在。两者均不应出现在 `source` 字段，旧测试写法为误用，已改为 `manual`（不丢失业务数据，分红仍走 op_type）。 | **保留现状 + 留开口，后续核查（不急于处理）**：① 确认 `source` 字段语义仅为"持仓来源渠道"（manual/e_account/各券商/探市/AI），分红/除权/拆分等一律归属 `op_type`，不在 source 扩展；② 留存开口：若未来确有"分红来源渠道"语义需求（如区分红利来自哪个平台/账户），再决定是否在 `PositionSource` 新增枚举值（如 `dividend_cash` 等），并同步 `POSITION_SOURCE_LABELS` 与 `/api/utils/enums`；③ 前端/导入向导任何历史代码若曾误传 `dividend` 到 `source` 需排查（当前搜证未见）。当前 `PositionSource` 12 值 + `PositionImportMeta` 同源约束已锁定白名单，测试全绿，**不回退 833edaf**。温度域 `SOURCE_DISPLAY_NAMES` 归一化见独立 issue，不混入。 |
| 组合收益计算未支持跨日划转识别 | ~~低~~ **不适用** | 原逻辑：需交易级时间戳 + 人工标记 | **经审查确认：`deposit/withdraw` 不进入组合 XIRR 现金流，跨日划转不影响收益率。此技术债不适用，留待 P2 转账配对功能再评估。** |
| **投资理财与通用资产按需加载依赖校验** | 低 | 全面盘点页面依赖后端 `/api/assets/summary/` 接口呈现顶部汇总金额。如果接口因网络问题失效，顶部卡片将失去数据 | 需在前端 `fetchData` 中对 summary 接口添加健壮的错误处理与降级展示。 |
| **`usePageRefresh` 全局数据同步尚未覆盖所有页面** | ~~中~~ **✅ 部分覆盖 (2026-08-09)** | 原描述失实：声称 `LedgerDetail.vue` 与 `InventoryHome.vue` 已接入，实证仅 `ledgers/index.vue`（账户列表）与 `ledgers/detail.vue`（账户详情）接入，全面盘点页 `InventoryHome`（`views/asset/inventory/index.vue`）**未接入** | **2026-08-09 实证回填**：修正描述失实；已为 `InventoryHome` 补上 `usePageRefresh` 接入（与 `ledgers/index.vue` 同范式）。其余新页面（自选、交易流水等）开发时仍需引入 `usePageRefresh` 以保持数据同步。 |
| ~~双代码库：V1 为遗留残留、V2 为唯一代码库~~ | ~~🟠 高~~ **✅ 已闭环 (2026-08-01)** | `autoapp.py` 启动遗留 V1，README 实际运行 V2；前端/测试/DB 均指向 V2，且 V1 被 `.gitignore` 忽略 | **已执行物理清除**：删除 `fundmate/`、`migrations/`、`autoapp.py` 及 29 个 V1 移植测试；备份于 `.backup-v1-2026-08-01/`。V2 为唯一代码库。 |
| ~~V1 `data/` 数据源冗余~~ | ~~🟠 高~~ **✅ 已闭环 (2026-08-01)** | V1 `data/` 20+ 源在 `backend/app` 引用数均为 0；V2 经 `services/sync`+`services/thermometer` 独立覆盖；券商持仓自动导入类源违反 §2.1 | **随 V1 一并删除、不移植**。 |
| ~~`fundmate/libs/cal` 残留计算库~~ | ~~🟠 高~~ **✅ 已闭环 (2026-08-01)** | V2 已有等价 `app/services/performance/xirr_engine.py`，`app/` 零引用 | **直接删除不移植**；XIRR 数值金值迁入 `tests/services/performance/test_xirr_engine.py`。 |
| ~~测试目录双轨（V1 移植残留 29 文件）~~ | ~~🟠 高~~ **✅ 已闭环 (2026-08-01)** | `tests/` 含指向 `backend.fundmate` 的移植测试，由不被自动加载的 `conftest_fm.py` 支撑 | **删除 29 个 V1 测试文件 + 辅助**；测试单轨化，`pytest` 全绿；新增 `scripts/forbid_v1_refs.sh` 守卫禁止回引。 |
| ~~V2 `app/main.py` 错误契约未入 `create_app` 且 `abort()` 绕过 `{data,message}` 信封~~ | ~~高~~ **✅ 已修复 (2026-08-01, v4.5.8)** | `register_error_handlers` 仅在模块级 `app` 注册，未放进 `create_app()`；`app/` 内约 65 处 `abort()` 返回缺 `data` 字段 | **实测修正（反向压力测试通过）**：未将 65 处 `abort()` 逐一改为 `SBException`（改动面大、回归风险高），改为在 `create_app()` 内挂载全局异常处理器，并新增通用 `HTTPException` 处理器把 `abort()` 各状态码（400/404/409/500……）统一收敛到 `{data, message, error_code}` 信封；`ErrorCode` 增补 `UNAUTHORIZED(1005)`/`FORBIDDEN(1006)` 以覆盖 401/403 映射。新增 `tests/test_error_envelope.py` 直接验证 `create_app()` 实例（即测试 fixture 实际所用 app）已挂载处理器且各状态码均返回信封。全量 `pytest` 466 passed / 1 failed（唯一失败为 eastmoney 实时联网依赖）。 |
| **`app/` 内 13 处 `@bp.input()` 自动范式装饰器（违反 §1.3「不依赖自动范式」）** | ✅ 已闭环 (2026-08-16) | SPEC §1.3 要求「不依赖自动范式，为迁移 FastAPI 预留空间」；但 `watchlist(6)/positions(2)/assets(2)/funds(1)/strategy(1)/performance(2)` 共 14 处用 `@bp.input(Schema)` 把请求校验交给 APIFlask 框架，视图签名依赖其注入的已校验对象。注：**输入模型本身已为 `pydantic.BaseModel`（FastAPI 就绪）**，故模型迁移成本≈0，冲突仅限装饰器调用本身（`importers/views.py` 内 2 个未启用 Schema 才是真 marshmallow）。 | **已全部闭环（2026-08-16，#973）**：13 处 `@bp.input()` 全部改用 `app/core/validation.parse_body()`/`parse_query()`（`watchlist(6)` 已于早期完成；`positions(2)/assets(2)/funds(1)/strategy(1)/performance(2)` 后续统一），输入模型即 `pydantic.BaseModel`（FastAPI 就绪），`pytest -p no:xdist` 全绿；新增 `scripts/forbid_bp_input.py` 跨平台守卫（排除 `core/validation.py` 注释），已接入 pre-commit 与 CI 后端 job，防止回潮。详见 `docs/working-notes/code-audit-and-remediation-2026-08-01.md` §6。 |
| **全站 footer 对齐问题（前端布局）** | 🟡 中 | `layout/components/lay-content/index.vue` 的 `.main-content`（内容区）与 `layout/components/lay-footer/index.vue` 的 `.app-footer__inner`（页脚内容）分属不同容器/坐标系，折叠侧边栏后两者左右边缘不对齐；页脚与内容未共用同一套 `max-width` + 居中 + 左右 padding 约束。 | **✅ 已修复 (2026-08-09 实证回填)**：`.main-content`（`index.scss:75-79`）与 `.app-footer__inner`（`lay-footer/index.vue:40-49`）已共用同一套宽度约束——`max-width: 1400px` + `margin: 0 auto` + 48px 左右 padding（`var(--space-12)`），折叠/展开侧边栏时左右边缘严格对齐；fixedHeader 模式下外层 `el-scrollbar` 容器（1440px）内再居中，留 20px 呼吸空间仍对齐。 |
| **依赖升级引入样式/运行时回归风险（前端 `pnpm up`）** | 🟠 高 | 2026-08-03 执行 `pnpm up` 将前端依赖整体升级：element-plus 2.11.5→2.14.3、vue 3.5.22→3.5.40、tailwind 4.1→4.3、sass 1.93→1.102、vite 7.1→7.3、echarts 6、@vueuse/core 14.x 等。**未做充分回归（仅验证 typecheck 通过 + DEV 能起）**，升级后未重新人工核对各页面样式。典型症状：温度计/探市页 header/footer 样式在 DEV 下错乱（实为下面的「dev server 与磁盘依赖版本错位」所致，非 header/footer 代码改动）。header/footer 接入温度计/探市页为更早提交（`891868d`/`bc38d75`/`aa2fffa`），本次未改动。 | **待解决（2026-08-03 记录）**：升级后须对所有路由页做一轮样式回归（尤其 element-plus 2.11→2.14 的组件样式、tailwind v4 工具类、sass 1.93→1.102 混合宏）；建议固定本次升级为一次独立 commit，便于出问题时 `git revert` 二分定位。<br>**2026-08-04 更新**：随 OOM 修复一并完成了 ECharts 全量→按需引入改造（8 文件），typecheck 通过（无新增错误），但样式回归仍待人工核对。 |
| **生产 `build` 因 OOM 失败（前端 vite 7）** | ~~🟠 高~~ **✅ 已修复 (2026-08-04)** | 2026-08-03 `pnpm run build` 直接 `JavaScript heap out of memory`（exit 1），`NODE_OPTIONS=--max-old-space-size=8192` 仍不足。疑似 vite 7 + 升级后依赖体积膨胀（echarts 6、element-plus 2.14 等）导致打包内存占用激增。该问题**不影响本地 DEV 看页面**，但阻塞生产部署与 Vercel 构建。 | **已修复（2026-08-04）**。经排查 OOM 由四因素叠加导致：① Rollup 无 `manualChunks` 分包；② ECharts 全量引入（8 处）；③ `@iconify/json` 巨型依赖（node_modules 超 200MB）；④ Element Plus 全量 CSS 引入。**详细修复记录见 `docs/working-notes/build-oom-fix-2026-08-04.md`**。**2026-08-04 最终验证**：`pnpm build` 成功（39.65s / 4.33 MB），补充安装 `@iconify-json/ri` 修复 login 页缺失 RemixIcon 图标。 |
| **dev server 进程存活但磁盘 `node_modules` 已升级 → 版本错位** | 🟡 中 | 2026-08-03 升级依赖时，凌晨 1:20 启动的旧 vite dev server（PID 6756/15644，端口 8449）仍在运行，其加载的模块缓存为旧版本；而 `pnpm up` 已把磁盘 `node_modules` 换成新版本。进程与磁盘依赖版本错位 → HMR 下 CSS/组件样式错乱（用户「看到的样式又不对了」即此因）。非 header/footer 代码被改。 | **已闭环（2026-09-11，#972）**：① 新增 vite 插件 `frontend/build/dep-drift-guard.ts`，监听 `pnpm-lock.yaml` / `package.json`，变更即 `server.restart(true)` 重建模块图与依赖预构建（去抖 300ms；`server.restart` 做能力探测 + try/catch，不可用/失败时退化为醒目告警要求手动重启，绝不阻断开发；`DISABLE_DEP_DRIFT_GUARD=1` 可关闭）。② AGENTS.md 常用前端命令下补「升级依赖后必须重启 dev server」提醒。<br>**实测（本机 vite 7.3.6）**：dev server 就绪 → 重写锁文件 → 日志出现「检测到依赖清单变化 / dev server 已重启」，重启前后 `curl` 均 200，无重启循环。<br>**残留**：插件只在 dev server 已运行时生效；若升级期间未开 dev server 则无所谓，若开了但插件被关闭（env）仍需人工重启。 |
| **`pnpm-lock.yaml` 与实际安装版本不一致** | 🟡 中 | 2026-08-03 build 日志显示运行时解析到 `@vueuse/core@14.3.0`，但 `package.json` 写 `^14.4.0`（caret 范围内），且 lock 文件与本次 `pnpm up` 后的实际安装版本存在偏离嫌疑。lock 文件可信度存疑，可能导致「本地能跑、CI 装到不同版本」的不一致。 | **✅ 已一致 (2026-08-09 实证回填)**：`pnpm-lock.yaml` importers 段解析版本与 `package.json` specifier 吻合（vue 3.5.40、element-plus 2.14.3、vite 7.3.6、echarts 6.1.0 等），lock 文件已提交且无未提交 diff。剩余建议：CI 加 `pnpm install --frozen-lockfile` 校验。 |
| **前端命名规范整理（参照 Pure Admin + Vue 官方）** | 🟡 中 | 早期前端代码粗糙，命名/类型组织不统一：`api/` 下 `any`/`Record<string, any>`/`object` 泛滥、API 函数命名不一致（`refreshTokenApi`/`getLogin`）、类型与实现混放、components 层级混用。2026-08-03 已先产出规范（`frontend-naming.md`）+ 不规范点清单（`frontend-naming-audit.md`），并按决策「保持现状不强制统一 views 目录形态」。 | **P0 + P1 已闭环（#965，2026-10-07）**。P0：`api/` 层 `any`/`Record<string,any>` 清零（复核实测 0 命中）。P1 三项本轮做完：①API 命名统一——全仓最后一个 `Api` 后缀函数 `logoutApi` → `logout`（审计文档点名的 `getLogin`/`refreshTokenApi` 早已随重构消失，实测全仓仅剩 1 处）；②类型集中——`WatchlistItem`/`HomeSummaryItem`/`WatchlistGroup`/`HoldingGap`/`WatchlistTag` 五个跨模块复用实体从 `api/watchlist.ts` 迁入 `api/types.d.ts`，该文件自此只留请求函数与请求/响应契约；③components 目录组件——`WatchlistWidget.vue` 迁入 `WatchlistWidget/index.vue`，`components/` 下自此**全部** 44 个组件均为目录形态（平铺 0）。**P2（utils/constants/config 边界）仍未做**，是本条剩余的全部工作。 |
| **前端全量 TypeScript typecheck 修复（31→0 错误）** | ~~🟢 低~~ **✅ 已修复 (2026-08-04)** | 2026-08-03 先修复 8 个 A 类错误；2026-08-04 继续修复剩余 31 个错误直至 vue-tsc --noEmit 零错误。涉及 9 个文件，分为 5 类：① `DefaultRow` 类型不存在于 @pureadmin/table（9 处→any）；② Vue 3 模板中嵌套 Ref 不自动解包（8 处→as any）；③ API 接口缺失字段（5 处→补 optional）；④ API 响应类型不完整（1 处→any+注释）；⑤ 组件 props 类型不匹配（3 处→对齐源码定义）。详细记录见 `docs/working-notes/build-oom-fix-2026-08-04.md`。 | **已修复（2026-08-04）**：`vue-tsc --noEmit` 零错误；新增 `conventions.md` 第 6 章「TypeScript 编码强制约束」作为防回潮红线；pre-commit hook 已加入 `vue-tsc --noEmit` 门禁拦截。 |
| **温度计·公募基金整体持仓集中度/抱团度未接入（无免费现成接口）** | 中 | 用户要求的"公募基金整体持仓集中度/抱团度"需聚合全市场主动基金前十大重仓（扫约 1 万只、限流、季度批处理），无免费现成聚合接口（韭圈儿 Pro「机构抱团/行业恐贪」、Choice、Wind 均付费；东财仅研报新闻非结构化 API）。按用户"能白嫖就不算"原则不自算。已具备可选自算原型 `fund_concentration.py`（扫天天基金前十大重仓、聚合前 50 热门股），但数据拿取重、且依赖 akshare 主动基金池与天天基金档案接口。 | **暂缓（2026-08-03 记录·待确认）**：暂不入 v2 主链路。路径有二：①订阅韭圈儿 Pro 直接白嫖现成机构抱团/行业恐贪数据；②或后续有轻量聚合源再接入。自算原型保留为可选离线批处理，不阻塞主链路。 |
| **温度计·用户持仓拥挤度/抱团度计算（需持仓穿透）** | 中 | 用户持仓维度的行业拥挤度/集中度需先做"持仓穿透"——拿到底层股票（用户持有的基金→其前十大重仓股，或股票账户直接持仓），再按行业聚合计算。当前 v2 后端无持仓录入/穿透模块（持仓录入 `holdings.csv` 规划于 README 9.3，尚未建）。 | **技术债务（2026-08-03 记录）**：列入基础债务，待持仓录入与穿透能力具备后再实现；本期只接入不依赖持仓的维度（行业拥挤度行情自算；公募基金整体集中度暂缓）。 **✅ 已实现（CNB `#37` / GitHub #967，2026-12-20）**：前置（持仓 + 持仓穿透 + 申万一级映射 + 市场行业拥挤度）均已具备，新增 `services/thermometer/portfolio_crowding.py`（持仓按申万一级加权重 × 行业拥挤度分位，含集中度 HHI 与覆盖率披露）+ 温度计 `portfolio_crowding` 卡（登录后现算、无历史）+ `GET /api/thermometers/portfolio-crowding/` 明细端点；两种拥挤度口径（综合 / 成交额占比）不混用、现金等价物不参与。 |
| ~~行业拥挤度分母（全 A 中位 PB）在受限网络下不可达，整组标灰~~ | ~~🟠 高~~ **✅ 已修复 (2026-08-05)** | ~~行业拥挤度 `crowding_pct` 的分母 = 全 A 中位 PB，默认走 `ak.stock_a_all_pb()`（legulegu）；无本地缓存时若 legulegu 不可达，代码退化为东财实时 PB 兜底（`push2.eastmoney.com`），再不可达则返回 stale 占位（`crowding_pct=None`）~~ | **根因修正（重要）**：原以为是"纯网络不可达"，实测是 `app/core/requests_patch.py` 的全局补丁**在 session 级挂载了东财专属 Referer/Accept/nid Cookie**，并把 `requests.get/post` mock 到另一个 `_EMSession` 实例（丢失调用方在 session 上设置的 headers/cookies）。legulegu 收到东财非法头/缺 UA 的握手请求 → 403/空 body → `get_cookie_csrf` 取不到 CSRF token → `stock_a_all_pb()` JSONDecodeError → 分母取不到、整组标灰。**修复**：重构 `requests_patch.py`——(1) 改为**包装** `Session.request`（非跨实例转发），保留调用方 headers/cookies；(2) 东财浏览器头 + nid Cookie **仅对 `eastmoney.com` 域名注入**，legulegu 等第三方源保持原样；(3) 重试适配器按 session 挂载。修复后 `market_pb_series()` 正常返回 legulegu 全 A 中位 PB（最新 2.59），密集跑 8 行业 `fetch_industry_crowding` 全部 `stale:False`、`hist_ok:True`。预取脚本 `scripts/prefetch_all_pb.py` 仍保留（落盘 `cache/all_pb.csv` 作容灾缓存）。 |
| **东方财富出口 IP 封（数据源层，横切 bias / 行业拥挤度）** | 🟠 高 | 2026-08-05 实测：即使屏蔽系统代理残留（`requests_patch.py` 已加 `trust_env=False + proxies=None`，`ProxyError` 消除），`80.push2` / `push2` 直连仍 `RemoteDisconnected` → 家庭宽带出口 IP 被东财按 IP 限流/临时封。代理开关都不行，根因在 IP 层而非代理。东财实时 PB 兜底（`push2.eastmoney.com`）因此失效。 | **进度（2026-08-05）**：根因已定位，baostock 已装并验证可达（LOGIN success / 行业查询 OK）。**bias 侧已闭环**：乖离率数据源改为直连（腾讯行情 `web.ifzq.gtimg.cn` / 东财 `push2his`，`adapters/direct_feeds.py`），`jobs.py` 已 `SKIP_BIAS=False` 放开，直连失败降级 stale 不阻断（见 `docs/spec/roadmap.md` §2.1）。**行业拥挤度侧 2026-08-07 已闭环**：`industry_crowding.py` 分母兜底链已把 baostock 从预留提升为**可用默认源**（`query_daily_history_k_AStock` 单次批量取全 A 股 `pbMRQ` → 当日中位 PB，替代已封的东财），带线程超时保护（20s，服务器不可达自动降级，绝不阻塞主链路），东财降为历史遗留最后一级。实测全 A 中位 PB=2.62（量级与 legulegu 缓存一致）。方案文档见 `docs/working-notes/industry-crowding-baostock-fallback-2026-08-07.md`。分子全覆盖路径（baostock 申万一级 / tushare 31 行业）仍预留，需本机直连。详见 `docs/working-notes/eastmoney-antiscrape-2026-08-05.md`。 |
| **B5 板块资金流数据源缺失（流动性卡右侧可视化前置）** | 🟡 中 | 探市页「板块资金流 →」入口目前仅 `ElMessage.info("板块资金流功能开发中")`（`explore/index.vue`）；`sector_flow` 仅存在于 `models.py` 注释与 `get_multi_items` 参数说明中，**无任何 job/fetcher 在抓板块资金流数据**，`get_multi_items('sector_flow')` 恒返回空列表。需先建设数据源（akshare `fund_flow_industry` 等公开市场资金流）再接入 `/multi` 可视化，属独立数据源建设，超出 roadmap B5「确认接口」范围。 | **技术债务（2026-08-07 记录）**：列入基础债务，不与 B3 同批实现；数据源接入方案另行调研后单独排期，避免扩大 B3 改动面。 |
| **落地页首屏·鹦鹉螺深海氛围动效打磨（视觉抛光 · 非阻塞）** | 低 | 2026-08-05 用户评审首屏提出"粉图静态、需改珊瑚红+加动效"。经核对磁盘实际：`landing.template.html` 的 Hero 鹦鹉螺**已有**珊瑚红主体（`nhGrad` 渐变 `#F4B582→#9E3B2C` + `--shell-coral:#E34F38` 描边）且**已有** `nau-spin`(90s)/`nau-breathe`(9s)/`nau-sway`(14s) + 潮汐波纹 `tidalFlow`(18s) 动效——**并非静态粉图**，用户描述的"粉色/扁平/静态"与现状不符（属文档/实现漂移，第二轮）。真正缺失的是"深海环境感"与"气室调节"叙事载体。 | **暂缓（2026-08-05 记录）**：列入视觉抛光队列，待 `site/style.css` 统一 + `/about` 骨架落地后再做。具体待办（均为真实新增、纯 CSS + SVG `<circle>`，无需 JS）：(a) Hero 鹦鹉螺背后加 `#F5F0EB` 超椭圆/圆形环境晕染容器；(b) 新增"气室水位"逐室 `opacity` 缓闪关键帧（从内向外交替，模拟涨退潮蓄水）；(c) 可选 2-3 个极缓上浮气泡，`cubic-bezier(0.19,1,0.22,1)`、6-8s 周期，珊瑚红/暖灰；(d) 副标题按 YML 标准短版，把"手动归集/穿透持仓/算准 XIRR"拆为 CTA 上方一行 `#6B655C` 14px 能力标签；(e) 底部潮汐波纹已动效，确认 `--wave-line` 是否偏浅绿、必要时收敛为深海洋流色。CSS `@keyframes` 示例待执行时再写。 |
| **主站 `landing.template.html` 三套 `:root` 命名空间 / 与 frontend 令牌值漂移（已闭环）** | ✅ 已解决 | 落地页内联 2 个 `:root`（语义令牌 + shell 艺术块），主色 `--brand-coral` 等与 frontend `--brand-700` 同名不同值；`--brand-coral-soft`/`--border-light`/`--radius-sm` 三处值漂移；字体族写法不一；与「主站引用工具侧令牌」设计原则冲突，是主站实现层面最大技术债。 | **✅ 已落地 (2026-08-05)**：新建根目录 `site/style.css` 作为 landing/about 唯一共享令牌源，镜像 frontend `colors.css` 规范值；模板两处内联 `:root` 已删除、改 `<link href="/style.css">`、规则体变量引用全量重命名（`--brand-coral*→--brand-700/800/400`、`--color-danger→--color-danger-system`、`--radius→--radius-lg`、`--font→--font-sans`），并修正 3 处漂移值、补全原未定义的 `--text-muted`/`--border`。`shell-*` 艺术块命名按约定本阶段保留于 `site/style.css` 并注明为鹦鹉螺局部装饰变量，待鹦鹉螺专项重构再处理。 |
| **退出登录后页面不跳转（需手动刷新才回登录页）** | ~~🔴 严重~~ **✅ 已修复 (2026-08-08)** | `store/modules/user.ts` 的 `forceLogout()` 中 `supabase.auth.signOut({ scope: "local" })` **未 await**，紧接着同步执行 `resetRouter(); router.push("/login")`；而路由守卫 `beforeEach`（`router/index.ts`）内 `await supabase.auth.getSession()` 与之**竞态**——本地 session 尚未清除时守卫读到旧 session，判定仍"已登录"，走已登录分支 `toCorrectRoute()` 把 `/login` redirect 回 `_from.fullPath` 原页面。表现为：点击退出登录页面原地不跳转、仅侧边栏消失（`resetRouter()` 清空权限菜单所致），刷新后 session 才销毁、守卫判定未登录 → 跳登录页。 | **✅ 已修复 (2026-08-08)**：在 `forceLogout()` 中 **await `signOut({scope:"local"})`** 完成后再 `resetRouter(); router.push("/login")`，消除竞态。所有登出入口（`useNav.logout` / NavMix / NavHorizontal / profile `onLogout`）统一走 `useUserStoreHook().logOut()`，一处修复全覆盖。验证：`pnpm typecheck` 零错误、`eslint` 通过。 |
| **货币基金每日收益计算链路验证（验收标准）** | 🔴 上线前必查 | 2026-08-09 修复货币基金净值污染时实证：万份收益已正确落库 `money_fund_daily_worth.nav_per_10k`（落库链路正常），但**尚无任何代码读取该字段**——`performance/calculators.py` 只查 `DailyWorth`，货币基金按 `money_fund` 记账只记流水不建持仓（`position_service.py:148-150`），每日收益计算链路未打通 | **已列入上线验收标准（2026-08-09）**：须验证「每日收益计算链路通 + 计算结果正确」后方可上线，具体验证项见 launch-plan M0 冒烟验证 #7。验证方式参考：每日收益 = 持有金额 × 当日万份收益 ÷ 10000，需确认前端展示入口（持仓收益/账户收益）已接入 |
| **暗黑模式（深色主题）未适配（前端全局）** | 🔴 上线前必查 | 系统当前仅实现亮色主题（`design.dark.md` 为规范文档但前端未实际接入 dark 主题切换）。用户在暗色环境下使用出现：深色系统下页面局部亮白/灰白背景与深色文字混排、组件明暗不一，观感怪异；虽不影响功能，但影响整体产品质感与「家庭记账」场景的夜间使用体验。风险点：全部视图页 + Element Plus 组件 + ECharts 图表 + 落地页配色，均未按 `design.dark.md` 的语义变量（HSL 动态计算）体系适配。 | **上线前必须严查并修复（2026-08-08 记录）**：接入暗色模式需：(1) 全局 `dark` class 切换（Element Plus 官方 dark CSS + `index.scss` 语义变量双轨）；(2) 全站色值排查（禁止硬编码 hex，统一走 `--color-*` 语义变量）；(3) ECharts 图表按主题动态读 CSS 变量（`SankeyChart`/`Overview` 等 8 文件已按需引入，需补主题响应）；(4) 落地页 `site/style.css` 暗色令牌。属跨页面大改动，另立专项排期，**不得带病上线**。详见 `docs/spec/decisions.md` 对应条目（待登记）与 `frontend/design.dark.md`。 |
| **H2 残留：`group_by=account` 分支仍手写 dict 拼装** | 中 | #899 审计项 H2 部分解决：分页分支已复用 `enrich_position_dict`（`positions/views.py:105`），但 `group_by=account` 分支仍手写独立 dict（`positions/views.py:82-99`），字段可能漂移 | 待排期：`group_by=account` 复用 `enrich_position_dict` 前须先核对前端字段依赖——两者 `confirm_date` 语义不同（手写分支=首次买入日，enrich=持仓确认日）、字段名 `type` vs `asset_type`，直接复用有 API 契约风险，无独立 issue |
| **L2 残留：`ledger_service.py:164` 旧式 `.get()`** | 低 | #899 审计项 L2 部分解决：positions/fund_service 已改 `get_owned_or_404`，但服务层/视图层仍有旧式 `db.query(X).get(id)` | **✅ 已修复 (2026-08-10)**：`ledger_service.py:170` 与 `families/views.py:55` 已改 `db.get(Model, id)`（SQLAlchemy 2.0）。`ledgers/views.py:288` 因该文件有其他会话未提交改动，留待一并处理 |
| **M2 残留：金额/涨跌组件未全量覆盖** | 中 | #899 审计项 M2 部分解决：TransactionList/strategies/ledgers 已用 MoneyDisplay，但 portfolio/detail、AccountOverview、AssetManagement、Overview、AssetPanorama、temperature、explore、welcome、PositionTransactionsDrawer 等仍手写 `toLocaleString`/`toFixed` | 待修复：全站替换 MoneyDisplay/RiseFallText（跟踪 #913） |
| **账户卡片「当日盈亏」未实现（前后端均无能力）** | 🟡 中 | 账户管理页卡片「当日盈亏」恒显示 `--` 占位符：前端硬编码（`frontend/src/views/asset/ledgers/index.vue:270-281`，注释「暂无当日行情数据，保留占位符」）；后端 `get_ledger_summary` 硬编码 `daily_pnl: None`（`backend/app/domains/ledgers/views.py:341`），`list_ledgers`（views.py:113-158）根本不返回该字段。全仓 grep `daily_pnl|day_pnl|today_pnl` 仅此 2 处 + explore 页无关命中。**非数据拉取 bug，是功能从未实现**。 | **技术债务（2026-08-15 记录）**：需新增后端当日涨跌计算（持仓现价 vs 昨收，复用实时行情源）+ 前端消费展示；依赖实时行情数据源（`useRealtimeQuotes` 链路），另行排期，不随本轮视觉修复实现。 |

---

## 13-B. 探市页（免登录沙盒）P0 缺陷（2026-08-08 v4 实证 · 跟踪 #821）

> 「沙盒」不是待建功能，它就是已上线的探市页 `/explore`。以下两项为**用户可见的正确性问题**，优先级高于任何新功能。

| 缺陷 | 现象 | 根因 | 位置 |
|---|---|---|---|
| **P0-1 免登录搜不到任何资产** | 生产环境匿名访客在探市页搜索框输入代码/名称，下拉**静默空白**，用户以为「系统里没有这只票」 | 搜索走 `/api/securities/search/` + `/api/funds/search/`，但免登录白名单 `PUBLIC_PREFIXES` 只有 `/api/health` 与 `/api/temperature`；`AUTH_ENABLED=true` 时必 401，且 `Promise.allSettled` + `catch` 吞掉错误不提示 | `frontend/src/composables/useAssetSearch.ts:23-26,58-60`；`backend/app/core/auth.py:23`；**已修复（2026-08-08）**：① 后端 `PUBLIC_PREFIXES` 增加 `/api/securities/search` 与 `/api/funds/search`（精确到子路由、避免误放行同蓝图写接口），回归测试 `tests/core/test_auth_whitelist.py` 锁定该不变量；② 前端 `useAssetSearch.ts` 不再静默吞错——两数据源均失败时弹轻提示（带 5s 节流去重），部分失败仍静默保留可用结果 |
| **P0-2 热门卡片展示编造的盈亏** | 点击「沪深 300ETF/纳指 ETF/招商银行/科创 50ETF」任一热门卡片，立刻显示一个与真实成本无关的持仓收益 | `hotAssets` 硬编码 `costPrice: 4.567/1.234/34.56/0.987` 与 `quantity: 100`，未取当前价 | `frontend/src/views/explore/index.vue:809-816`；**已修复（2026-08-08）**：`hotAssets` 不再预填成本/份额，`addHotAsset` 改传 `costPrice: null, quantity: null`，走纯观察模式（成本取当前价、份额 1，盈亏恒为 0），与手工添加留空等价 |

**为什么必须优先修**：探市是免登录入口页，是新用户第一印象。P0-1 让核心交互（添加资产）在生产不可用，P0-2 直接展示虚假财务数据。两者都是「看起来做了、实际没成立」的典型，与 `docs/spec/decisions.md` D4（探市免登录）的意图冲突。

---

## 14. issue 残留缺口登记（triage-done 关闭但待办未勾选 · 2026-08-08 v3，v4 更新）

> 背景：本轮按 issue 正文「成功标准/验收清单」逐条实证，发现多个已关闭 issue 正文仍有未勾选项。按「保持关闭 + 显式登记缺口」原则，不重开，仅在此登记残留项，避免「以为关了就全做了」。

| issue | 关闭判定 | 正文未勾选 / 残留项 | 登记位置 |
|---|---|---|---|
| #796 组合年化收益率 | 功能已交付 | ~~§8.3 的 11 个单测用例仅约 6/11 覆盖~~ **已于 2026-08-08 补齐**：新增单笔买入/单笔卖出/定投后全赎/部分卖出续持/资金转入转出与内部划转配对/极端收益率与 [-1,10] 区间截断/货基与逆回购排除 | `tests/services/performance/test_xirr_engine.py`（23 条全通过，NPV 相对残差断言等价「与 Excel 一致」） |
| #661 自选功能 | 核心完成 | checklist 1 项 `[ ]`：品种不同描述维度不同（备注编辑已在 #1285 落地、分享已砍） | 待 #1286 数据底座 / #1285 消费侧 |
| #230 数据来源整合 | 整合框架完成 | 基金经理信息未同步、指数行情同步不可用 | 见 tech-debt 既有条目（基金经理信息未同步）+ `services/sync` |
| #429 交割单导入 | 导入主体完成 | 导出→#819；天天基金无数据、卖出份额推算、模板导入查重 | 导出见 #819 |
| #507 定时任务清单 | 笔记归档 | 待办（基金经理信息更新等）与 #229 重叠且未做 | 双向交叉引用 #229 |

---

## 14-B. 2026-08-14 验收清单代码实证复核发现项（高红旗登记）

> 来源：`docs/working-notes/issue-triage/auto/2026-08-14.md`（首次全量基线复核，按交付标准逐 issue 实证）。本批为"以为做了实际没做 / 文档与代码不符 / 代码存在但生产不可用"的高严重度缺口，按"保持现状 + 显式登记"原则登记，不擅自改代码、不乱关 issue。其中文档登记类（#898 / #869）本表即其落地动作。

| issue | 类型 | 实证结论（文件:行号） | 严重度 | 处理建议 |
|---|---|---|---|---|
| [#898](https://github.com/imoyao/fundmate/issues/898) | 文档机制 | 会议纪要驱动的"文档↔代码误差追踪" issue，其待办完全未回流到本文件（全库搜 `898`/`误差追踪`/`会议纪要` 0 命中） | 🔴 最高 | 本表即登记动作；后续会议纪要类误差追踪统一回流至此 |
| [#937](https://github.com/imoyao/fundmate/issues/937) | 代码缺口 | 导入持仓快照解析器与 `/inventory` 快照卡片完全未落地；仅底层 `process_buy_or_deposit` + import_hash 去重就绪（`position_service.py:235-237,259-261`），无入口触发 | 🔴 高 | 登记缺口，实现 `position_snapshot` 解析器 + 卡片（#936/#933/#928 共用依赖） |
| [#933](https://github.com/imoyao/fundmate/issues/933) | 代码缺口 | 前端统一提交层未收敛，仍双轨直写 `createPosition`（`composables/useQuickEntry.ts:40` → `BuyForm.vue:812`）；`api/importer.ts` 仅有 `confirmImport`，无 preview/submit 编排 | 🔴 高 | 打通前端 `ImportOrchestrator` 编排，消除双轨直写 |
| [#934](https://github.com/imoyao/fundmate/issues/934) | 代码缺口 | 资产简记托盘未接截图导入；`OcrImportModal.vue` 仅服务于自选（`createWatchlistItem`），未挂到 `BuyForm.vue`；OCR 能力与配额已存在（`domains/ocr/views.py:127-202`、`ai_recognizer/recognizers/txn_recognizer.py:98-99`） | 🔴 高 | 在资产简记挂 `OcrImportModal` 接 `txn_import` scenario |
| [#825](https://github.com/imoyao/fundmate/issues/825) | 代码缺口 | DB 快照导出/导入核心能力缺失（`domains/summary/views.py` 无 export/import 端点，前端仅 CSV）；full-sync 限范围已落地（`sync/orchestrator.py:88`） | 🔴 高 | 评估是否真需 DB 级快照，或降级为 CSV 导入 |
| [#894](https://github.com/imoyao/fundmate/issues/894) | 文档偏差 | 上线计划（Turso 双备份 / EdgeOne 部署）代码零落地（`auth.py:150-187` 仍单库 SQLite；后端搜 `turso/libsql/edgeone` 0 命中），相关文档仅为架构设想 | 🔴 高 | 标注 #894 为"规划/未实施"，避免给人已上线印象 |
| [#869](https://github.com/imoyao/fundmate/issues/869) | 文档缺口 | 韭圈儿 fetcher 修复已落地生效（`thermometer/jobs.py:23,109` 注册 `JiucaishuoFetcher`），但全库文档 0 反链 | 🟠 高 | 本表登记 + 反链；读者无法从文档追溯该修复 |
| 货币基金每日收益链路 | 代码缺口 | 已有 §69 登记（`nav_per_10k` 落库但无读取方，`position_service.py:148-150` 只记流水不建持仓）；本批复核确认仍属"声称可算实际不可算" | 🟠 高 | 见 §69 上线验收标准，闭环收益链路 |

---

## 15. 文档系统整合与未来用户手册规划（技术债务 · 不紧急）

> **决策背景**：用户要求"把文档系统整合，明确哪些文档作为未来用户手册"，并登记为技术债务（非紧急）。文档站**不拆离仓库**，仍留在 `fundmate` 仓内 `docs/`（`/docs` 子路径部署）；拆独立仓库会增加更新摩擦，已与用户确认。
> **范围**：本节只做"盘点 + 归类 + 缺口登记"，不立即补全内容。

### 15.1 现有文档归类（用户手册 vs 内部）

| 路径 | 归类 | 是否未来用户手册 | 备注 |
|:---|:---|:---|:---|
| `docs/guide/*`（index/export-alipay/import-efund） | 用户指南 | ✅ 核心候选 | 受众=家人/自己，纯实操步骤；仅 3 篇，缺口大 |
| `docs/features/xirr.md` `account.md` `holding-record.md` `asset-review.md` `overview.md` `watchlist.md` | 功能说明 | ✅ 候选（需从设计决策中剥离用户向部分） | 当前混含技术决策，需拆出"用户怎么用" |
| `docs/faq.md` `privacy.md` `about.md` | 站点页 | ✅ 候选 | 实际是营销/帮助站内容，需对齐 v1.6 品牌语言 |
| `docs/api/*` | API 文档 | ➖ 开发者向（非终端用户手册） | 开发者手册 |
| `docs/features/temperature-redesign.md` `temperature-archive.md` `recover-from-ai.md` | 设计/决策笔记 | ❌ 内部 | 不对外 |
| `docs/spec/*`（architecture/conventions/data-model/decisions/frontend-*/roadmap/tech-debt） | 架构/规范 | ❌ 内部 | 开发者 |
| `docs/dev/*`（31 篇）`docs/pytest/*` `docs/working-notes/*` `docs/ops/*` | 开发笔记 | ❌ 内部 | 不对外 |

### 15.2 缺口与待办（技术债务，优先级：低/不紧急）

| 问题描述 | 优先级 | 处理策略 |
|:---|:---|:---|
| **用户手册内容缺口大**：`guide/` 仅 3 篇，缺"新增持仓/更新价格/导出备份/CSV 导入"等核心流程图文 | 低（不紧急） | 按 `guide/index.md` 的"纯实操截图+步骤"标准，从 `features/` 用户向章节拆分补全 |
| **品牌名未统一**：文档站仍用"叽咕 / fundmate"，主站已定"多多贝 / Duoduobei" | 中 | ~~全站文档替换品牌名~~ ✅ 已完成（2026-08）：`docs/README.md` hero 对齐主站落地页 slogan（看见你的复利曲线 / 记账即复利·贝倍多），`about` `faq` `feedback` `privacy` 品牌名已统一为多多贝，开发者历史笔记（dev/）保留"叽咕"作历史项目名 |
| **站点页未对齐 v1.6 品牌语言**：`faq` `about` `privacy` 文案/措辞与 brand-v1.6 不一致 | 低 | 以 `docs/design/brand-v1.6.md` 为基准重写站点页文案（数据主权、不荐股不跟单等主张） |
| **文档站构建技术未定**：当前 `docs/README.md` 为 docsify 风格（`home:true`/`heroText`），钱迹参考站为 GitBook | 低 | 评估 docsify→VitePress/GitBook 迁移；用户手册结构按钱迹"产品模块 + 疑问式标题"组织 |
| **落地页视频/动效场景待补充**（参考 WorkBuddy） | 低 | WorkBuddy 在 Hero 区嵌入了产品截图/视频展示应用场景，多多贝当前为纯静态 HTML。后期可补充：(a) 工具实际使用录屏（Lottie/MP4 嵌入 Hero 或功能区）；(b) 产品界面截图轮播；(c) 数据可视化动态演示（XIRR 曲线绘制过程）。需先录制素材再编码嵌入，属于视觉打磨阶段 |
| **用户手册与开发文档物理隔离**：当前混在 `docs/` 同名目录，未来需明确发布范围（`/docs` 仅发布用户向，内部放 `/docs-internal` 或私有） | 低 | 待用户手册成形后再规划发布边界 |
---

## 16. 首页「支持导入」Logo 混排素材缺口（技术债务 · 中）

**背景**：落地页（`#ecosystem`，首页而非应用站）保留原有的「3 行横向滚动条」交互，仅把轨道内的纯文字药丸升级为「真实 Logo + 文字药丸兜底」混排（`landing.content.yml` 的 `eco.logos` / `eco.texts`）——Logo 灰度默认、悬停恢复彩色 + 红色阴影，与文字药丸同轨无缝滚动。

**当前状态**：

- 已实现：支付宝真实 SVG（`logos/alipay.svg`，取自 Simple Icons，已本地化）。
- 缺口：同花顺 / 天天基金 / 东方财富无官方独立 Logo 可取，暂以文字药丸兜底；基金标准模板 / 股票标准模板非公司，永远走文字药丸。

**素材取源评估（本机实测）**：

- `logo.dev`：海外 Cloudflare CDN，可达但 **401 需免费 token**；中文垂直金融品牌召回差，天天基金无独立域名 → 放弃。
- `DuckDuckGo favicon` / `api.iowen.cn`：本机连接超时/被墙 → 放弃。
- `iconfont.cn`（阿里矢量图标库）：**本机可达**，但搜索 API 返回 `LOGIN REQUIRED`，需登录态取 SVG；中文金融品牌收录全，是该场景首选源。
- `Simple Icons` CDN（Cloudflare）：可达、免 token，但**仅收录支付宝**（同花顺 / 东方财富 / 天天基金均 404）。

**待办（用户手动）**：

1. 登录 iconfont.cn，搜索「同花顺 / 天天基金 / 东方财富」下载 SVG，放到主站仓库 duoduobei-web 的 logo 目录（建议 `tonghuashun.svg` / `tiantian.svg` / `eastmoney.svg`）。
2. 在 duoduobei-web 仓库的落地页内容配置（对应原 `landing.content.yml` 的 `eco.logos`）追加对应项（形如 `- { name: 同花顺, icon: "logos/tonghuashun.svg" }`），对应名称从 `eco.texts` 移除。
3. 重新生成：落地页已移交主站 duoduobei-web，本仓 `build:landing` 已废弃（见 #918 / decisions.md:116），需在 duoduobei-web 仓库重新生成。
4. 版权：品牌 logo 作「支持导入平台」事实性展示一般不构成侵权，但建议统一灰度处理（已实现），避免彩色图标杂乱。

**备注**：首页与 `/frontend` 应用站是两个独立站点，本条目仅针对首页落地页。

## 16. 数据存储过度工程化审计（2026-09-10 · 依据 decisions D21）

> 触发：`#1396`（全库 `funds.company_id` 覆盖率）讨论中，用户提出「记账软件的数据策略应是用户触达驱动，而非全库完整性驱动」，并要求审计代码中已存在的过度工程化。
> 审计方法：本地真库（`backend/invest.db`，1.22 GB）行数/填充率实测 + 全仓 grep 读写方核实 + `sync_logs` 运行史核对。**全部结论均有 file:line 或 SQL 计数支撑。**
> 处置约定：**本条只记录不修改代码**（`conventions.md` §16.3）。★ = 须另开 issue 跟踪。

### 16.1 实测快照

| 表 | 库内 | 用户实际触达 | 结论 |
|---|---|---|---|
| `funds` | 26,938 行 | **117 只**（`positions ∪ watchlist ∪ transactions` 去重 6 位码） | 99.6% 用不上 |
| `daily_worth` | 7,539,287 行 / 3,427 只 | **112 只** | 96.7% 用不上 |
| `money_fund_daily_worth` | 1,215,108 行 | — | 待评估 |
| `fund_managers` | 34,809 行 | — | 全量关系 |
| `index_constituents` | 7,514 行 | — | 全量成分 |

`sync_logs` 单次运行实测：`fund_nav` → `total=357, success=1,198,302, duration=448s`（一次写 120 万行净值）；`fund_manager` → `total=34,809, 416s`；`index_daily` → `10 项, 100s`。

### 16.2 发现清单

| # | 位置 | 问题 | 严重性 | 处置 |
|---|---|---|---|---|
| 1 ★ | `services/sync/jobs/fund_meta_job.py:50,71-82` | `existing = {f.fund_code: f for f in self.db.query(Fund).all()}`（全库 26,938 条）后 `for code, fund in existing.items(): self.adapter.fetch_fund_top_holdings(code)` → `ak.fund_portfolio_hold_em` **真·逐只 HTTP**。docstring 却称「本地只存用户核心池，**不把全市场基金灌进库**」——与 `fund_list_job` 实际把全市场灌入 `funds` **互相矛盾**。`orchestrator.py:388` 以 `['__full__']` 调它。**因从未跑通才未引爆**：`scale`/`recent_shares`/`equity_position` 填充率全 0%，`sync_logs` 无 `fund_meta` 记录。一旦执行即撞东财限流。 | 🔴 限流炸弹 | ✅ 已闭环（#1403，2026-09-11）：拆为两个 job —— `fund_scale`（单次调用返回全市场列表，§4.3.3 允许全量）与 `fund_position`（逐只，仅核心池 + 硬上限 500；`__full__` 与空 targets **显式跳过**，不再退化全库） |
| 2 | `services/cross_domain.py:95-104` | `_market_fetch` **忽略传入的 `_keys`**，`for f in db.query(Fund).all()` 把全库 26,938 个 ORM 实体加载进内存——与同函数上方注释「market_columns：预留，限定 market 侧取回的字段（**避免每次取全表**）」意图**完全相反**。**核实修正（勿沿用初判）**：全仓检索确认该模块**当前零生产调用方**（`backend/app/` 内除自身外无引用，仅 `tests/core/test_cross_domain.py` 使用），故**不是热路径缺陷，而是「零消费者的潜在炸弹」**——一旦有人按模块设计意图接入「自选 + 市场资料」联合查询，即为每次请求全表扫描。附带讽刺：该模块正是 2026-09-09 从 `services/common/`（当时被判为「为分层而分层」的空壳包）上提保留下来的，而它自身如今也成了无消费者的孤立模块。 | 🟡 潜在（无调用方） | ✅ 已修复（#1404）：抽出 `fetch_market_records_by_keys` 按 keys 过滤，不再全表加载。**仍无生产调用方**，接入前须复核 |
| 3 | `services/sync/jobs/fund_list_job.py:50-87` | docstring「基金列表同步任务（**全量**）」实为只增不改（`_deduplicate_by_unique_key` 只保留库里不存在的新基金）。实测 `sync_logs`：`total=1, success=0, skipped=26,927`。名称 / 契约谎报误导后来人。 | 🟠 契约谎报 | ✅ 已闭环（#1402）：docstring 改为如实描述「只增不改」+ 测试锁定 |
| 4 | `services/sync/jobs/fund_manager_job.py:37` | `codes = targets if targets else self._get_all_fund_codes()`——**空 targets 静默退化为全库**，与 `fund_detail_enrich_job`（空 targets 返回「无基金需要补充详情」）语义**相反**。注：该 job 走 `ak.fund_manager_em()` 一次全量 + 本地筛选，无速率风险，但语义陷阱须清除。 | 🟠 语义陷阱 | ✅ 已闭环（#1402）：语义写明「空 targets = 全量回填」+ 3 条测试锁定。**原判有误，见 §16.4** |
| 5 | `domains/funds/models.py` | `funds` 表 22 列中 7 列填充率为 0%（`is_fe_charge` 100% 但全为默认值）。**原判「死列 / 零读者」有误**——2026-09-11 逐列复核后按**成因**分四类，处置各不相同：① **源不提供** `risk_level`（映射与写入代码均在位：`akshare_adapter.py:385-397` + `fund_detail_enrich_job.py:162`，但实测 `ak.fund_info_ths` 18 字段、`ak.fund_individual_basic_info_xq` 14 字段**均不含「风险等级」**；同 job 写的 `benchmark` 有 11.51% 填充率，证明 job 跑过）；② **回填链路未跑通** `scale` / `recent_shares` / `equity_position`（**是 #1285 明确要展示的「基金：规模 / 股票仓位」正式字段**，底座由 #1286 定义、#1358 落地模型，填充为空是因为回填 job 从未跑通，见本表第 1 条）；③ **v1 迁移遗留** `symbol_prefix` / `is_fe_charge`（v1 备份 `.backup-v1-2026-08-01/fundmate/data/dkhs/base.py` 内有真实取数逻辑，v2 换 akshare 后未接）；④ **功能未启用** `pinyin_full`（`fund_service.py:216` 搜索只用 `pinyin_abbr`）。 | 🟡 字段债 | ✅ 已结论（2026-09-11 用户拍板**全部保留**）：① 待换源或按投资类型估算后标注「估算」；② 由拆分后的 `fund_scale` / `fund_position` 回填；③④ 保留待用。**禁止按「0% 填充」直接删列**——同一条指标下四种成因的处置完全不同 |
| 6 | 库内（非仓库） | **14 张游离表**不在 `DATA_DOMAIN_REGISTRY`：9 张修复脚本遗留备份（`positions_name_repair_backup_20260907` 126 行、`transactions_name_repair_backup_20260907` 1460 行、`transactions_qty_repair_backup_20260826` 66 行、`positions_backup`/`positions_backup_v2`/`assets_backup`/`positions_current_backup`/`assets_name_repair_backup_20260907`/`positions_qty_repair_backup_20260826`）、`sales_broker_mappings`（4 行，代码零引用）、`temperature_single_values`/`temperature_multi_items`/`temperature_composites`（0 行，已改名 `market_*` 后未清理）。 | 🟡 卫生 | 登记，清理须用户拍板 |
| 7 | `services/thermometer/service.py:36,144,202` | docstring 仍写「保存单值指标到数据库（**新表 temperature_single_values**）」「（新表 temperature_composites）」「（新表 temperature_multi_items）」，实际写入 `MarketSingleValue`(`market_single_values`) / `MarketComposite` / `MarketMultiItem`。**注释漂移**。 | 🟡 注释 | ✅ 已闭环（#1404）：docstring 改为真实表名 `market_single_values` / `market_composites` / `market_multi_items` |
| 8 ★ | `services/sync/orchestrator.py:341-358` | `_execute_job` 捕获 `job.run` 抛出的异常并返回 `{'status':'error'}`，但 `_save_sync_log` 只在 `run_job` 内部（:338）于 `job.run` **成功返回后**执行——**抛错时全链路无日志**。后果：`sync_logs` 仅有 10 个 `job_name`，`fund_meta`/`fund_type`/`index_catalog`/`convertible_bond`/`dividend_split`/`asset_snapshot`/`advisor_portfolio` 无任何记录，「某 job 到底跑没跑过」无法从日志回答。 | 🟠 可观测性 | ✅ 已闭环（#1402）：`_execute_job` 异常路径新增 `_save_error_sync_log` + 3 条边界测试 |

### 16.3 制度性修复（已完成，另见）

- 新建 [`data-strategy.md`](./data-strategy.md)（L1~L4 分层 + 数据准入四问 + 表/列/job 准入细则）。
- `conventions.md` §16.2 增补**数据维度**条款（冻结区改动，依据 `decisions.md` D21）。
- `AGENTS.md` 增「数据策略（按需存、禁止全量堆砌）」硬约束节，作为 PR 流程闸门。
- `#1396` 验收口径收敛为「用户触达基金的公司解析率 ≥95%」，全库覆盖率移出验收。

### 16.4 闭环记录：契约类三条（2026-09-11 · #1402）

- **第 3 条（`fund_list` 契约谎报）**：docstring 由「基金列表同步任务（全量）」改为如实描述
  「**只增不改 / insert-only**」，并新增测试 `test_existing_fund_is_not_updated` 锁定
  「已存在基金的名称 / 类型 / 状态变更不会同步」。流程不变，仅消除误导。

- **第 4 条（空 targets 语义）｜原判有误，特此更正**：原文称「空 targets 的正确语义是
  『无需处理、跳过』」，并以 `fund_detail_enrich_job` 作对照。核实后该前提**不成立**：

  - `fund_type_job._fetch_data` 的 docstring 明确写着「targets 为空（全量回填）时返回全部」；
  - `base.run` 本就是按「`targets is None` → 子类自己获取全部数据（适用于全量列表 Job）」
    设计的，源码注释同上；
  - `fund_detail_enrich_job` 走**自定义 run 流程**，它继承的基类 `_fetch_data` 只是返回 `[]`
    的占位实现，与 `fund_manager_job` **不可比**；
  - `run_all_jobs` 传给 `fund_manager` 的是 `fund_targets` 列表——空列表在 `base.run` 的
    `targets == []` 分支就已跳过，**根本流不到 `_fetch_data`**。「退化全库」只在
    `targets is None`（CLI 直调，如 `pdm run sync --job fund_manager`）时可达，
    而那正是设计中的全量回填路径。

  故本次**只补文档与测试锁定，不改行为**。若按原文改成「跳过」，上述 CLI 调用会变成空操作，
  属回归。三条测试（None→全量 / []→跳过不抓取 / 显式→只处理目标）已把三态钉死。

- **第 8 条（异常无审计）**：`orchestrator` 新增 `_save_error_sync_log`，job 抛异常时同样落
  `status=error` 行，`error_detail` 带原文，`data_source` 取自 job 适配器。防御三个边界：
  `snapshot_time` 为 `None`（`started_at` 是 NOT NULL 列）、`job_name` 未注册（避免 KeyError
  顶替原始异常）、审计自身写库失败（回滚并降级为日志，不掩盖真因）。

---

## 2026-08-04 OOM 修复记录

### 问题
前端 `pnpm run build` 因 JavaScript heap OOM 失败，`--max-old-space-size=8192`（8GB）仍不足，阻塞生产部署。

### 根因分析（不调内存，直接排查）
经排查，OOM 由四个因素叠加导致，非单一原因：

#### ① 致命级：无 manualChunks 分包（vite.config.ts）
Rollup 在 build 阶段将 111 个 `.vue` 文件 + 全部依赖合并到极少 chunk 内，模块图随文件数增长，内存峰值远超合理范围。这是 OOM 的**首要原因**。

#### ② 严重级：ECharts 全量引入（8 处）
8 个文件直接 `import * as echarts from "echarts"`，ECharts 6 完整包约 1MB+ 未压缩，每个使用它的 chunk 都独立打包一份。仅 2 个文件使用了按需引入。另外 `temperature/index.vue` 有独立的 `use([...])` 注册（与全局注册重复）。

涉及文件：
| 文件 | 改动 |
|---|---|
| `src/views/welcome/index.vue` | `import * as echarts from "echarts"` → `import echarts from "@/plugins/echarts"` |
| `src/views/asset/Overview.vue` | 同上 |
| `src/views/asset/ledgers/detail.vue` | 同上 |
| `src/views/asset/IntelligentAnalysis.vue` | 同上 |
| `src/views/asset/AssetPanorama.vue` | 同上 |
| `src/views/asset/AssetOverview.vue` | 同上 |
| `src/views/account/InvestmentAnalysis.vue` | 同上 |
| `src/components/Charts/SankeyChart.vue` | 同上 |
| `src/views/temperature/index.vue` | 移除冗余 `use([...])` 独立注册 |

| #### ③ 中等级：@iconify/json 巨型依赖
| `@iconify/json` 包含所有图标集，node_modules 超 200MB。项目实际只用 `@iconify-json/ep`（Element Plus 图标），源码零引用 `@iconify/json`。unplugin-icons 构建时可能解析它。
| 
| #### ④ 严重级（暂缓）：Element Plus 伪按需 + 全量 CSS
| `elementPlus.ts` 一次性注册约 100+ 个组件，`main.ts` 引入全量 CSS（`element-plus/dist/index.css`），体积接近全量引入。改为 `unplugin-vue-components` 自动按需可进一步优化，但改动面大，**本次暂缓**。
| 
| ### 修复措施（已完成）
| 
| 步骤 | 操作 | 文件 |
|------|------|------|
| **1** | 添加 `manualChunks` 分包（vue/echarts/element-plus/pureAdmin/utils 独立 chunk） | `vite.config.ts` |
| **2** | ECharts 统一按需引入：全局注册（`plugins/echarts.ts`）+ 8 文件改为 `import echarts from "@/plugins/echarts"` + main.ts 启用 `useEcharts` | `plugins/echarts.ts` / `main.ts` + 9 个 `.vue` |
| **3** | `plugins/echarts.ts` 补上 `SankeyChart`（`SankeyChart.vue` 需要） | `plugins/echarts.ts` |
| **4** | 移除 `@iconify/json` 依赖 + 清理 `build/optimize.ts` 中的 exclude 引用 | `package.json` / `build/optimize.ts` |
| 
| ### 验证
- **typecheck**：`vue-tsc --noEmit` 无新增错误（仅项目原有 TS 错误，与本次改动无关）
- **echarts 相关**：typecheck 中无任何 echarts 相关类型错误
- **build**：由于环境限制无法完整跑 build（shell 误判 vite 为 watch 命令），但 typecheck 通过 + 所有导入路径已确保正确。建议用户本地执行 `pnpm run build` 最终确认。
| 
| ### 决策
- **Element Plus 按需引入（unplugin-vue-components）暂缓**：改动面大（需修改 `elementPlus.ts` 全局注册方式 + 移除全量 CSS + 逐个确认组件），不阻塞 OOM 修复
- **不调大内存**：按用户要求，通过代码层面优化解决，非堆内存扩增
| 
| ### 剩余风险
| 风险 | 说明 |
|------|------|
| 样式回归未做 | ECharts 功能不受影响（只是导入路径变化），但依赖升级带来的样式变化仍需人工核对 |
| Element Plus 全量 CSS | 仍引入 ~800KB 全量 CSS，后续可优化 |
| Build 最终验证 | 需用户本地执行 `pnpm run build` 确认通过（环境限制无法完整执行） |

> **历史提示（2026-10-11 已修复，保留供追溯）**：本段与下方「2026-08-04 OOM 修复记录」两处曾整段是带行号前缀的粘贴产物（每行形如「行号 + 冒号/竖线 + 原文」，另夹带字面量 `plainplainplain…`），导致标题降级、表格不渲染。已于 2026-10-11 修复：剥离 158–160 与 254–308 两段共 **55 行**的行号前缀，并清除 `plain` 残留。**当时的诊断范围偏大**（记为「86 行整段损坏」，实测仅两段共 55 行带前缀，段内其余内容本身完好）；修法②「从提交取原文」**不可行**——核实`git log -S` 后确认损坏在 `06b3e9e7e`（上一次全库 `lint-md --fix`）之前即已存在，父提交中同样带前缀，历史里没有完好原文。

## 2026-09-11 仓库治理：CI 守卫与合并门禁（修复 3 项 + 开口 1 项）

触发：PR #1399 在「前端类型检查 + Lint + 构建」**红灯**（stylelint 报 1 条属性顺序）的状态下被合并进 `dev`，而仓库当时没有任何机制阻止。复核时另发现守卫本身是死代码。

| # | 事项 | 状态 |
|---|------|------|
| 1 | `ci.yml` 的 `guard-direct-push` job 触发条件写的是 `branches: [M]` / `refs/heads/M`——`M` 是**早已随分支清理删除的历史分支**，该 job 自创建起**一次都没有运行过**，`main` 实际处于「无保护 + 无守卫」状态 | ✅ 已修复（改指 `main`，展示名与报错文案同步） |
| 2 | `ci.yml` 的乱码守卫 job id 为 `mojibake-guard`（含连字符）——GitHub 表达式里 `needs.mojibake-guard` 会被解析成**减法**，既无法被别的 job 引用，也就无法纳入汇总结论 | ✅ 已修复（job id → `mojibake_guard`；展示名「乱码守卫 (mojibake)」不变，AGENTS.md §编码安全 引用文案同步） |
| 3 | 合并门禁需要一个**单一权威** required check：直接 require `backend` / `frontend` 会在「本次未改该目录 → job 被 paths-filter 跳过」时产生 `skipped` 判定歧义，易出现「Expected 永远等待」把正常 PR 卡死 | ✅ 已落地（新增 `gate` job，display name「质量门禁汇总」；失败/取消即不通过，`skipped` 视为通过） |
| 4 | **合并门禁的效力与仓库可见性强耦合**：required status check 由 GitHub branch protection 承载，**只在仓库为 public（或账户为付费计划）时生效**。若切回 private 且无付费计划，GitHub 会停用 protection，`质量门禁汇总` 随之消失——红灯**不再阻止合并**，门禁降级为「PR 上可见的信号」 | ⚠️ 开口项（平台约束，无代码解法） |

第 4 项的缓解与判定口径：

- 兜底守卫 `guard-direct-push`（拦直推 `main`）**与可见性无关**，任何状态下都生效；但**拦不住「红灯 PR 被点合并」**。
- 因此 private 状态下唯一防线是**人工规则**：合并前必须确认 `质量门禁汇总` 为绿。该口径已写入 `AGENTS.md` 项目概述，避免「以为有门禁」的误判。
- 长期私有化的两种正解：① 升级到含保护分支的付费计划；② 改走「合并后检出」守卫（`push` 到 `dev` 时回查该提交所属 PR 的检查结论，红灯则开 issue 并使 run 失败）——**当前不实施**：单人维护、红灯在 PR 页一眼可见，加检测器属过度工程。

附：本文件 158–160 与 254–308 两段的行号前缀残留（见上方历史提示）已于 2026-10-11 单独清理完毕，与本轮治理无关。清理时踩到的两个坑记录在此，供后续复用：① **表格必须顶格**——直接按行首缩进删前缀会让表格整体失效，须把竖线提到行首；② **竖线不一定是表格**——55 行里 11 行是真表格、5 行实为以减号开头的列表项，须按内容自身形态判定，不能一律补竖线。

配套决策见 `docs/spec/decisions.md` 2026-09-11 行（D22）；授权变更见根 `LICENSE`、`README.md`「授权与使用限制」与 `AGENTS.md` 核心约束「授权与可见性」。

## 2026-09-18 死媒体块覆盖：MetricGrid 已修，其余同类待逐个复核（#1576）

触发：#1571 实测发现 `MetricGrid` 的两条 `@media`（`--metric-basis: 240px` / `100%`）排在基础声明
`.metric-grid { --metric-basis: 200px }` **之前**——媒体查询不改变特异性，同特异性下后写的规则胜出，
故两档**从未生效**（320~1920 全档实测恒为 `200px`）。与 #1557（暗色令牌被 `colors.css` 的 `:root`
同特异性压掉）同属「**源序即语义**」这一类。

| # | 事项 | 状态 |
|---|------|------|
| 1 | `MetricGrid` 两条响应式块移到基础声明之后，并改用 `bp.below("lg"/"sm")`（Tailwind 对齐） | ✅ 已修（#1576；边界随之外移 `960→1023`、`560→639`，9 档 before/after 实测） |
| 2 | 全仓扫描「媒体块内声明被其后同选择器规则覆盖」的同类写法 | ✅ **已归零**（2026-09-18）：第 1 批 `MetricGrid`（#1580）、第 2 批探市页 3 处（#1583）、第 3 批组件级 3 处（#1588）、第 4 批 Aggregation/LedgerCard/login 13 处（#1590）、第 5 批 `profile` 7 处 + `element-plus.scss` 2 处（本批）均已移到基础声明之后。审计器残留的 1 处命中为**注释文本误报**（注释里写了选择器名），非真缺陷 |
| 3 | 是否新增硬守卫（自动检测该类死代码） | ❌ **不做**（理由见 `decisions.md` 2026-09-18：静态近似信噪比不足；且 `stylelint --fix` 这个制造器已由 `order/order` 槽位修正堵住）。**可复活**：把本次一次性扫描器升级为「冻结基线 + 只拦新增」的 warn 模式守卫 |

候选分布（文件 → 命中数，均为「媒体块内声明 + 其后同名规则」，需人工复核）：
`Aggregation/AggregationDimensionTabs.vue` 2、`Aggregation/AggregationProductCard.vue` 3、
`MetricCard/index.vue` 1、`TemperatureGaugeCard/index.vue` 1、`style/element-plus.scss` 2、
`views/asset/favorites/components/RoadEmptyState.vue` 1、`views/asset/ledgers/components/LedgerCard.vue` 3、
~~`views/explore/components/ExploreDetailPanel.vue` 2~~（已修）、~~`views/explore/components/ExploreTemperatureDashboard.vue` 1~~（已修）、
`views/login/index.vue` 3、`views/login/reset-password.vue` 2、`views/profile/index.vue` 7。

位置清单见 **#1576 评论**（含文件:行号与属性名；探市页 3 处已随 #1583 修复，不再列出）。
完整 29 条位置清单见 **#1576 评论**（含文件:行号与属性名）。

## 2026-09-18 公共 `SectionHeader` 操作槽在窄屏不换行（#1585 范围外发现）

`frontend/src/components/SectionHeader/index.vue` 的 `.section-header__action` 是
`inline-flex` + `flex-shrink: 0`，而 `.section-header` 是默认 `nowrap` 的 flex 行——
操作槽内容较宽时**既不能换行也不能收缩**，会把卡片（进而把文档）撑出视口。

- 探市详情面板（「行业 / 赛道排行」的操作槽 ≈414px）已在 **#1585** 用**页面内的 `:deep()` 覆盖**修掉
  （320/375 文档溢出 155 / 100 → **0**；≥640 逐字不变），**未改公共组件**；
- 其余带较宽操作槽、同样使用该组件的页面（`Aggregation/*`、`inventory` 等）**存在同样的风险**，
  待逐个量测后决定走「就地覆盖」还是「公共组件放开换行 + `min-width: 0`」——
  后者一动全体变版、需一次性肉眼验收，属独立决策。

## 2026-09-18 文字色 WCAG 扫描：探市页已归零，保留项与跨页面残留登记（#1586）

卡内交付：#1589（审计器 `scripts/audit_text_contrast.mjs`）、#1591（13 处底色级令牌换 `-ink` +
`--color-fall-ink` 校准到 AA）、本轮（探市页 29 处 `--text-tertiary` + 3 处 `--text-disabled` 收敛）。

### 已修（**探市页不达标项已归零**，可用审计器复核）

| 类别 | 处数 | 处置 |
|---|---|---|
| 底色级令牌当文字色（全站） | 13 | ✅ 换同名 `-ink`（#1591） |
| `--text-tertiary` 作正文（探市页） | 26 | ✅ 换 `--text-tertiary-ink`（3.57~3.69 → 5.78~5.98:1） |
| `--text-disabled` 作可读信息（探市页） | 3 | ✅ 换 `--text-tertiary-ink`（1.71~1.77 → 5.78~5.98:1） |

复核命令：`node scripts/audit_text_contrast.mjs --scope explore --all`
→ 目标类 **0 处**、不达标 **0 处**、豁免 **3 处**。

### 保留不改（**代码内有 `audit-text-contrast: exempt` 指令 + 理由**）

判断依据：WCAG 1.4.11 对**非文本图形**只要求 3:1，而 `--text-tertiary` 实测 3.57~3.69:1 —— 达标；
改用 `-ink`（5.78:1）会让图标与相邻正文同权，反而压平层级。

| 位置 | 元素 | 说明 |
|---|---|---|
| `views/explore/components/detail/MetricDetailTable.vue` | `.info-icon` | `el-icon` 图标字形（tooltip 触发） |
| `views/explore/components/ExploreAssetOverview.vue` | `.asof-bar__icon` | `ep:info-filled` 图标字形 |
| `views/explore/index.vue` | `.auth-guide__close` | 28×28 图标按钮（`ep:close`） |

**豁免是"有理由的保留"，不是白名单**：指令必须带理由文本；新增豁免会被审计器单列，不会被静默吸收。

### 开口项（**未做，需拍板/另立卡**）

| # | 事项 | 状态 |
|---|------|------|
| 1 | ~~`--text-tertiary-ink` 与 `--text-secondary` 层级倒挂~~（亮 5.98 vs 5.77、暗 7.55 vs 6.42） | ✅ **已实施**（2026-09-18 色阶归位，见下节） |
| 2 | `--text-disabled`（亮 1.77:1）全站仍有 20 处 `color:` 用法，其中「真禁用控件」（如 `pure-segmented-item-disabled`）可豁免，其余需逐处分类 | ❌ 另立卡 |
| 3 | **跨页面残留**：`--text-tertiary` 全站 253 处中探市页已清，其余（`Aggregation/*`、`ledgers`、`login`、`watchlist`，以及**共享组件 `PageFooter` / `PageHeaderBar`**）未逐处判定。**真机 axe 口径下探市页本身也仍有 13 处**（PageFooter 12 + PageHeaderBar 1）——即「静态口径已清零」≠「真机口径已清零」 | ❌ 另立卡（新卡已开） |
| 4 | **品牌实底按钮白字不达标**：`#ffffff` on `--brand-700`（`#e34f38`）= **3.85:1**，暗端 `#d45a44` = **3.92:1**，均低于 AA 正文 4.5:1。design.md 现行规定「主按钮 = 品牌底 + 白字」，故属**设计系统级**问题；修补须下调按钮底色明度（色相锚定规则允许），会改变全站主按钮观感 —— 需拍板 | ❌ 另立卡（需拍板） |
| 5 | `--color-fall-ink` 落在**带色底**（`#f5f1e4`）上仅 **4.48:1**，差 0.02 达标；静态脚本只按页底 / 卡底算，看不见带色底 | ❌ 另立卡 |
| 6 | 把审计器接进 CI 门禁 | ❌ **不做**（静态器同上）；真机 axe 亦**不进 per-PR**（要起浏览器 + dev server，成本不划算），维持「手动跑、看报告」 |

### 已实施：`--text-tertiary-ink` 色阶归位（2026-09-18，#1586）

**规则来源**：`design.md` / `design.dark.md` —— 同族颜色**锚定色相与饱和度、只调明度**；
品牌珊瑚（亮 `#E34F38` / 暗 `#D45A44`，同为 HSL 8°）是全局色相锚点，**不得改动其色相**。

原值 `#6B6258` **三个维度都脱离了本族色阶**：H 31.6°（族 36.0°）、S 9.7%（族 8.0%）、L 38.2%（族 39.0%）
→ 结果比 `--text-secondary` 还深（5.98 vs 5.77），**辅助文字反压次要文字**。

| 端 | 旧 | 新 | 白 / 卡底 | 页底 | **最严底** |
|---|---|---|---|---|---|
| 亮 | `#6B6258` | `#716A60`（35.3°, 8.1%, 41.0%） | 5.98 → 5.34 | 5.78 → 5.17 | 5.28 → **4.59**（`--bg-hover`） |
| 暗 | `72%` | `58%` | 7.55 → 5.40 | 8.12 → 5.70 | 6.49 → **4.79**（`--bg-hover`） |

两端归位后均为严格单调：primary > secondary > **tertiary-ink** > tertiary > disabled。

**为什么阶梯幅度只有 0.43 个对比度点**：AA 地板 4.5 + 最严底 `--bg-hover` 把可用区间夹得很窄
—— 明度再抬一档（L=42%，白底 5.11:1）在最严底上只剩 **4.39:1** 不达标。故**优先保 AA、牺牲阶梯幅度**；
要真正拉开三级视觉间距，须同时下调 `--text-secondary` 的明度（波及全站次要文字），属独立决策。

### 附：真机 axe 对比度回归（`scripts/axe_contrast_audit.mjs`，2026-09-18）

`design.md` 的 Focus & Accessibility 写着「所有 CSS 变量（颜色）变更**必须**通过 axe-core 或 Lighthouse
进行对比度回归测试……禁止在无自动化验证的情况下修改 `--text-*`」——**该约束此前只有文档、没有实现**
（全仓检索零命中）。本卡补上：零新依赖（CDP 驱动系统 Edge + 注入官方 axe-core，不下载 chromium、不动 lockfile）。

```bash
node scripts/axe_contrast_audit.mjs --routes /explore,/profile          # 亮色
node scripts/axe_contrast_audit.mjs --theme dark --routes /explore      # 暗色
```

（须先有 dev server；`--no-cookie` 用于免登录路由。输出含**页面自证**：用 dev 构建的 `data-insp-path`
回显真实源文件——实测踩过「落点悄悄变成别的页面」：本应用是 **hash 路由**，且登录态会让 `/explore` 改道，
两者都曾让我量到 `welcome` 页的 DOM 却以为在测探市。）

**它一次就抓到静态脚本看不见的两类：**

1. **继承来的颜色**：静态器按 `color: var(--token)` 声明归属，axe 看的是**渲染后的元素** ——
   祖先规则设色、后代文本继承时，静态器会把违规算在祖先上或直接漏掉；
2. **有效背景 ≠ 页底/卡底**：如 `--color-fall-ink` 落在带色底 `#f5f1e4` 上只有 4.48:1。

因此**「静态口径清零」不再等于「页面达标」**。两个口径的职责：静态器用于**施工清单**（快、可解释、可逐处定位），
axe 用于**验收**（真、可回归）。本次 token 变更的前后对比：`/explore` 违规节点 **17 → 17，新增 0、消失 0、
逐节点完全一致**（即该变更**未引入任何回归**），其 AA 安全性由上面的多底色矩阵保证。

### 附：本轮修掉的**三个**取证工具缺陷（比逐处替换更要紧）

1. **字号判定方向错**：原实现只在 `color:` 行**之后**找 `font-size`，而本仓绝大多数规则把
   `font-size` 写在 `color:` **之前**（`.bias-updated { font-size: 12px; color: … }`），
   于是全部退化成 `[字号?]`、一律按 4.5:1 判 —— 系统性把"大字达标"误报成"不达标"。
   已改为沿「最内层规则 → 外层规则」逐级取（SCSS 嵌套把 `font-size` 写在祖先规则里也能取到）。
2. **暗色端零覆盖**：暗色令牌是 `rgb(237 234 229 / N%)` 半透明写法，原 `parseHex` 直接返回 `null`
   并 `continue` —— **所有暗色 `color:` 用法从未被计算过**。已加 alpha 合成（按各自背景合成后再算对比度）。
3. **跨主题取值**（补回归测试时当场抓到）：暗色行的「换 `-ink` 后 X:1」建议原先一律拿**亮色** `-ink` 值算，
   给出「换完仍是 2.67:1」的误导性建议；暗色 `-ink` 对暗卡实为 7.55:1。已改为与当前行同主题取值。

同时更正 `design.md` / `design.dark.md` 中 8 个文字令牌里 **7 个失实的对比度数字**
（亮端 `--text-tertiary` 记 4.8:1"✅"、实测 3.69:1；`--text-disabled` 记 3.1:1、实测 1.77:1；
暗端 15.2/9.8/5.6/2.8:1 全部偏高）。**"4.8:1 ✅" 这个错数字正是 253 处不达标用法长期未被发现的原因。**

## 2026-09-18 文字色收敛（二）批次 1：A/B 类全量 + `--brand-*` / `--text-inverse` 口径归位（#1599）

承接 #1586 / #1598。**静态口径已零残留**，真机 axe 亦大幅下降；本批次同时补掉审计器的 3 个「静默漏洞」。

### 已修（合计 205 处）

| 类别 | 处数 | 处置 |
|---|---|---|
| A 类 `--text-tertiary` 作正文（全站 66 个文件） | 192 | → `--text-tertiary-ink`（其中 1 处行尾带注释、被施工脚本的严格断言漏掉，后补） |
| B 类 `--text-disabled` 作**占位 / 待填 / 来源标记** | 7 | → `--text-tertiary-ink`：`.wqv-empty`「—」、`.cell-pending`（**可点击**待填单元格，非禁用）、`.bond-empty` / `.index-val-empty` / `.dd-empty` / `.link-empty`、`market-footer__source--dev` |
| `color: var(--brand-*)`（真机实证 + 可静态配对） | 6 | → `--color-rise-ink`：`PageFooter` 链接 5 处、`GhostDuplicateBanner` 5 处。原 `--brand-700` 页底 3.73:1、品牌底 3.61:1，且违反 design.md「业务代码禁止直接调用 `--brand-*`」；`--color-rise-ink`（`#c0341f`）色相 8° 同族、页底 5.41:1 |

### 已登记豁免（+7）

真 `:disabled` / `.is-disabled` 控件 7 处（`.ocr-primary-btn:disabled`×2、`.pure-segmented-item-disabled`×2、
`.batch-delete-btn:disabled`(+`:hover`)、`.field-block__save.is-disabled`、暗色 `dark.scss` 同款）→
代码内 `audit-text-contrast: exempt <理由>`，理由写明「WCAG 1.4.3 inactive component 豁免」**并注明
「无数据占位符不适用本豁免」**（那是信息，须用 `--text-tertiary-ink`）。豁免总数 3 → 10。

### 真机 axe 前后（同路由 `/profile,/asset/ledgers,/`、同 axe-core 版本、亮暗各一遍）

| 档 | 前 | 后 | 回归 | 修好 |
|---|---|---|---|---|
| 亮 | 34 | **23** | 0 | 11 |
| 暗 | 23 | **12** | 0 | 11 |

同时输出亮暗双档全页截图（`--shot <dir>`），供共享组件「一改全站变版」的肉眼复核。

### 审计器再补 3 个「静默漏洞」（工具缺陷累计 5 个）

1. `--text-inverse`（20 处）此前被判「不达标」—— 它按定义是**品牌 / 彩色实底上的反色白字**，
   拿中性基准底算恒为 1.00:1。现单列「静态不可判定」，判定交 axe。
2. **`color: var(--brand-*)` 两个分类桶都不收 → 被静默忽略**（既非「有同名 `-ink` 的底色级」，
   也非 `--text-*`）。实测 92 处。现单列「品牌色当文字色」段（给规模 + 基准底对比度，
   逐条位置加 `--brand-detail`），判定交 axe。
3. 豁免理由含 Markdown 加粗（`**…**`）时被 `*` 截断成半句 → 改为按行取满再剥尾部记号。

回归用例 18 → **21**（新增 inverse / brand 两条 + 一条「新增分类不得漏报 B 类」）。
**反向验证**：把两个新分类禁用 → 3 条用例转红；恢复 → 全绿。

### 开口项（批次 2 起，同一张卡）

| # | 事项 | 依据 |
|---|---|---|
| 1 | **模板内联样式 163 处**：`style="color: var(--text-tertiary)"` 与 `:style="{ color: 'var(--text-tertiary)' }"` 两种写法。静态器**读不到**（盲区③，已写进脚本「已知局限」不再静默），真机 axe 会现形 | 计数 163，集中在 `QuickEntry/BuyForm·SellForm·DividendForm` 等 |
| 2 | **`--brand-*` 当文字 92 处**：brand-100~600 对白底仅 1.5~3.0:1；但**判定依赖有效背景**（品牌实底上浅色调可能是刻意的）→ 须逐处真机判定。真机剩余 13 处含 `SidebarLogo` 6、`lay-tag` 2、`SidebarItem` 2、`profile` 2、`welcome` 1 —— 其中侧边栏 logo 属**品牌标识**，改色是设计取舍 | 静态段 + axe |
| 3 | Element Plus 内置 `--el-color-danger`（`#f56c6c`）作文字 on `--bg-muted` = **2.70:1** | axe；上游默认色，需覆盖或改语义令牌 |
| 4 | 盲区①「继承来的颜色」：静态器按 `color:` **声明**归属，祖先设色、后代继承时量不到（welcome / ledgers 各有命中） | axe 与静态器结果差 |

复跑：`node scripts/audit_text_contrast.mjs --all`（静态）；
`node scripts/axe_contrast_audit.mjs --routes /profile,/asset/ledgers,/ --shot <dir>`（真机 + 截图）。

## 2026-09-19 设计令牌命名分层 + `--tag-*` 收敛为 `--palette-*`（#1602 收尾）

卡 1（#1603 清 14 个自引用令牌）与卡 2/3（#1604 合并危险色双份定义 + 品种色板收敛）此前已合入。
本卡收尾剩两项，并顺带查实 #1604 的一处漏改。

### 已完成

| 项 | 处置 |
|---|---|
| 非语义色名收敛 | `--tag-*` → `--palette-*`（12 色板定义 + 引用共 54 处机械改名，**值零变化**，以「改名前后定义值序列逐行 diff」验证） |
| 死令牌 | 删 `--tag-muted-blue-20` / `--tag-thistle-20`（零引用；派生一律 `color-mix`，同本卡既有规则） |
| 命名分层约定 | 三层（primitive / semantic / domain）+「新增令牌先判层」准入规则 + 三条禁止项 → `conventions.md` §3.11；决策见 `decisions.md` 2026-09-19 行 |
| **#1604 漏改（本卡唯一可见颜色变更）** | `useImportWizard.ts` 的 `typeColorMap`(8 项) 与 `fundTypeColorMap` 的货币型 / QDII / FOF 由 `--palette-*` **装饰色**归位 `--asset-cat-*`。缺陷表现：「同一个股票」在导入向导是蓝灰、在自选 / 买卖表单是紫。依据：colors.css 中 `--asset-cat-*` 的注释**早已写明**「业务代码禁止再借用装饰色表达品种」→ 属**违反既有规则的漏改**，不需要新拍板 |

**判定映射（cash / static 在 12 槽位里无同名槽位）**：cash → `--asset-cat-money-fund`（同属现金管理工具）；
static → `--color-neutral`（回退中性）；QDII → `--asset-cat-fund`；FOF → `--asset-cat-portfolio`（语义最近的「组合」槽位）。
映射集中在 `useImportWizard.ts` 一个函数内，若设计上要给 cash / static 独立槽位，改这一处即可。

### 未做（本卡登记，需先定名且含可见颜色取舍）

| # | 事项 | 为什么不在本卡做 |
|---|---|---|
| 1 | **桑基图「仓位分类」仍直接引用 primitive 层**：流动资金 → `palette-mint-green`、投资理财 → `palette-periwinkle`、固定资产 → `palette-warm-taupe`、应收款 → `palette-stone-gray`、活钱 → `palette-muted-blue`、稳健底仓 → `palette-thistle`（`SankeyChart.vue` / `CategoryBalanceTable.vue`） | 这是**另一条分类轴**（仓位分类，不是品种），12 个 `--asset-cat-*` 槽位中无对应物；应新增 domain 层令牌（如 `--inventory-cat-*`）并先定名 |
| 2 | **对账工作台状态色**：`palette-sage-green`（差异正 / 已清 / 就绪）、`palette-caramel`（待处理） | 同属 domain 层缺失（宜命名为 `--status-*`）；且 `palette-sage-green` 当 `color:` 用对白底仅 **2.32:1**，与 #1599 文字色线交叉，处置须一并定 |
| 3 | `docs/spec/temperature-architecture-plan.md` 里两处 `--tag-*` 提及 | **刻意保留**：该文件是 2026-08 的历史验收记录（原文含「颜色✅今日已修」），改它等于篡改历史结论 |

复跑：`grep -rn -- '--tag-' frontend/src` 应为 0 命中（`docs/` 仅剩上表第 3 项那 2 处历史记录）。
## 2026-09-19 文字色收敛（二）批次 2：模板内联 170 处 + 审计器再补 3 族静默盲区（#1599）

承接 #1601（批次 1）。本批次先补**审计器的覆盖盲区**（否则「改完是否清零」不可复算），再修由此暴露的债务。

### 已修（170 处，全部是「静态器此前读不到」的模板内联样式）

| 类别 | 处数 | 处置 |
|---|---|---|
| `--text-tertiary` 作文字（`:style="{ color: 'var(--text-tertiary)' }"` / `style="color: …"`） | 166 | → `--text-tertiary-ink` |
| `--text-disabled` 作「未上线功能」说明文字（`Watchlist/SettingsDrawer` 排序设置卡） | 3 | → `--text-tertiary-ink`。**不是 disabled 控件**（无 `disabled` 属性、文案是用户可读的信息）→ 按 #1597 口径**不适用** WCAG 1.4.3 豁免 |
| `--color-rise` 作文字（`welcome` 页内联涨色） | 1 | → `--color-rise-ink`（页底 3.73 → 5.41:1） |
| `--el-color-danger` 作文字（`LedgerCard` 删除操作 hover、`TransactionEditDialog` 表单校验错误） | 2 | → `--color-danger`：Element Plus 默认 `#f56c6c` 对白底 **2.90:1** → 本项目语义危险色 **4.74:1**，且语义与 #1602 定的「danger 只用于删除/错误/破坏性操作」一致 |

替换范围由**两个独立实现交叉对账**（审计器解析 vs 替换脚本）：166 + 3 + 1 = 170，两处结果完全一致。

### 审计器再补 3 族静默盲区（工具缺陷累计 8 个）

1. **模板内联样式**（原「已知局限③」，实测内联命中 **284 处**）：`style="color: var(--x)"` 与
   `:style="{ color: 'var(--x)' }"`（含跨行对象、数组写法）现已纳入。三处口径与样式块**刻意不同**并逐条标注：
   字号只取「同一 style 属性内」的声明（取不到标 `字号?`，不猜 class 字号）、基准底**一律取亮色**（亮底对比度更低＝更严；暗色端交真机，混算会给错数字）、选择器回退为「标签名 + class」。
   同时与样式块口径**去重**：多行 `style="` 里落在行首的 `color:` 归内联，不被两处各报一次。
2. **Element Plus 主题映射族**（`--el-color-*`，实测 **81 处**）：`style/theme.scss` 把 `--el-color-primary`
   写成 `var(--brand-700)`，而原实现只认字面量 → **该族根本不在令牌表里**，用它们当文字色的地方**全站漏扫**
   （issue 里只登记了 1 处 axe 命中）。已加 `var()` 别名解引用。
3. **「底色级当文字色且无同名 `-ink`」族**（实测 **65 处**）：前两个分类桶都不收（既非「有 `-ink` 的底色级」，
   也非 `--text-*`）→ 被**静默丢弃**。现单列分段（`--all` 可见），并在汇总行给出总数。

回归用例 21 → **30**（新增 8 条内联用例：静态属性 / 绑定对象 / 跨行属性 / 属性内字号 / `background-color` 防过度扫描 / 不可解析绑定必须登记 / 去重 / HTML 注释豁免）。
**双向反向验证**：① 禁用内联扫描 → 7 条内联用例转红；② 去掉前缀 lookbehind（模拟过度扫描）→ 防过度扫描用例转红。恢复后 md5 一致、全绿。

### 新暴露但**未修**的债务（已可见，不再静默）

| # | 事项 | 规模 | 不在本批修的理由 |
|---|---|---|---|
| 1 | `--color-success`(2.32:1) / `--color-info`(2.90:1) / `--color-primary`(3.73:1) / `--palette-sage-green` / `--palette-caramel` 作**文字或图标** | 65 处 | 其中约 9 处是**实底上的反色字**（`--bg-card` 当文字色，静态按白底算必然误报）；真债务部分需逐个确认替换目标（`--color-success` / `--color-info` 都**没有** `-ink` 变体；图标虽只受 1.4.11 约束（3:1），但 2.32 同样不达标）。属「需补 `-ink` 变体或改值」的设计决策 |
| 2 | 模板内联 `:style` 绑定的**运行时颜色**（涨跌色、类别色） | 15 处 | 不是令牌用法而是运行时代码，静态不可判定 → 交真机 axe |
| 3 | Element Plus 组件**内部**用主色作文字（`el-tag--danger`、`el-alert` 等） | 待真机量化 | 静态看不到组件内部样式；修法是整体覆盖 `--el-color-danger` / `-error`（会连带改实底按钮底色＝观感变更）→ 与 #1600 同类，需拍板 |
| 4 | `--brand-*` 当文字色（品牌实底上的浅色调可能是刻意的） | 102 处（真机残留 13） | 判定依赖**有效背景**，须逐处真机判定；其中侧边栏 logo 属**品牌标识**，改色是设计取舍 |

### 静态器口径（重申，本文件即生效）

**静态器只做「施工清单」，验收一律以真机 axe 为准**（采纳 #1599 验收标准第 4 项的低成本方案）。
两类**已知不可静态判定**的场景须在引用任何「清零」结论时一并说明：
① **继承来的颜色** —— 静态器按 `color:` **声明**归属，祖先设色、后代继承时量不到；
② **有效背景非中性基准底** —— 实底反色、带色底、渐变均无法模拟。

复跑：`node scripts/audit_text_contrast.mjs --all`（静态，含内联 / `--el-color-*` 族 / 无 `-ink` 族）；
`node --test "scripts/tests/audit_text_contrast.test.js"`（回归 30 例）；
`node scripts/axe_contrast_audit.mjs --base-url <url> --routes /profile,/explore,/asset/ledgers`（真机）。

### 本批**未附**真机 axe 数字（环境受限，如实记录）

`axe_contrast_audit.mjs` 在本次的执行环境（独立 worktree + 软链 `node_modules` + 本机 DevSidecar 代理）**跑不通**，
现象与已排除项如下，避免下次重复踩：

- 现象：**长时间零输出**（3 路由 × 2 主题跑 11 分钟、单路由跑 25 分钟，输出文件恒为 0 字节），无报错、不退出。
- 已排除：dev server 正常（`curl --noproxy` 得 200，Vite ready 13.5s）、后端在跑（`:8000` LISTENING）、
  axe-core 已缓存（`%TEMP%/axe-core-4.10.2.min.js` 存在，非网络问题）。
- 已修一处**真缺陷**：脚本启动 Edge 时未加 `--no-proxy-server`，而本机 DevSidecar 会把 `127.0.0.1` 的请求
  也代理掉（实测 `curl` 直连得 502、加 `--noproxy` 才 200）→ 已补该参数（`scripts/axe_contrast_audit.mjs`）。
  **补后仍复现**，故挂起点在别处（疑在 CDP 就绪后的 `WebSocket` 等待段，脚本该段无超时）。
- 结论：本批改动的证据链为**静态口径 + 30 条回归用例 + 双向反向验证 + 双实现对账**；
  **真机 axe 复跑仍待做**（脚本挂起需单独排查，不属本批改动范围，已在此登记）。

## 2026-09-21 文字色收敛（二）批次 3：跨页面残留 61 处清零（新增 4 支 `-ink` 令牌）（#1599）

批次 2 之后「跨页面残留」桶仍剩 **61 处**（主源是 `--el-color-*` 主题映射族与无 `-ink` 变体的语义色），本批清零。

### 处置（61 处 → 0）

| 处置 | 处数 | 说明 |
|---|---|---|
| **新增 4 支文字级 `-ink` 令牌** | 4 支 | `--brand-ink` / `--color-primary-ink` / `--color-success-ink` / `--color-info-ink`（亮 + 暗各一值）。值经 WCAG 公式实测（亮色端在 白 / 页 / hover / 柔 四档**全 ≥4.5**；暗色端 6.55~9.04:1），实测值写在定义处注释里 |
| 主题映射改指 | **14** | `--pure-theme-sub-menu-active-text` 由 `var(--brand-700)` → `var(--brand-ink)`（`theme.scss` + `dark.scss`），一次消掉侧边栏激活文字 |
| `color:` 声明按令牌迁移 | **41** | `--color-primary`(11) / `--color-success`(8) / `--color-info`(2) / `--palette-sage-green`(3) / `--palette-caramel`(1) / `--bg-card`(5) / `--el-color-primary`(13) / `--el-color-primary-light-9`(1)。由一次性迁移脚本执行（只匹配 `color:`，负向 lookbehind 排除 `background-color` / `border-color`），结果与审计器**交叉对账** |
| 「底色 / 边框当文字色」按现场归位 | **5** | 4 处实底反色 → `--text-inverse`（含 `lay-tag` 的 `.tag-title` 在品牌实底上用品牌色 → 原文案**几乎不可见**，属真缺陷）；`TableControls` 计数徽标（`--color-warning` 实底）→ `--text-primary` |
| 装饰性分隔符登记豁免 | **3** | `.page-footer__source-sep` / `.summary-divider` / `.privacy-separator`（「·」「/」），属 WCAG 1.4.3 的 incidental；代码内有 `audit-text-contrast: exempt` 指令 + 理由。**豁免总数 10 → 13** |
| 顺带修 primitive 背景 | 3 | `reconcile-workbench` 的 `background: color-mix(... var(--palette-*))` → 语义令牌（§3.11 禁止业务层用 `--palette-*`） |

### 验证（双口径交叉）
- `node scripts/audit_text_contrast.mjs --all`：「底色级令牌当文字色」**0 处**、「无同名 `-ink`」**0 处**（原合计 61）
- `node scripts/check_css_vars.mjs`：通过（364 定义 / 278 引用，无幽灵令牌）
- 前端：`pnpm lint`（eslint + prettier + stylelint）/ `pnpm typecheck` / `pnpm build` **全绿**

## 2026-10-27 PG 约束 / 重建类迁移（承接 #2534 · 跟踪 #2689 · 4 项已全部清零 2026-10-28）

#2534 把「加列迁移写成『非 SQLite 就跳过』」这条系统性风险收口：22 处 → 4 处，并落地守卫
`scripts/guard_migrations_pg_aware.py`（指纹基线 + `--self-test` 变异探针 + 接入 `ci.yml` 的
`scripts_test`），登记在 `guard_rule_registry.py` 的 `RULE_REGISTRY`。

**剩下的 4 项不是加列迁移**（AST 实测：函数体均不含 `add_column`，只做整表重建或改约束），
没有随 #2534 一起做，单独跟踪在 **#2689**；2026-10-28 全部补上 PG 分支，基线清零：

| 函数 | 类型 | 跳过 PG 的后果 | 状态 |
|---|---|---|---|
| `migrate_watchlist_unique_key` | 整表重建（唯一键） | PG 无唯一键 ⇒ 重复自选进得来（#2469 同族） | **已收敛**（PG 侧跳过中间形态，#2699） |
| `migrate_watchlist_family_scoped_unique_key` | 整表重建（家庭维度唯一键） | 同上 | **已收敛**（建同名唯一索引 + 重复行报错，#2699） |
| `migrate_fund_managers_split_tenures` | SQLite 专属 SQL（任期拆分） | PG 任期模型与 SQLite 不同源 | **已收敛**（原地搬任期/去重/删列，#2698） |
| `migrate_positions_symbol_norm` | SQLite 专属 SQL（symbol 归一） | `600000` 与 `600000.SH` 在 PG 共存，口径分裂 | **已收敛**（commit `301916487`，#2695） |

收敛口径各有分工，共同点是**不复刻 SQLite 的整表重建**：

- `positions_symbol_norm`：门禁从「按方言早退」改成「表是否存在」，PG 侧只差三处方言——
  加列走 `_add_column_sql`（`ADD COLUMN IF NOT EXISTS`）、聚合 `STRING_AGG`、
  `HAVING` 只写聚合表达式；
- `watchlist` 两条：中间形态 `(symbol, market, venue)` 在 PG 上直接跳过（终态是
  `(family_id, symbol, market, venue)`），终态由 `_ensure_watchlist_family_unique_key_pg`
  建**与模型同名**的唯一索引（`CREATE UNIQUE INDEX IF NOT EXISTS`，建前先查重复组并给修复口径）；
- `fund_managers`：PG 原地改造——`ON CONFLICT DO NOTHING` 搬任期 → 一条 `DELETE ... USING`
  物理去重 → `DROP COLUMN IF EXISTS` 删任期列 → 建同名唯一索引；去重/任期口径与 SQLite
  共用 `_plan_manager_tenure_split`。

每个函数都有 `PgFake` 用例钉住「不早退 + PG 形态 SQL + 幂等」
（`backend/tests/core/test_migrations_pg_aware.py`），SQLite 侧行为零变化。

**清零后的判据**：`python scripts/guard_migrations_pg_aware.py` 输出「基线 0 个函数」——
此后任何新写的「非 SQLite 就跳过」早退直接红，不再有存量兜底；「代码已收敛、条目还挂着」
那条反向判据仍保留（`_probe_baseline_drift`），防止把清零做成关掉判据。

### 遗留（登记，交真机 axe）
- 「静态不可判定（品牌 / 彩色实底）」桶 **27 → 34 处** —— 正是本批改为 `--text-inverse` 的那些实底位置，**只能真机判定**
- 「内联样式不可静态解析」**15 处**（`:style` 绑运行时颜色）
- `--brand-*` 当文字色 **112 处**（基准底口径下 95 处「不达标」）—— 属口径分歧（品牌实底上的浅色调可能是刻意的），须逐处真机判定
- 真机 axe 工具**挂起**问题仍待排查（见上文本批次 2 的登记）

## 2026-09-19 品牌实底按钮白字达 AA：新增 --brand-solid 三态令牌（#1600）

issue #1600 的现象是 `.el-button--primary > span` 白字 3.85:1（亮）/ 3.92:1（暗）。本卡按**方案 A** 处置，
但落地形态是**语义令牌**而非全站替换 hex —— 因为「实底底色」在亮 / 暗两套主题下**不是同一映射**（见下）。

### 决定：新增三态语义令牌，全站 11 处收敛

| 令牌 | 亮色（`colors.css`） | 白字 | 暗色（`dark.scss`） | 白字 |
|---|---|---|---|---|
| `--brand-solid` | `var(--brand-800)` `#CC3D27` | 4.92:1 | `#c94a33` | 4.66:1 |
| `--brand-solid-hover` | `var(--brand-900)` `#A52E1C` | 6.98:1 | `var(--brand-800)` `#BF4F3B` | 4.78:1 |
| `--brand-solid-active` | `var(--brand-1000)` `#7A2010` | 10.29:1 | `var(--brand-500)` `#994438` | 6.48:1 |

**为什么暗色不能复用亮色的「下移一档」**：暗色 brand 阶在 800 之后**反转** —— 900 `#E87A66` / 1000 `#FAD9D0`
比 800 `#BF4F3B` **更浅**，白字仅 2.84 / 1.32:1。故 `dark.scss` 必须用 `:root.dark` 同名覆盖（#1557）。
这正是「必须落成语义令牌」而非「全站把 700 换成 800」的原因：**换值解决不了暗色端**。

收敛点（11 处）：`theme.scss` 的 `.el-button--primary`；`AssetManagement.vue` 的 `.action-button` / `.btn-primary`；
`welcome/index.vue` 的 `.hover-card-btn:hover` / `.btn-welcome-cta`；`watchlist/index.vue` 的 `.icon-tool-btn.is-active`；
`WatchlistFilterBar.vue` 两处计数徽标；`RoadCard.vue` 的 `.road-check.is-on`；
`OcrImportModal.vue` 的 `.ocr-primary-btn`（原并列的 `RecognizerImportModal.vue` 已于 2026-12-08 退役，其同名收敛点随之消失）。
配套文字统一 `--text-inverse`（`colors.css` 定义、暗色**未覆盖** → 两套主题恒为 `#fff`）。

### 顺带查实并修掉的 3 个连带缺陷

| # | 缺陷 | 证据 | 处置 |
|---|---|---|---|
| 1 | `background-color: var(--el-color-primary-light-1)`（`AssetManagement` 两个主按钮的 hover）→ **hover 时按钮底色消失** | 该令牌在 EP `theme-chalk` 与本仓 `theme.scss` 映射里**都未定义**、且无 fallback → 自定义属性无效引用在**计算期**失效 → `background-color` 取 initial(`transparent`)。构建产物中 `--el-color-primary-light-1:` 定义数 **0**，而同族 `--el-color-primary-light-3:` 为 **5**（证明检索方法有效，非假阴性） | 改 `--brand-solid-hover` |
| 2 | 4 处用 `--bg-card` 当实底按钮文字 | `design.dark.md` 明文禁止（「文字不引用背景色」红线）；暗色 `--bg-card` `#242120` 落在实底上仅 **3.43:1** | 改 `--text-inverse` |
| 3 | `watchlist` 的 `.icon-tool-btn.is-active` 文字用 `--brand-100` | 该令牌暗色下翻成 `#2D1612`，落在实底上仅 **3.65:1**（亮色 4.60:1 尚可 → 典型的「亮色对、暗色错」） | 改 `--text-inverse` |

### 禁用态（刻意不修，有据）

EP 主按钮禁用态走 `--el-button-disabled-bg-color: var(--el-color-primary-light-5)`（= `--brand-400` `#FABDB0`）
+ `--el-button-disabled-text-color: var(--el-color-white)`，白字 **1.62:1**。
按 **WCAG 1.4.3 对 inactive component 的豁免**（真禁用控件、有 `disabled` 属性）**不算缺陷**，
口径与 #1599 一致（「无数据占位符」不适用本豁免，这里是真禁用 → 适用），故**不参与实底阶梯**。

### 未做 / 残留

| # | 事项 | 说明 |
|---|---|---|
| 1 | **真机 axe 复跑**（issue 验收第 1 项） | 本环境跑不通（见本文件 #1599 一节的登记：长时间零输出）。本卡证据链 = 令牌对比度**自算**（11 个值全部复核吻合）+ `check_css_vars` 令牌守卫 + `audit_text_contrast` 静态 |
| 2 | `AssetManagement.vue` 的 `.action-link { color: var(--el-color-primary) }`（= `--brand-700` 作链接文字，白底 **3.86:1**） | 属 **#1599 文字色线**（`--brand-*` 作文字），非本卡「实底底色」范围；且 `design.md` 明确把 `--brand-700` 用于「链接 / 描边 / 文字高亮」→ 要改须先定「链接文字是否另立 `-ink`」，是设计取舍 |
| 3 | 2 处 `--brand-700` 作**非文字**背景：`reset-password.vue` 的 `.login-bubble`（8px 气泡，`opacity .15`）、`CategoryBalanceTable.vue` 的 `::after` 2px 下划线 | **装饰性**，不承载信息 → WCAG 1.4.11 不适用，刻意保留 |

复跑：
`node scripts/check_css_vars.mjs`（令牌定义 / 引用一致）；
`node scripts/audit_text_contrast.mjs --all`（文字色，非本卡主口径）；
真机：`node scripts/axe_contrast_audit.mjs --routes /profile,/asset/ledgers`（亮）+ `--theme dark`（暗）——**当前环境受阻**。

## 2026-09-19 后端依赖方向：core 切断 + 跨域 views 归零 + 共享件上提（#1607 批次 1/2/3）

issue #1607 的处置策略是「先出决策 + 分批收敛」。**批次 1** = 决策 + core 反向依赖切断；
**批次 2** = 跨域 views 互引归零 + 守卫泛化 + services 内部方向定调；
**批次 3** = 跨家族共享件上提到 `services/` 顶层 + 守卫 R5 + 跨域模型引用逐对评估。

### 批次 1 已完成（PR 见 #1607 评论）

| 项 | 内容 | 证据 |
|---|---|---|
| 分层决策 | `core ← domains.{models,schemas} ← services ← domains.{views}`；**判据用「边方向」而非包级双向对数量**（包级双向对多由 `views→services` + `services→models` 两条合法边叠加而成） | `decisions.md` 2026-09-19 行（D24）、`architecture.md` §6 |
| core 反向依赖切断 | `core/auth.py` 的 User 读写下沉为 `domains/users/identity.py::UserIdentity` 并注入（未注入显式报错）；默认家庭/用户种子移入 `domains/users/seed.py`；`init_db()` 不再代为 `import app.models.sync_log` | core→domains 边 **4 → 0** |
| 守卫与回归网 | pre-commit + CI 的 backend job（**不新增 job、不动 `gate.needs`**）+ pytest 同源回归 | 批次 2 起统一到 `scripts/guard_layer_direction.py`（原名 `guard_core_imports.py`）与 `tests/core/test_layer_direction.py`（原 `test_core_layer_boundary.py`）；注入/种子用例拆到 `tests/core/test_identity_wiring.py` |

### 批次 2 已完成

| 项 | 内容 | 证据 |
|---|---|---|
| 跨域 views 互引归零 | `enrich_position_dict` 从 `domains/positions/views.py` 下沉到 `services/position_presenter.py`（该函数本就依赖 `position_valuation` 口径，且被 positions/ledgers 两域共用）；`ledgers/views.py` 改 import services，`positions/views.py` 从 services 取用并清掉随之无用的 import | 违规边 **1 → 0**；`guards` R4 覆盖 |
| 守卫泛化为四类非法边 | `scripts/guard_layer_direction.py`：R1 core→domains/models、R2 services→`domains.*.views`、R3 `domains.*.{models,schemas}`→services、R4 跨域 views 互引；同时支持动态 import 字面量；**不判合法边与包级双向对** | `tests/core/test_layer_direction.py`：真实 app 全绿 + 15 条参数化（每规则灵敏度 + 合法边反向保护） |
| services 内部方向定调 | **编排/注册类**（`sync/orchestrator`、`thermometer/jobs`、`importer/orchestrator*`）可依赖其它领域服务；**领域服务**（`fund_service`/`position_service` 等）不得反向依赖编排层；跨家族**共享件**（`SyncJob` 基类、数据源适配器、`importer.records`）不得被当作"某家族的服务"引用 | `architecture.md` §6、`decisions.md` D25；物理上提登记为批次 3 |
| 模型位置条款（原「双轨」） | 业务模型 `domains/*/models.py`；**跨域 / 系统级模型**（现仅 `app/models/sync_log.py`）放 `app/models/`，属**被承认的第二类**而非"无规则的例外"；`db_factory` 注释同步 | `architecture.md` §6、`db_factory.py` 注释 |

### 批次 3 已完成

| 项 | 内容 | 证据 |
|---|---|---|
| 共享件上提（三次，纯机械搬家） | ① `services/sync/jobs/base.py` → `services/job_base.py`（`SyncJob`/`JobStatus`，24 处 import + 1 处变体写法）；② `services/importer/records.py` → `services/import_records.py`（16 处）；③ `services/sync/adapters/`（10 模块整包）→ `services/adapters/`（25 文件 51 处） | 全量 `pytest -p no:xdist -m "not slow"` 通过；导入冒烟；`ruff` 全绿 |
| 修掉「方向反了」的真实缺陷（R5 上线即抓出） | `adapters/eastmoney_adapter.fetch_fund_company()` 原只转调 `sync/company_resolver.fetch_fund_company_list()`，而后者裸 `requests.get` 东财（违反 `architecture.md` §2）。现取数下沉进适配器，`company_resolver` 改为 import 复用并保持同名 re-export；测试 seam 由 `company_resolver.requests` 改为 patch 共享 `requests.get` | `tests/test_eastmoney_adapter.py` / `tests/test_company_resolver.py` / `tests/services/sync/test_fund_company_backfill_job.py` 全绿 |
| 守卫 R5 | `services/{adapters,job_base,import_records}` → `services.{sync,importer,thermometer,bias,ai_recognizer}` 红灯；**0 条冻结基线**（#1607 批次 4 已消除唯一一条，见 D31） | `tests/core/test_layer_direction.py` 参数化 21 条（原「冻结基线放行」探针已改为**应报 R5**） |
| services 内部 4 对双向 | 四对**全部消解或判定为合法边**：`sync↔thermometer`（只剩 `sync.orchestrator → thermometer.jobs` 注册）、`sync↔fund_service`（fund_service→sync 随③消失）、`importer↔position_service`（随②消失）、`bias↔thermometer`（注册 + job→领域服务，均合法；~~延迟导入已注明是 `thermometer/__init__` eager re-export 造成的导入期环，不是掩盖依赖~~ → **该说法经批次 5 复核失实**：`thermometer/__init__.py` 根本不存在，延迟导入已转常规导入，见下方开口项 2） | `decisions.md` D26、`architecture.md` §6 |
| 跨域模型引用评估 | 四条对（`assets↔ledgers` / `positions↔transactions` / `portfolios↔positions` / `users↔families`）实际边**全是 `domains.*.views → 对方 models`**（`users↔families` 另有种子/查询侧 models 引用），属允许的跨域引用且同在 user 数据域 → **判定合法、保留** | `decisions.md` D26 |
| 包级双向对（观测值） | **20 → 17**（①消 `sync↔thermometer`、②消 `importer↔position_service`、③消 `sync↔fund_service`） | 主指标仍是「违规边 / 冻结基线之外 0」 |

### 批次 5 已完成（2026-09-21，#1607 收尾批，D32）

| 项 | 内容 | 证据 |
|---|---|---|
| `bias/job` 延迟导入转常规导入 | 复核发现开口项 2 的**前提失实**（`thermometer/__init__.py` 不存在）→ 把 `from app.services.thermometer.service import TemperatureService` 提到模块级，删掉函数内延迟导入与失实注释（依赖方向合法：job → 领域服务，D25） | 两种导入顺序 + `import app.main` 冒烟通过；`tests/services/{bias,thermometer,sync}` **331 passed** |
| 守卫新增 R6 | 「**领域服务不得反向依赖编排 / 注册层**」机器化：领域服务按命名约定识别（模块名末段 `*_service` / `service`），编排层 = `sync.orchestrator` / `thermometer.jobs` / `importer.orchestrator*` / `daily_scheduler` | `python scripts/guard_layer_direction.py` → **R1~R6 全绿（236 文件）**；`tests/core/test_layer_direction.py` 参数化新增 3 条 R6 灵敏度 + 5 条 R6 合法边保护 |
| 文档同步 | `architecture.md` §6 services 内部方向段落写入 R6；`decisions.md` 新增 D32，并对 D29 / D31 中的失实表述加修订标注 | — |

**对外零变更**：仅 1 处导入位置调整 + 守卫与文档，无行为变化。

### 开口项（#1607 剩余）—— **已全部完成**（批次 5，2026-09-21，D32）

| # | 事项 | 当前事实 | 处置方向 |
|---|---|---|---|
| 1 | ~~且慢 MCP 取数寄生在 thermometer 家族（R5 唯一冻结基线）~~ | ✅ **已完成**（#1607 批次 4，D31）：`QiemanFetcher` + 3 助手 + 基类 `BaseFetcher/SingleValueFetcher` + `QIEMAN_*` 常量已上提到 `services/adapters/qieman_fetcher.py` / `fetcher_base.py`；`_to_float` 上提到 `core/utils.py::to_float`；`thermometer/fetchers.py` 917 → 524 行；R5 冻结基线清空 | 无（已完成） |
| 2 | ~~`thermometer/__init__.py` eager re-export~~ | ✅ **已完成 / 前提失实**（#1607 批次 5，D32）：**该文件根本不存在**——`backend/app/services/thermometer/` 下无 `__init__.py`（`git log --diff-filter=D` 为空 = 从无历史），全仓亦 **0 处**包级 `from app.services.thermometer import ...`；故原描述「`__init__` re-export `.jobs` 形成导入期环」**不成立**。实证：`thermometer.jobs` 先 / `bias.job` 先两种导入顺序 + `import app.main` 均可加载，`bias`+`thermometer`+`sync` 331 用例全绿 → 把 `bias/job._save_data` 的延迟导入**转为模块级常规导入** | 无（已完成） |
| 3 | ~~R5 之外的服务内方向~~ | ✅ **已完成**（#1607 批次 5，D32）：`scripts/guard_layer_direction.py` 新增 **R6**——**领域服务**（命名约定：模块名末段 `*_service` 或恰为 `service`，即 D25 列举的 `fund_service` / `position_service` 类）→ `sync.orchestrator` / `thermometer.jobs` / `importer.orchestrator*` / `daily_scheduler` 红灯；**job / scheduler 属编排侧**（由 orchestrator 注册与调用）不受限。真实代码扫描 236 文件 **0 违规**——首次以「非编排即领域服务」口径试跑时唯一命中 `sync/jobs/dividend_split_job.py:24 → importer.orchestrator`，经判定属**编排侧内部依赖**（job 由编排器调用，D25 已把 `thermometer/jobs` 列入编排/注册类），故按 D25 原文改用命名约定界定「领域服务」 | 无（已完成） |

### 范围外发现项（本次全量回归暴露，非本批改动引入）

`tests/test_v8_guard.py::test_unguarded_concurrent_construct_repro_aborts` **偶发失败**：它是 #1566/#1574
V8 守卫的**反向对照**——故意设 `V8_GUARD_ENABLED=0` 并**断言并发构造必须崩**（`'NO_CRASH' not in stdout`），
本轮 19 分钟满载全量跑时 5 轮全部存活、断言失败。已做的事实核对：

- 批次 3 树（本批改动）**单独连跑 3 轮** → 每轮 `8 passed`；
- 批次 2 树（不含本批任何改动）单独跑 → `8 passed`；
- 本批改动不涉及 `v8_guard` / `app/__init__` / 任何并发或 mini-racer 相关代码（三次上提为纯模块位置变更）。

判断：**竞态型对照用例在系统高负载下窗口收窄**导致的 flaky，与依赖版本/机器负载相关，非本批回归。
**待办**：由 `#1566`/`#1574`（V8 守卫）的归属方评估——可选处置：把「必须崩」的断言改成「多轮内至少一轮崩」
或加重试/提高轮次，并在用例注释写明其概率性（避免下次被误判为本 PR 引入）。**本次不修**（属 V8 守卫线，
与本批无关，且单独跑稳定通过）。

> **✅ 待办已落地（#1931，2026-10-07）**：取「重试法」——对照用例改为最多 **5 次独立子进程**、
> **任一次崩即通过**，5 次全部跑完仍不崩才红。假红率由 (1-p) 压到 (1-p)^5；**原始意图不变**
> （真·长期不崩 → 红 → 提醒可撤销 `core/v8_guard.py`），失败信息里逐次保留 returncode/stdout 证据。
> 红灯语义与取舍见 `backend/tests/test_v8_guard.py` 的 `_UNGUARDED_REPRO_ATTEMPTS` 注释。
> 注：重试压不掉「机器长时间停在不复现窗口」（#1931 实测同代码 30 轮 0 崩），那种情况仍会红且
> 与真红无法区分——只能靠证据人工判断，这是本用例设计上无法消除的自反点。

### 行为变化（对外 API 零变更，仅 CLI 侧）


- **CLI 入口不再播种默认家庭/用户**：`sync_cli` / `scheduler` / `scheduler_daemon` / `sync_metadata`
  只建表，不再写入 family 1 / user 1（这些入口本就不需要身份行）。需要时调用
  `app.domains.users.seed.seed_default_identity()`；`scripts/migrate_family_id.py` 已显式调用，行为与改前一致。
- `init_db()` 只建「**调用方已 import 的模型**」的表：新增域模型后，绕过应用工厂的 CLI 入口须自行导入该模型
  （此前 `init_db` 只代为导入过 `app.models.sync_log` 一个，`sync_cli` 已按其补上）。
- 批次 2 的 `enrich_position_dict` 搬迁是**纯位置变更**：函数体逐字未改，HTTP 响应字段与数值口径不变。
- 批次 3 的三次上提同为**纯位置变更**（模块内容随 import 路径同步更新）；唯一逻辑变更在
  `adapters/eastmoney_adapter.py` ↔ `sync/company_resolver.py` 之间：**取数从 resolver 下沉到适配器**
  （函数体逐字搬运），resolver 通过同名 re-export 保持既有调用点与 monkeypatch seam 有效；
  测试侧 seam 由 `company_resolver.requests` 改为 patch 共享的 `requests.get`。

### 复跑

```bash
python scripts/guard_layer_direction.py        # R1~R5（含 1 条冻结基线）
cd backend && pdm run pytest tests/core/test_layer_direction.py \
  tests/core/test_identity_wiring.py -p no:xdist -q
cd backend && pdm run pytest tests/test_company_resolver.py \
  tests/test_eastmoney_adapter.py -p no:xdist -q
```

### 2026-11-05 持久化无 Alembic（#2874，需决策）

现状：仓库采用 `create_all` + `backend/app/core/migrations.py`（2663 行、34 个 `migrate_*(engine)` 幂等函数，SQLite 走整表重建、PG 走 ALTER 分支）+ `database.py::_validate_schema` 拒绝带病启动，无 Alembic（依赖/配置/代码全 0 命中）。`backend/scripts/` 下 42 个 `migrate_*` + 19 个 `fix_/clean_/dedupe_/purge_/backfill_/repair_*` 共 61 个一次性脚本（该目录 `.py` 合计 81 个）。

计数口径（可复算）：`cd backend/scripts && ls | grep -Ec '^(migrate_|fix_|clean_|dedupe_|purge_|backfill_|repair_)'` = 61。

> **2026-11-05 复核订正**：本条目初版写的「79 个（42 + 37）」与同段「66 个（42 + 24）」都不可复现——37 / 24 在任何前缀口径下都对不上（`fix_/clean_/dedupe_/purge_/backfill_` 实测 15，加 `repair_` 19，再加 `merge_` 20，最宽口径把 `cleanup_` 算进去也只有 63）。且 2026-10-25 以来 `backend/scripts/` 无任何文件删除（`git log --diff-filter=D` 为空），排除「审计后被归档」的可能。故统一订正为 61，`decisions.md` D81 同步。

评估（#2874 架构体检提议引入 Alembic）：技术可行但属架构改造，须先解决双引擎方言（生产 market=Turso/libSQL、user=Supabase PG、本地 SQLite）、CI 无真 PG 验证、启动期 `init_db` 语义重定、本地库无 `alembic_version` 基线、Supabase 用户域 DDL 归属口径矛盾。脚本构成上，DDL 占多数：42 个 `migrate_*` 里 38 个涉及建表 / 加列 / 建索引（其中 6 个走 `Base.metadata.create_all` 补表、1 个委托 `migrations.py`），只有 4 个是纯数据回填。这批 DDL 脚本恰是 Alembic 本可接管的；`fix_*` 族那 19 个才是 Alembic 管不了的（口径改版后的老数据收编）。但「本可接管」不等于「现在就该换」——真正根因在 #2875（库级约束/写路径不变量）。项目单实例、无 downgrade/多部署/多人并行改 schema 需求，数据安全已被幂等 + 拒绝启动 + 漂移校验 + `guard_migrations_pg_aware.py` 守卫 + 17 个迁移测试覆盖。2026-08-01 代码审计曾建议 Phase 4 建 Alembic 但未落地，仓库后续明确选自建迁移并持续投入。

裁决：**暂不引入 Alembic**（对应 `decisions.md` D81）。低风险改进（不换框架）：① `migrations.py` 按域拆模块 + 显式有序注册表，消除 `init_db`/`init_db_split` 两串硬编码重复；② CI 加真 Postgres service，守卫扩为「新迁移必须带双引擎测试」；③ 一次性脚本归档分类，能追因的并入 #2875。

触发重评条件：多实例/多部署各自升级、需要 downgrade、对外分发带版本快照、CI 具备真 PG、多人并行改 schema。

## 2026-09-19 错误响应统一信封（#1610，D27）：63 处已补齐 + 守卫上线

### 已完成

| 项 | 内容 | 证据 |
|---|---|---|
| 63 处补齐 `error_code` | AST 口径（`return jsonify({...}), status>=400` 的 dict 字面量）实测 63 处，按 HTTP 状态映射 `ErrorCode.code` 补齐；缺 `data` 的一并补 `None` | `python scripts/guard_error_envelope.py` → `OK`（扫描 229 文件）；diff 为 **63 行改动**、零附带损伤 |
| 5 处 string 码归位 int | `ADVISOR_NOT_FOUND`→1002、`INVALID_PARAMS`→1001、`GHOST_DUPLICATES_SCAN_FAILED`→5004 | 统一后全仓 `error_code` 仅 int（复扫 0 处 string） |
| 静态守卫 | 新增 `scripts/guard_error_envelope.py`（只读扫描 + `--fix` 幂等修复），接入 pre-commit 与 CI 的 backend job（**不新增 job、不动 `gate.needs`**） | `.pre-commit-config.yaml`、`.github/workflows/ci.yml` |
| 规范与决策 | 条款写入冻结区 `conventions.md` §2.4；决策 + **事故记录**入 `decisions.md`（D27） | — |
| 验证 | `tests/test_error_envelope.py` + `tests/test_auth.py` + `tests/domains` → **683 passed**；`ruff check/format` 全绿 | — |

### 事故记录（防重蹈）

首个未入库实现 `scripts/audit_error_envelope.py` 用 `ast.unparse` 重写 dict 文本，
且按**字符偏移**拼接（`ast` 的 `col_offset` 实为 **UTF-8 字节偏移**）→ **8 个 views.py 被写坏**
（dict 之后的源码被整段吃掉），而它把解析失败的**静默 `[SKIP]`**，于是自扫报 `OK`（**假绿**）。
修正版：字节偏移 + 只插入 + 写盘前自校验 + 解析失败即红灯；旧脚本已删除。
**教训**：任何「改源码」的脚本，落盘前必须**重新解析 + 复扫**，且**不得对解析失败静默跳过**。

### 开口项

| # | 事项 | 说明 |
|---|---|---|
| 1 | ~~`summary/views.py` 6 处逐视图 `try/except Exception → 500` 未收敛~~ **已收敛（2026-10-30，D71）** | 用户已拍板：**保留各视图原有 `data` 形状，只换 `message`**（不采纳「统一改成 `data: None`」——那会把一次脱敏顺带变成前端契约变更）。实测同类分支共 20 处（summary 16 / importers 2 / temperature 2），全部改走 `core/exceptions.py::internal_error_message`（固定文案 + 堆栈留痕）；另加 `scripts/guard_error_envelope.py` 的第二条判据（5xx message 不得拼接异常对象）。详见 `decisions.md` D71 |
| 2 | 前端尚未消费 `error_code` | 契约已可用（三字段 + int），前端 `api/search.ts` 目前仅声明类型未分支处理；接入错误分类时可直接用 |


### 复跑

```bash
python scripts/guard_layer_direction.py
cd backend && pdm run pytest tests/core/test_layer_direction.py \
  tests/core/test_identity_wiring.py -p no:xdist -q
python scripts/guard_error_envelope.py
cd backend && pdm run pytest tests/test_error_envelope.py \
  tests/test_auth.py tests/domains -p no:xdist -q
```

## 2026-09-19 规范一致性批次（#1611，D28）：尾斜杠 / api.md / 日志三项收敛

### 已完成

| 项 | 内容 | 证据 |
|---|---|---|
| A. 尾斜杠 | 5 个端点写入**规范例外**（`/api/health` + 4 个探市接口）；其余 **13 个补齐**（auth×3 / importers×5 / ocr×2 / market / users / usage），前端 23 处调用同步；13 条带 `strict_slashes=False` **迁移期容忍旧的无斜杠写法** | 131 路由中无尾斜杠 **18 → 5**（全为豁免）；`tests/test_api_conventions.py` 钉住「双写法均 200」 |
| B. api.md 滞后 | 保留人工「核心端点（带说明）」表 + 新增**全量端点自动段**（131 条，标记 `AUTO-ENDPOINTS`），由守卫 `--write` 生成，文档与实现逐条一致 | `python scripts/check_api_conventions.py` → `OK`（131 条一致） |
| C. 日志例外 | `services/nav_service.py` 的 `import logging` + `getLogger` 收敛为 loguru（`%s` → `{}`） | 全仓 `import logging` 仅剩 `app/__init__.py`（已声明的合法例外） |
| 守卫 | 新增 `scripts/check_api_conventions.py`（零依赖 AST）：尾斜杠 + 豁免清单 + api.md 自动段一致性；接入 pre-commit 与 CI 的 backend job | `backend/tests/test_api_conventions.py` 5 条（静态↔运行时 `url_map` 交叉校验 131/131 IDENTICAL、豁免无死条目、迁移容忍、文档不漂移） |

### 开口项

| # | 事项 | 说明 |
|---|---|---|
| 1 | `strict_slashes=False` 属迁移期兼容 | 待线上旧 bundle 过期、且确认无外部调用方使用无斜杠写法后移除（移除后无斜杠将 404）。移除前须先跑一遍访问日志或 E2E 确认 |
| 2 | `/api/health` 与 4 个探市接口的无斜杠是**明文例外** | 若要统一，需改运维探活配置与前端调用，属独立决策（当前按 #1611 建议豁免并登记） |
| 3 | api.md 的「核心端点」表仍需人工维护 | 自动段保证**全量一致**；人工表只承担"带功能说明的核心索引"角色，新增核心接口时手动补一行（无守卫，靠评审） |

### 复跑

```bash
python scripts/check_api_conventions.py
python scripts/check_api_conventions.py --write   # 改路由后重建自动段
cd backend && pdm run pytest tests/test_api_conventions.py -p no:xdist -q

```
## 2026-09-20 投顾调仓历史只记真实变化（#1622）

> ⚠️ **2026-11-04 状态更正**：且慢已换用**官方 GraphQL 调仓接口**（D77），
> 本节描述的「推导 + 0.5pp 阈值」现在只对**计划型组合**（`LONG_WIN` / `LONG_WIN_S`，
> 官方返回空）成立；且慢常规组合的官方行不经过该阈值，也不再有「同一次动作被拆多条」的形态
> （官方以 `adjustmentId` 为一次动作）。本节的阈值标定与回归网继续作为**推导路径**的判据保留。

### 已完成

| 项 | 内容 | 证据 |
|---|---|---|
| 判定口径 | `_derive_adjust_from_snapshots` 只记 `|Δratio| > 0.5pp`（≈2×漂移 p99）的基金；不写 `op=5 持平`；过滤后为空不写任何行 | `ADVISOR_ADJUST_MIN_DELTA_PCT` 注释含 4880 个基金级差异的分位数标定 |
| 回归网 | 新增 4 条用例：漂移不记 / 只记真变化且无持平行 / 低于阈值不记 / 超阈值清仓仍记 | `tests/services/sync/test_advisor_portfolio_job.py` 21 passed；**灵敏度反向验证**（阈值置 0 → 3 条转红） |
| 数据修复 | 一次性脚本 `backend/scripts/repair_advisor_adjust_history.py`（幂等、默认 dry-run、只重建推导类行，官方行绝不触碰） | 开发库：**4907 行噪音 → 53 行真实调仓**；修复后 102 个且慢组合仅 8 个有调仓记录，`op=5` 行 0 条 |

### 开口项

| # | 事项 | 说明 |
|---|---|---|
| 1 | ~~且慢调仓历史只能从**首个持仓快照**起算~~ **已于 2026-11-04 解除** | ~~且慢 MCP 无历史调仓接口~~ — 且慢**有**官方历史调仓接口（Web GraphQL `Adjustment`，匿名可取、只需 `x-sign`），已换源，`ZH000129` 实测回溯到 2014-01-03。**残留范围**：仅计划型组合（官方返回空）仍从首个快照起算。见 D77 与 `docs/working-notes/qieman-official-adjustment-api-2026-11-03.md` |
| 2 | 阈值口径为「逐日比较 + 单日超阈」 | 若日后出现「一次调仓分多日、每天低于 0.5pp」的形态会漏记；届时改为累计口径并重标阈值 |
| 3 | 生产库（Turso）需执行修复脚本 | 部署后在生产环境跑一次 `repair_advisor_adjust_history.py --apply`（先 dry-run 核对行数） |
| 4 | 低于 0.5pp 的真实微调被有意忽略 | 宁缺勿噪；若用户反馈"小调仓看不到"，可下调阈值（需重新核对漂移 p99） |

### 复跑

```bash
cd backend && pdm run pytest tests/services/sync/test_advisor_portfolio_job.py -p no:xdist -q
cd backend && pdm run python scripts/repair_advisor_adjust_history.py            # dry-run
cd backend && pdm run python scripts/repair_advisor_adjust_history.py --apply    # 落库
```

## 2026-09-23 文字色收敛（二）收尾：真机亮暗六路由全 0 + 盲区处置落库（#1599）

承接批次 1/2/3 与真机工具修复 #1648/#1649。本卡四项验收标准（AC1–AC4）全部达成，issue 关闭。

### 真机 axe 验收（2026-09-23，axe-core 4.10.2 + 系统 Edge，亮/暗各一遍）
| 主题 | 路由 | 结果 |
|---|---|---|
| light | /explore | ✅ AA 0 违规 |
| light | /profile | ✅ AA 0 违规 |
| light | /asset/watchlist | ✅ AA 0 违规 |
| dark | /explore | ✅ AA 0 违规 |
| dark | /profile | ✅ AA 0 违规 |
| dark | /asset/watchlist | ✅ AA 0 违规 |

截图证据：`axe_shots/light/*.png`、`axe_shots/dark/*.png`（共享组件一改全站变版，已亮暗双档肉眼复核）。

### 本批次修掉的残留（真机口径，静态器读不到/估不准）
1. `.link-btn` / `.style-card--active` 品牌原色（`--color-rise`/`--brand-700`）当文字 → `--brand-ink`（亮 5.86 / 暗 6.55:1）。`views/profile/index.vue`。
2. 侧边栏品牌字标 `.sidebar-title` 亮色实际渲染 `--color-rise`(#e34f38, 3.85:1) → `--brand-ink`。根因：项目自定义主题变量 `--pure-theme-sub-menu-active-text` 亮色未对齐到 `-ink`（暗色已是 `--brand-ink`）。`layout/components/lay-sidebar/components/SidebarLogo.vue`。
3. `anomaly-panel__count/__foot` 带色底（`--color-warning-20` 合成暖底）用 `--text-tertiary-ink`(58%) 仅 4.32:1 → `--text-secondary`。`views/explore/components/ExploreAssetOverview.vue`。
4. 顶栏清空缓存按钮（`lay-panel`，全站常驻）：EP 默认 `--el-color-danger`(#f56c6c, 2.70:1) → 本仓语义危险色。覆盖为 `--color-danger`(#d4364a) 后纯文字落白底 4.74 达标，但 `text bg` 浅红实底压到 4.42；故**去 `bg`**（纯文字危险色落白底）+ 新增 `--color-danger-ink`（亮=本仓红 / 暗=#e8718a 提亮，暗底 4.9:1）。`layout/components/lay-panel/index.vue`、`style/colors.css`、`style/dark.scss`。
5. `--color-fall-ink` 落带色底（#f5f1e4 暖米，RiseFallText）仅 4.48:1（卡面盲区⑤，差 0.02）→ 加深到 `#1f6b43`（白底 ~5.7 / 带色底 ~4.84:1）。`style/colors.css`。

### 静态审计器复跑（`node scripts/audit_text_contrast.mjs --all`）
- 「不达标（建议换 -ink）」段**空**；「底色级令牌当文字色」不达标 0 处；「无同名 -ink」不达标 0 处 → **AC2 达成**。
- 余「大字/装饰场景」段：多处 `--color-danger` 作文字实测页底 4.59 / 卡底 4.74:1，**已 ≥4.5 达标**（脚本误归「不足」），换 `--color-danger-ink` 仅余量优化，非必须。

### AC4：静态器盲区处置结论（落库）
采纳卡内倾向：**静态器只做施工清单，验收一律以 axe 为准**。补记三类盲区：
- 盲区①继承来的颜色：静态器按 `color:` 声明归属，祖先设色后代继承量不到 → 交真机。
- 盲区②有效背景 ≠ 页底/卡底：静态器只按 `--bg-page`/`--bg-card` 估，看不见带色底（如 `--color-warning-20`、#f5f1e4）→ 交真机；本次 `--color-fall-ink` 带色底 4.48 即此类，已修。
- 盲区③ Element Plus 默认色不在本仓令牌体系：`--el-color-danger`(#f56c6c) 等 EP 原生色静态器扫不到、真机才现形 → 本仓统一用 `--color-danger-ink`（见上第 4 项）；注意覆盖 `--el-color-danger` 会连带改 EP 实底危险按钮底色（观感变更），与 #1600 同源，**不在本卡范围**。

### 验收标准
- [x] AC1 真机 axe 亮+暗、覆盖 /explore /profile /asset/watchlist，违规降到 0
- [x] AC2 静态器 A 类清零、B 类逐处有结论
- [x] AC3 共享组件亮暗双档真机截图证据
- [x] AC4 静态器盲区处置落 tech-debt.md

### 复跑
```bash
node scripts/audit_text_contrast.mjs --all
node scripts/axe_contrast_audit.mjs \
  --routes /explore,/profile,/asset/watchlist --shot axe_shots/light
node scripts/axe_contrast_audit.mjs --theme dark \
  --routes /explore,/profile,/asset/watchlist --shot axe_shots/dark
```

## 2026-09-26 docs:lint-md 存量遗留：守卫硬拦自证文件 + fixer 非幂等追加（PR #1706）

背景：`pnpm run docs:lint-md` 实为 `lint-md docs -f`（自带 fix 模式），2026-09-26 全量执行一次改写 99 个文档，规范化落地见 PR #1706（收 98 个，排除下述第 1 项文件）。落地过程确认两处存量遗留，**均非该次执行引入**，仅登记、不擅自修（处置方式待拍板）：

1. **`docs/working-notes/amac-encoding-incident-2026-08-17.md` 含 3 行 5 处字面 U+FFFD（替换符）**：该文件是乱码事件复盘，示例串与「名称含 U+FFFD 即丢弃」的规则表述本身就需要真实替换符，属有意保留；但 `scripts/guard_mojibake.py` 对 U+FFFD 是**无白名单硬拦截**（`check_text` 第 1 条），CI 乱码守卫又扫 PR 变更的**整文件**（`ci.yml` `mojibake_guard` job，pathspec 含 `*.md`） ⇒ **未来任何 PR 只要触碰该文件即红灯**（存量陷阱，与具体 PR 无关）。处置二选一待拍板：① 守卫给该文件加显式豁免清单；② 文件内示例改用转义写法（字面 `\uFFFD`）去掉真实替换符。
2. **lint-md 0.2.0 `no-empty-code-lang` fixer 对本文件 `94:`/`98:` 编号行非幂等**：fixer 取 AST 节点起始行整行 `trimEnd + "plain"` 后回写（`lib/fix-rules/no-empty-code-lang.js`），而这两行是存量编号摘录残迹（4 空格缩进被解析为无语言代码块），每次执行都被追加 `plain`（历史 ×9→×29→×40，2026-09-26 又 +3）。根因是该行内容本身损坏、fixer 不收敛。处置二选一：① 修复编号行使之不再落入「无语言代码块」；② 向 lint-md 上游提非幂等 issue。

## 2026-10-11 同一份「资产大类构成」数据在智能分析页与资产总览各画一遍（#2034 三轮开口项）

**背景**：#2034 二次核对时按「同一口径全站只画一次」扫了一遍
（判据落成 `scripts/tests/welcome_structure_dedup.test.js` 的最后一条用例），
`category_distribution` 的消费方除本卡已收口的 welcome 之外只剩三处，其中一处是新账：

| 文件 | 读法 | 处置 |
|---|---|---|
| `panorama/.../OverviewSummaryCard.vue` | 构成柱状图 | 保留（本卡之后**唯一**的资产大类构成图） |
| `panorama/.../CategoryBalanceTable.vue` | 与构成图同区块的**表格** | 保留（同一区块的两种读法，非第二个「图」） |
| `asset/IntelligentAnalysis.vue` | 「资产分布」环形图 + 同口径卡片 | **开口项**，见下 |
| `asset/inventory/useInventoryData.ts` | 只取「投资理财」切片做盘点，不画构成图 | 保留 |

> ✅ **已闭环（2026-10-15，#2150）**：按下面三条中的第 3 条处置——整块删除。
> 该页（原「智能分析」，现更名「复盘」）已重新定义为**只看时间维度的表现**，
> 与 panorama 同字段同接口同算法的四块（总资产+环比同比、大类占比网格、
> `category_distribution` 环形图、`getPositionGroups` 持仓表）全部删除。
> 处置理由与「同一份数据在一个视口里第二次出现，先问能不能去掉」的既有裁决一致
> （该裁决在 panorama 自己身上已执行过一次：`panorama/index.vue` 删 `AssetInsightPanel`）。
> 详见 `docs/working-notes/page-split-welcome-vs-panorama-2026-08-13.md` 的 #2150 补记。
> 下述三条为当时的备选项，保留以记录决策路径。

**开口项**：`IntelligentAnalysis.vue`（路由 `/analysis`，侧边栏「智能分析」）用
`distributions.category_distribution` 画了一张环形图，且标题写作「资产分布」——
但该字段的键是**资产大类**（流动资金 / 投资理财 / 房产 / 应收款…），
而卡片的 `info` 写的是「各大类市值占比（含汇率换算）」，**页面上没有任何地方告诉用户
「大类」是哪几类**；同页的 `type_distribution` 反而没有出口。三选一待拍板：

1. 环换数据源为 `type_distribution`（标注「产品类型」，与 `AssetAllocationDonut` 命名一致）；
2. 保留 `category_distribution` 但把标题/`info` 改成不歧义的说法（「资产大类」，并列出大类）；
3. 整块删除（该页以 XIRR / 快照走势 / 持仓为主，构成图与资产总览重复）。

**未在本轮动它的理由**：本轮的判据是「同一份数据在**同一个视口**里出现两次」，
智能分析页是独立视口，不属该判据；且改它要选上面三条之一，属产品决策，不在 #2034 范围内。

## 2026-10-10 基金经理画像卡一期扩展：归因修正 + 降级判断推翻（#1970 扩展）

**动因**：为扩展 #1970 的经理详情区块做数据源可行性实测，结果推翻了「经理字段拿不到」的既有判断。

| 旧判断（#1970 关卡结论） | 实测结论（2026-10-10） |
|---|---|
| `managers.sum_scale` / `best_return` / `appointment_date` 填充率 0% → 字段不可得 | `ak.fund_manager_em()` **稳定返回 36,468 行**，这三列本就存在，但被 `_filter_managers` 丢弃、`_save_data` 不写 |
| `fund_managers.start_date` / `end_date` 空 → 任期降级 `—` | `fundf10.eastmoney.com/jjjl_<code>.html`「历任基金经理」表可直接取到，且带逐基金任期回报 |
| 「基金经理信息未同步」= 接口不稳定 | **归因错误**：接口不稳是偶发 `IncompleteRead`（已有重试覆盖）；主因是自己没用它的字段 |

**影响面**：
1. `tech-debt.md` §1「基金经理信息未同步」一条的归因已改写（原归因会持续误导后续读者去「调研替代接口」）。
2. `docs/working-notes/product-detail-page-design-2026-10-08.md` §6 经理行新增 §6.1 修正说明，避免后续按「字段空是常态」做决策。
3. **模型列（`Manager.sum_scale` / `best_return` / `appointment_date`、`FundManager.start_date` / `end_date`）全部已存在** → 修复是纯写入侧改动，**零 DB 迁移**。

**诚实降级原则不变**：解析失败仍降级 `—`，只是「拿不到」从「必然」变为「偶发」。

详案：`docs/working-notes/manager-profile-card-phase1-design-2026-10-10.md`
（含数据源台账、三个实测坑、转换层设计、头像防盗链 567 硬阻断的实测证据）。

## 2026-10-18 `ClearedPosition` 表废弃（#2131 · 账本对齐 A' 拍板 7）

**背景**：`cleared_positions` 表（`domains/watchlist/models.py`）字段齐全但**自建立起零写入、零读者**（frontend 零命中、无端点），踩数据策略硬规则「新表必须有读路径」。

**拍板结论：废弃，不改造为缓存表。** 清仓周期统计改由 `services/analytics/cleared_cycles.py` 从流水**实时聚合**（`GET /api/summary/cleared-cycles/`，复盘页消费），不新增写入方。不改缓存的理由：聚合成本≈0（family 级千行流水、毫秒级），而缓存表要引入清仓时 upsert 写入方 + 存量回填 + 与流水的一致性维护，违背 #2131 自己的验收「不新增写入方」。

**落地形态（非删表）**：

- 模型定义保留，类 docstring 标注「已废弃 + 禁止新增读写」——**避免破坏性删表**（`WatchlistItem.source_cycle_id` / `next_review_date` 仍引用其语义，删列属另一决策）；
- 无任何迁移；无数据变更。

**遗留开口项**：

| # | 事项 | 说明 |
|---|---|---|
| 1 | `WatchlistItem.source_cycle_id` 悬空 | 该列语义「关联的清仓周期ID」指向已废弃表；新周期只有聚合结果没有行 ID。待自选/复盘链路真要「跳转到某轮周期」时，改用 `symbol + cycle_number` 定位，届时评估删列 |
| 2 | 自选「已清仓」检测仍走 `SUM(quantity)==0` | `watchlist_service.py` 的 cleared 分组依赖**残留的零份额持仓行**，而 app 清仓是 `db.delete` 整行——已全删的标的反而匹配不到。清仓周期聚合（流水口径）是更可靠的「已清仓标的」来源，收敛属另一张卡，本卡只登记 |
| 3 | 生产库 `cleared_positions` 表空转 | 表存在但无行无读者，不阻塞；如需回收可在后续迁移中 drop（须先完成开口项 1） |

**验收对应**：#2131 三项验收——周期级盈亏/胜率可查（端点 + 复盘页「清仓周期复盘」区块）、不新增写入方（纯读聚合）、`ClearedPosition` 去留结论落代码 docstring + 本条登记。
| **资产快照四列（`realized_pnl` / `unrealized_pnl` / `total_pnl` / `money_fund_income`）API 暴露但无 UI 消费者，且与 FIFO 自算口径并存** | 中 | `asset_snapshots` 的这四列读的是**流水 `transactions.realized_pnl`**（存量库该列全 0，与真零盈亏不可区分），而「已落袋表现」等页面用的是 **FIFO 配对自算**（#994 Phase 0 口径 v2）——**两套口径并存且不等价**。此前流传的说法「这四列写而不读」**不准确**：`GET /api/summary/snapshots/` 经 `_snapshot_payload` **确实返回**它们，准确表述是「API 暴露但无 UI 消费者」 | **不展示，先统一口径**。把这四列直接接到 UI 上会给出与「已落袋表现」**互相矛盾**的两个已实现盈亏——比不展示更糟。处理顺序：① 先定「已实现盈亏」唯一口径（流水列 vs FIFO 自算，二选一，倾向 FIFO 自算并把流水列标为「不可用」）；② 口径统一后，这四列若仍有展示价值，再在 `pnl_snapshot_store` 侧重建（可回溯、有失效机制），而不是复活 `asset_snapshots` 的旧列；③ 在此之前，`AssetSnapshotItem` 刻意不声明这四个字段（前端 `api/summary.ts` 已注明）。来源：#2132（2026-10-21 核实代码后登记）。 |
| **`asset_snapshots.snapshot_date` 只是标签（= 落库日），回填等于把今天的值贴到历史日期** | 中 | 取数链无日期过滤、全仓无失效/重算钩子，故 `write_asset_snapshot(..., snapshot_date=<过去某日>)` 产出的是「今天那一刻的账面值」却挂在历史日期上——**看起来有历史、实则不可信**。#1812 当初为此**否掉了整张 `asset_snapshots`**（改做 `pnl_snapshot_store`），#1926 又在 `PnlDailySnapshot` docstring 重述了一遍区别，但**后端没有权威落点** | **禁止伪造式回填，允许精确修错**（已落档：#2132 → D62；**2026-10-28 D65 修订边界**：禁止的是「用当下引擎写历史日期」，已知错误行若正确值可精确推导则**必须修正**——当日已据此修正 88 行被跨账本重复导入虚增 506,021.09 元污染的快照，脚本 `backend/scripts/fix_asset_snapshots_orphan_inflation.py`，备份 `invest.db.bak-20261028-172404-snapshot-fix`）。要「截至某日」的可回溯时点序列，**用 `pnl_snapshot_store`（`PnlDailySnapshot`，#1926）**：按日物化 + 三道失效机制 + 改持仓后历史自动跟着变。**若确需资产曲线**：要么改用收益日历那条链，要么新采真时点（新增「数据时点 / 入库时点」两列区分），**不得靠回填伪造**。**已体检（2026-10-21，`backend/scripts/audit_asset_snapshot_gaps.py` 只读跑真库）**：`asset_snapshots` 真库共 575 行 / **44 个日期**（区间 2026-08-10 ~ 2026-10-18，家庭级 44 / 账户级 531），**缺 26 天、其中 19 天是工作日** ⇒ 现有历史**不是日历连续**的；**无任何事后补写痕迹**（标签日 ≈ 落库日，阈值 2 天）⇒ 已有历史是可信的，缺的是「没写」而不是「写错」。下一步：按 #2132 的推荐方案决定是否纳回每日调度（改动前先补 D21 的决策口径）。来源：#2132（2026-10-21 核实代码 + 真库体检后登记）。

## 2026-10-27 风格分布覆盖率的**分母**含「永远无箱体」资产，指标有天花板（#2628）

**现状**：`GET /api/funds/style/portfolio/` 的 `coverage_pct` = 有箱体持仓市值 / **全部持仓市值**，分母包含货币基金、现金、部分上游无箱体的指数/QDII。这些资产再跑多少次 `fund_style` 也不会产生箱体，于是覆盖率有一个**永远到不了 100% 的天花板**。

实测（2026-10-27，本地库）：121 只持仓仅 2 只有箱体 → 8.35%，未覆盖清单里明确有「银河水星现金添利货币市场基金」这类货基。后果是面板上的低覆盖率会被误读成「同步没在跑」，而实际是口径如此——这正是 #2628 落地后用户第一反应会问的问题。

**为什么没在本卡改**：`coverage_pct` 是 #2478 定下的契约（`frontend/src/api/funds.ts` 的类型注释也写死「覆盖率不是权重」），换分母属口径变更，会影响既有消费方与 `api.md` 文档；#2628 只做前端消费，不擅自改后端口径。

**处理策略（2026-10-28 已收敛）**：`portfolio_style_exposure` 新增 `eligible_market_value_cents` + `eligible_coverage_pct`（分母只算场外基金/ETF，剔除货基/现金与 QDII），`coverage_pct` 原样保留以兼容；前端主数字改用 eligible，全量覆盖率降为括号提示。判据：① 分母只含 `ELIGIBLE_COVERAGE_ASSET_TYPES`（fund/etf）且非 QDII；② **无合格资产时返回 `null` 而不是 0**（「0% 覆盖」与「没有可覆盖资产」是两件事）；③ 与旧字段并存，既有断言（66.67% / 100% / 0%）全部不变；④ 前端两个面板共用 `frontend/src/utils/styleCoverage.ts` 的 `effectiveCoveragePct` / `coverageScopeHint`，不在各视图各写一份口径。

**判据（测试）**：`backend/tests/services/test_fund_style.py` 的 `test_portfolio_eligible_coverage_*` 四条（货基不入分母 / 无合格资产回 null / QDII 剔除 / 有合格品种但未覆盖 = 0.0）；`frontend/src/utils/__tests__/styleCoverage.spec.ts` 钉「null ≠ 0」与口径提示只在两数不同时出现。

## 2026-10-29 D20 二期 UI：持仓改派组合的四个开口项

**已落地范围**（先划清，避免与下面的开口项混淆）：盘点页持仓表新增「所属组合」列，区分「显式指派」与「账户继承（随账户）」，行内浮层可改派到任一组合或退回账户默认组合；组合详情页持仓表在「所属账户」列加「随账户」标记（**只读**，无操作入口）。

后端**零新增端点**——复用 `PATCH /api/positions/{id}/` + `position_service.resolve_portfolio_change`（传 `null` = 退回继承）；唯一改动是 `build_portfolio_holdings` 的持仓行**增发** `portfolio_id`（只增不改，资产行刻意不下发）。

| # | 开口项 | 现状与为何没做 | 处理策略 |
|---|---|---|---|
| 1 | **批量改派** | 现有端点只有单条语义。前端若循环 N 次 PATCH，中途失败会留下「改了一半」的中间态（前几条已提交、后几条未改），且无回滚、无事务边界 | 后端补 `PATCH /api/positions/portfolio/`（body `{ids: [], portfolio_id}`）走单事务后再做前端批量。**不要先做前端循环兜着**——那会把数据一致性问题伪装成 UI 问题。触发条件：实际使用频率证明「一次要改 3 条以上」是常态 |
| 2 | **组合详情页「移出本组合」动作** | 该动作本质是 `portfolio_id = NULL`（退回账户默认组合）。但若账户默认组合**就是**当前组合，移出等于什么都没发生——直接给按钮会造成「点了没反应」的假象 | 若要加，二选一：① 改为「改派到其他组合」并跨页面复用 `PortfolioAssignCell`；② 保留单向动作但确认文案必须写清落点（「移出后归入账户默认组合『固收+』，若二者相同则无变化」）。**禁止**只做一个裸的 null 动作 |
| 3 | **买入 / 记账时直接选组合（根治）** | 当前持仓默认 `portfolio_id = NULL` → 继承账户默认组合，于是每买一只成长类标的都要回盘点页改一次派。事后改派只是补丁 | 记账抽屉（`manual` 流程）+ 导入向导 + 快速记账快捷键统一加「所属组合」字段，默认值 = 账户默认组合。牵动面大（`ManualOpSwitch` / 导入映射 / 快捷键链路），需独立设计文档，不宜搭在 UI 改动里 |
| 4 | ~~**货基 / 逆回购行仍提供改派入口**~~（**2026-11-01 已收口**，见下方「开口项 4 收口」） | `EXCLUDED_ASSET_TYPES = ('money_fund', 'reverse_repo', 'cash')`（`backend/app/core/asset_types.py:121`）的持仓在盘点页也会显示「所属组合」并可点开改派，但 `build_portfolio_holdings` 经 `should_exclude_from_investment` 把它们过滤掉 ⇒ **改派成功但组合视图永远看不到，是无效交互**。前端无法拦：该集合的单一真相源在后端常量，`GET /api/utils/enums` 不下发，硬编码三个值等于抄第二份真相源（与 #1171 枚举一致性纪律冲突） | 后端在持仓行增发 `in_portfolio: bool`（= `not should_exclude_from_investment(pos)`），前端据此把该列渲染成「— 不进组合」并禁用改派。成本小，但属独立契约变更，本卡未做 |

**判据（测试）**：`frontend/src/views/asset/inventory/__tests__/portfolioAssignModel.spec.ts` 17 条钉住归属五态（显式 / 继承 / 无归属 / 未知 / 不进组合）以及「`undefined` 不得当成 `null`」「`in_portfolio` 缺失不得当成 `false`」；`backend/tests/domains/test_d20_portfolio_phase2.py::TestHoldingsAssignmentMode` 钉住持仓行透出 `portfolio_id` 且显式指派压过账户继承。

**为什么第 4 条值得单列**：它不会报错、不会丢数据，只会让用户「改了但看不到效果」，进而怀疑整个改派功能是坏的——这类静默无效比崩溃更难排查。

### 开口项 4 收口（2026-11-01）

**做法**（按上表「处理策略」原样落地，未改口径）：

| 层 | 改动 | 说明 |
|---|---|---|
| 后端 | `services/position_presenter.enrich_position_dict` 增发 `in_portfolio` | `= not should_exclude_from_investment(p)`，判据与聚合层**同一个函数**，不按 `asset_type` 重写一遍 |
| 后端 | `services/ledger_service.get_positions_paginated` 增发 `in_portfolio` | 「三条序列化路径」的老坑：holdings / `PositionOut` / 账户持仓手工拼字典各写一份，漏一处该页就永远显示「—」。**这条是测试逼出来的**——先只改 presenter 时 `test_ledger_positions_also_carry_the_flag` 直接 `KeyError` |
| 前端 | `portfolioAssignModel.PortfolioMode` 加 `excluded` 态 | `resolvePortfolioOf` 里**优先于** `portfolio_id` 判断：先答「能不能归」再答「归到哪」 |
| 前端 | `PortfolioAssignCell` 渲染「— 不进组合」+ `el-popover :disabled` | 渲染成 `<span title>` 而非按钮：不可交互的结论不该长得像入口；`title` 写清原因，避免被当成 bug 待查 |
| 前端 | `InvestmentPositionTable` 的 `resolvePortfolio` 改引用 `PortfolioAssignment` 类型 | 原先在 props 里抄了一份 mode 字面量联合，加 `excluded` 时表格与纯函数会各说一套**且 TS 不报错** |

**关键判据**：① `in_portfolio === false` 才是 `excluded`，`undefined`（旧缓存 / 未升级接口）**不得**当 `false`，否则所有持仓都会被标成「不进组合」；② 显式覆盖 `count_as_investment=True` 的货基必须回 `True`（`test_count_as_investment_override_flips_the_flag`），否则盘点页说「不进组合」、组合页真能看到它，比原来的静默无效更懵。

### 走查实测（2026-10-29，真机 Edge + 真实前端渲染）

**环境**：worktree 内独立 dev server（`:8850`，临时 `cacheDir`），`/api/**` 全 mock（本 worktree 无真实库，`portfolio_id` 是否真透出由 pytest 覆盖）。16 项断言全 PASS：

| 断言 | 证据 |
|---|---|
| 表头含「所属组合」 | `['产品信息','归属账户','所属组合','市值','盈亏','操作']` |
| 继承态 | `['固收+\n随账户', '固收+\n随账户']` |
| 显式态 | `['成长策略', '成长策略']`（同账户内混入成长类，正是本卡要解决的场景） |
| 无归属 / 未知 | `['未归属', '—']` |
| 触发按钮具名 | `改派组合：易方达裕祥回报，当前归入「固收+」（随账户）` |
| 改派提交 | `PATCH /api/positions/1/` body `{"portfolio_id":5}`，该行即时变显式态（局部更新，未整页重取） |
| 退回继承 | `PATCH` body `{"portfolio_id":null}`，该行恢复「固收+ 随账户」 |
| console | 无 error |

**走查抓到一个真缺陷（已修）**：点「当前已选中的那一项」时浮层不关、也不提交，点击完全无响应。

根因不在本组件，而在 Element Plus：`el-radio` 的变更事件来自原生 `<input type=radio>` 的 `change`（`radio.vue` 里只挂了 `onChange`），而**原生 radio 在已选中状态下再点不触发 `change`** ⇒ `onPick` 从不被调用 ⇒ `visible` 从未被置 false。`onPick` 里那句「未变化不提交」的守卫因此成了永远走不到的死分支。

修法：给每个选项补 `@click="onPickSame(value)"`，点当前项时只收起浮层（不提交）。值真变化时该函数不做事，提交仍走 `change → onPick`，不会一次点击提交两遍。**这类「点了没反应」只有真机能抓**——`vue-tsc`、单测、lint 全绿，代码读起来也毫无破绽。

**顺带记录（不改）**：`el-popover` 的浮层内容对每一行都常驻 DOM（10 行 = 10 份 radio-group），仅一份可见。当前页大小 10，开销可忽略；若将来持仓表上到百行且有明显内存/首屏压力，再评估 `:teleported` + 懒渲染。

**顺带核实（同日）**：**提升覆盖率本身不需要开发**——目标池 `resolve_targets()` 取「持仓 + 自选」（`orchestrator.resolve_targets`），`fund_style` 已在日调度（`SCHEDULER_FUND_STYLE_ENABLED` 默认启用，cron `30 22 2 * *` 月度增量），CI `daily-snapshot.yml` 每天跑 `pdm run scheduler` 并 catch-up，手工补数入口（`--targets` / `--target-file`）已由 #2662 修好。故本条债只针对**指标口径**，不针对数据通路——不要把它当成「数据没在同步」去排查。

## 2026-10-29 投顾组合无写者字段（`benchmark` 名称 / `strategy_type`）

**背景**：`advisor_portfolios` 有 5 个字段长期 0% 填充（`strategy_type` / `cum_return` / `running_days` / `benchmark` / `excess_return`），本机 114 只组合实测全空。2026-10-29 逐字段实网复测后分成两类，**性质完全不同**：

| 字段 | 结论 | 处置 |
|---|---|---|
| `cum_return` | 天天 `SYL_LN` **有值**（实测 18.46） | ✅ 已闭环：适配器写入，与 `return_since_incep` 同源（同一原始值两个读者） |
| `running_days` | 天天 `getTGQuoteByFavor.RUN_DATE` **有值**（实测 1556） | ✅ 已闭环：适配器补写 |
| `excess_return` | 无接口直接给，但**可算**：`return_since_incep − benchmark_return_since_incep` | ✅ 已闭环：**读取侧现算**（`advisor_profile.build_advisor_profile`），**不落库**——纯派生值按数据策略「能算出就不存」 |
| `benchmark` | 天天两个接口只给基准的**收益数值**（`BENCHSYL_*`），**不给基准名称** | ⛔ **无写者**，保留列 |
| `strategy_type` | 无接口给出（且慢/天天/好买均无此字段），平台侧只有 `risk_level` | ⛔ **无写者**，保留列 |

**为什么保留而不删列**：删列不可逆，且将来换平台接口后可能有值；更重要的是「列存在但为空」是一个**可见的信号**，而「列不存在」会让后来者以为从没打算做。故在两列的模型注释里显式写「无写者，见 tech-debt」，避免下一轮把 0% 又当成一次新发现去排查。

**⚠️ 本轮最贵的教训：0% 不等于数据源缺失。** 此前 `models.py` 的注释写着「回撤 / 超额 API 不直接提供」，那是**只探测了 `FundIATGInfoAggr` 一个接口**就下的结论。实网复测 `getTGQuoteByFavor`：`MAXRETRA_LN` 24.33（回撤）、`SHARPE_LN` 0.16（夏普）、`RUN_DATE` 1556、`ANNSYL_LN` 4.19 全都在；`BENCHSYL_*` 9 个区间在 AGGR 里也全有值。⇒ **「记成 API 不提供」其实是「适配器没请求」**。下一个人看到某列 0% 时，先确认「有没有接口真的问过」，再写「数据源不支持」。

**遗留（未在本轮处理）**：

1. `benchmark`（名称）需要一个能给出「业绩比较基准」文本的数据面——天天 App 详情页有，但不在上述两个接口里；属**新数据源调研**，不是补字段。
2. `strategy_type`（均衡/进取/稳健）若要落地只能是**策展字段**（进 `advisor_catalog` 注册表，人工维护），不得靠猜。与 `allocation`（五笔钱）同性质，见 `CURATED_OVERVIEW_KEYS`。
3. 天天组合每只现在**每次同步 2 次 HTTP**（AGGR + QUOTE，节流 2s）⇒ 111 只约 7~9 分钟。这是取全字段的必要代价，若要压缩得改「按需回填」（只对用户触达的组合抓 QUOTE 面）。

## 2026-11-03 品类聚合用「库内最新净值」、总资产用「持仓快照价」（两套基准并存）

**现象**：账户管理顶部「基金（含货币基金）」「股票（含 ETF、可转债）」两卡取
`/api/ledgers/fund-aggregation/`、`/api/ledgers/securities-aggregation/`，市值走
`NavService` 的**库内最新净值**；而总资产（`/api/summary/`、资产快照、资产总览的
各维度分组）走 `position_valuation.market_value_cents`，基准是
`positions.current_price`（持仓快照价）。同步滞后时两者会差一个净值日，表现为
「品类卡合计 ≠ 总资产里对应的那一块」，容易被读成「又各写了一套实现」。

**为什么本轮没有统一**：

1. `position_price_job` 每天把场外净值回写进 `positions.current_price`，稳态下两个
   基准非常接近，差的是**同步新鲜度**而不是定义；
2. 若把 summary 域整体切到 NavService：总资产、资产快照、环比 / 同比会一起跳变，
   而历史 `asset_snapshots` 行是按旧基准写下的 —— 等于制造一次口径不连续，
   按 D62 / D65 的口径纪律，属于要先定决策（含是否提 CALIBER 版本）的事；
3. 反向把聚合侧改回 `current_price`，会推翻 #1133 修过的「账本页与聚合页市值
   不一致」，属倒退。

**本轮已做**：同一页内不再各写一套 —— 盘点页与账户管理重复的「投资分布」卡已删除，
`/api/summary/groups/` 也已改走唯一市值口径（见 `test_summary_total_assets_contract.py`
的 `TestDimensionGroupsShareTheSameValuation`）。

**待决策**：两套基准是否统一、以哪一侧为准。判据是「持仓多久同步一次」与
「快照历史能否重算」，不靠拍脑袋换基准。

## 2026-11-05 持仓状态机散落、不变量无库级兜底（#2875，已结项 2026-11-08）

**现象**：`positions` 的状态迁移（清仓、清仓后再买入、锚点覆盖判定、无锚点时从流水派生）
集中在 `position_service.py` 的若干私有函数里，只有服务层能调用；导入、重建、数据修复
脚本各自照抄一遍。任何一条写路径只改一半，库就停在「`cleared` 但仍有份额」这类自相矛盾态，
而读侧（总资产、市值、锚点口径）会**静默**按错的那半算。

**本轮已做**（2026-11-05，切片 A + B）：

- 切片 A：`positions` 加库级 CHECK `ck_positions_cleared_zero_qty`（清仓态必须零份额）与
  `ck_positions_anchor_qty_needs_date`（锚点有份额就必须有日期）。
  迁移 `migrate_positions_state_check_constraints` 双引擎：SQLite 整表重建（含索引重建 +
  外键 PRAGMA 关/开 + 自校验）、PG 走 `ALTER TABLE ADD CONSTRAINT`。
  真实库副本实测（281 行持仓 / 1930 笔流水 / 212 条 import_meta）：三条子表行数、
  8 个索引、37 列全部原样；存量 0 违反，故**不改任何数据**。
- 切片 B：`is_covered_by_anchor` / `mark_position_cleared` /
  `reactivate_cleared_position` / `derive_state_from_txns` 迁到
  `app/domains/positions/state.py`（纯函数、不碰 Session），服务层改为导入。
  `position_service.py` 2468 → 2339 行，基线同 PR 收紧。

**一条刻意不做、一条改方向式**（首轮 CI 9 例转红，把「看起来显然的不变量」打回）：

- `cleared ⇒ cleared_at IS NOT NULL` **不做**：`migrate_positions_cleared_at` 把该列 NULL
  定义为「无已知清仓时间」，旧库允许该形态，加了会让这类库拒绝启动且无法自动修复。
- 锚点「两列同空同非空」**改成方向式**：只禁「有份额却无日期」
  （`snapshot_quantity IS NOT NULL AND snapshot_date IS NULL`），反向放行。对称式必须
  放弃——`migrate_positions_snapshot_anchor` 的官方升级路径就是「回填 `snapshot_date`、
  **份额列保持 NULL**」（历史份额已丢），而本迁移违反时 fail closed，对称式会让每个跑过
  锚点迁移的真实库下次启动被直接拦死。反向则必须禁：`_is_covered_by_anchor` 见
  `snapshot_date is None` 恒返回 False，锚点被静默忽略、重算退回全量流水口径，
  正是 #1968 / #2382 那类「份额重复累加」的复发形态。

用例守住两侧：`test_cleared缺清仓时间不被拦`（不许多拦）与
`test_迁移产物_有快照日无份额_不阻断启动且可写`（不许误伤升级路径）。

**剩余（未做）→ 2026-11-08 结项移交**（本卡关闭，不再以「架构债」名义承载数据修复）：

- `process_buy_or_deposit` 403 行 / 圈复杂度 84 → **已闭环**（#2873 八抽）：
  `position_service.py` 2468 → **469 行**，买入 / 卖出 / 快照 / 转债命令各成文件
  （`position_buy_command.py` / `position_sell_command.py` / `position_snapshot_command.py` /
  `position_bond_command.py`），纯函数状态层为 `domains/positions/state.py`。
- 孤儿流水（`position_id IS NULL`）的「归因与重挂时机」→ **口径已定、机制已落地**：
  `services/sync/jobs/orphan_backfill_job.py` 按 `symbol_norm` 身份键扫描挂回（已注册每日调度，
  `SCHEDULER_ORPHAN_BACKFILL_CRON` 默认 `30 23 * * *`），挂回后强制走
  `recompute_position_from_transactions` 全量重算而非增量加减；同键命中多行一律跳过计
  `ambiguous`，宁可不挂也不挂错。只读审计 `scripts/audit_orphan_batches.py` 按导入批次与
  `legal_cash / reattachable / ambiguous / cleared_history / sell_without_buy / unpositioned`
  定性，供按批决策（不代做 UPDATE）。
- 存量孤儿流水的数据处置（**不是架构问题**）→ #3004：导入落库未按交易日重放，
  时间倒序的交割单会让卖出先于买入入库、退化为孤儿；修在 `ImportOrchestrator.commit()`
  入口，对全部解析器生效。其「遗留」段（期初持仓缺口需补更早交割单或期初快照）
  才是剩余数据补齐项。
- PG 侧约束真库验证 → #2874 / D81（CI 无真 PG，当前只钉 SQL 形态）。

2026-11-08 只读复核（`backend/invest.db`，`mode=ro` + `PRAGMA query_only=ON`）：
`position_id IS NULL` 共 **865 笔 / 9 个导入批次**。其中合法现金（存取、`__CASH__` 哨兵、
货基 / 逆回购口径 A）**本就不该挂持仓**；可挂回批次由夜间 job 消化；「已清仓历史 /
无源卖出」挂不回任何持仓行，属 #3004 遗留的数据补齐。故本卡架构侧已无剩余动作。

## 2026-11-08 #2879 显式 any 治理：业务侧已清零（含历史分刀依据）

**结论（收尾复核，第一~第九刀全部合入 `dev` 后）**：业务侧显式 `any` 已清零，#2879 已关闭。
`node scripts/guard_ts_any.mjs` 实测扫 1136 个文件，any 共 **14** 处，全部落在
`utils/localforage/types.d.ts`（守卫 `EXEMPT_FILES` 唯一一项，三方 typings 自带 any），
**业务待收敛 0 处**；`scripts/ts-any-baseline.json` 全零冻结。
下文「本轮已做 / 剩余清单」保留为**当日中间态**记录——分刀依据与已踩过的坑仍然有效，
存量数值以本节结论与基线为准。

**本轮已做**：47 处 `catch (e: any)` 与后端错误信封取值收敛到
`frontend/src/utils/errorMessage.ts`（unknown 显式收窄）；图表 formatter / `chartRef`
改用 `frontend/src/types/chart.ts` 的具体类型；`utils/message.ts`、
`utils/globalPolyfills.ts`、`utils/theme.ts`、`utils/print.ts` 等补具体类型。
守卫 AST 口径实测 304 → 239（本轮 -65）。

**护栏（本轮收口）**：`scripts/guard_ts_any.mjs` 新增文件 any 上限 3 → 0（零容忍，
`--write` 也不得把新文件 any 登记进基线），回归网 `guard_ts_any.test.js` 15/15；
`scripts/ts-any-baseline.json` 收紧到 239 并刷新 `generatedAt`；
`frontend/eslint.config.js` 对本轮 27 个已清零文件开 `no-explicit-any: error`
（收尾时这道「零容忍区」已退役：TS/TSX 与 `.vue` 两条配置现均直接
`no-explicit-any: error`，`.d.ts` 由 `globalIgnores` 排除）；守卫报告单列「豁免 / 业务待收敛」。

**当时中间态清单（业务存量已由后续九刀清零，仅存历史价值；14 处豁免仍在）**：

- 豁免：`utils/localforage/types.d.ts` 14 处是上游 typings 自带 any，改成 unknown
  只会引出成片 `as` 断言且升级依赖即被覆盖 —— 卡内建议保留，已在基线
  `exemptions` 字段登记理由，不计入待收敛数。
- 大头：`utils/tree.ts` 16、`router/utils.ts` 11、`views/asset/panorama/index.vue` 10、
  `views/explore/components/detail/useRankTables.ts` 7、
  `views/asset/ledgers/components/OrphanCleanupDialogs.vue` 7、
  `store/modules/multiTags.ts` 6、`views/asset/ledgers/components/LedgerCard.vue` 6 等；
  其余多为每个文件 1~4 处的组件 props / 测试夹具断言。
- 后续刀按文件族切，不要机械替换：本轮实测把 35 处收窄到 `PreviewRow` 会牵出 79 个
  跨测试夹具与 el-table `DefaultRow` 边界错误；把 15 处 `Record<string, any>` 改
  `unknown` 又牵出 18 个属性访问错误。每刀应先给测试夹具 / 边界补具体类型，再改实现，
  并在同 PR 跑 `--write` 收紧基线（否则守卫只挡「比基线多」，挡不住原地不动）。
- 口径：#2879 是 Q3-GREEN 持续治理，卡内明确「不追求一次清零」；权威存量以
  `scripts/ts-any-baseline.json` 为准，本节只记录分刀依据与已踩过的坑。
- 收口判据（复核用，两条都要满足）：`node scripts/guard_ts_any.mjs` 退出码 0 且报告
  「业务待收敛 0 处」；`git show origin/dev:scripts/ts-any-baseline.json` 全零。
  只看「守卫绿」不够——它只保证不比基线多，允许原地不动（正是本节 225 处能挂一层的原因）。
