---
title: 定时任务处理
permalink: /dev/scheduler-tasks
---

> 本文有两个调度通道，**按运行环境二选一或并用**：
>
> | 通道 | 宿主 | 适用 | 章节 |
> |------|------|------|------|
> | 本机常驻（进程内 APScheduler） | 你的 Windows 机器 | 本地开发/自用：打开应用即自动更新 | [§本机常驻](#本机常驻每日数据抓取1467) |
> | 外部触发（CI / 系统 cron） | CI runner / 服务器 | 生产：无常驻进程 | [§外部触发](#每日定时调度1182-已落地) |

## 本机常驻每日数据抓取（#1467）

**解决什么**：本机没有常驻定时器时，「外部触发」通道在本机根本不生效（实测 CI
daily-snapshot 因 secrets 缺失连续 7 天全红，本地库净值止于 2026-08-14、温度止于
2026-08-02）。本节补上「本机常驻」这一环：**应用一起来就在进程内按 cron 更新数据**，
不需要任何外部定时器。

### 两种起法（同机只会有一个生效）

| 方式 | 命令 / 开关 | 说明 |
|------|------------|------|
| 应用内（默认） | `.env` 置 `SCHEDULER_ENABLED=1` | 运行 `dev.cmd` / `flask run --debug` 时随应用启动，零额外操作 |
| 独立守护进程 | `pdm run scheduler-daemon` | 后端不跑也想每天更新时用；`--force` 可忽略开关 |

> 单实例锁 `backend/data/daily_scheduler.lock` 保证同一台机器只有一份在跑：先到先得，
> 后者只会在日志里说明一句然后放弃。进程退出（含崩溃）由内核自动释放，无需人工清理。

### 每日任务

| job | 触发（北京时间） | 内容 |
|-----|-----------------|------|
| `temperature` | 20:00 | 温度计：集思录中位 PB / 韭圈儿 / 行业拥挤度 / 乖离率，即**温度计页面**的数据 |
| `fund_nav` | 21:30 | **自选 + 持仓**的基金净值当日增量（目标池由 `orchestrator.resolve_targets()` 现取） |
| `price_history` | 17:30 | **场内日线**（股票 / ETF / 可转债；目标池 = 持仓 + 自选的场内代码）：每日 OHLC 落 `price_history`，增量按「库内最新交易日的次日」**缺口回补**（漏跑可自愈） |
| `index_daily` | 18:00 | **指数日线**（#275 / #861）：万得系（韭圈儿）+ 交易所宽基（沪深 300 / 中证 500 / 创业板指……共 12 只，腾讯直连）落 `index_daily`；目标池是固定清单，与持仓/自选无关 |
| `position_price` | 22:15 | **持仓现价回写**（#1104）：场外基金写已确认净值、场内写最近交易日收盘价 → `positions.current_price`；纯本地（不联网），目标池 = 持仓表本身 |
| `advisor_portfolio` | 22:00 | 投顾组合持仓 / 调仓快照（且慢 + 天天，目标池 = 库内全部在售组合） |
| `advisor_portfolio_nav` | 22:30 | **投顾组合净值序列**（详情页走势图）：且慢 MCP `GetPortfolioNavHistoryV2` 一次拉全历史，落 `advisor_portfolio_navs`。目标池 = **用户触达的组合**（自选 ∪ 持仓），不做全库刷；首次查看不在池内的组合按需补拉 |

> `position_price` 必须排在 `fund_nav` 与 `price_history` **之后**：它读的就是前者刚落库的
> `daily_worth`、后者刚落库的 `price_history.close`，早了会写到旧口径。它是「持仓盈亏非零」
> 的唯一自动修复路径（导入路径只会把成本价复制成现价）。`balance` 计价持仓不在其列
> （无份额可乘）；货基按面值 1.0000 元写。
>
> `price_history` 之所以要进本机任务（#1104）：原先只靠 CI 每天跑一次，增量又写死
> 「昨天→今天」，没有任何自愈能力——实测持仓股票的最后行情停在 8/28，自选页「最新价」
> 只能回落到导入当天的快照（与实时价偏差 -63%）。注意 ETF 两源（东财 / 新浪）的**当日**
> K 线常要次日才齐，缺口回补会在下一次运行时补齐，因此盘中看到的静态价就是上一交易日
> 收盘价，前端用 `price_as_of` 标注数据日期。

>
> `advisor_portfolio` 排在建净值之后是刻意的：且慢调仓快照带的是当日占比口径。
> 它同时是**计划型组合调仓历史的唯一来源**——这类组合（`LONG_WIN` / `LONG_WIN_S` 等）
> 在且慢官方调仓接口里本来就返回空，明细只能靠相邻两次快照对比推导
> （见 `_derive_adjust_from_snapshots`），不每天留一份快照就永远推不出调仓。
> 其余且慢组合自 2026-11-04 起走官方 GraphQL（`source='qieman_official'`），不再依赖这份快照。

- **非开盘日不抓**：周末 / 法定节假日 / 调休补班周末一律跳过（口径唯一来自
  `app/core/trading_calendar.py`）——非交易日没有新数据，空跑只会白送请求 + 留下失败审计。
- **启动补跑**：应用启动后延迟 180s 检查「当天已过触发时刻、却还没有成功记录」的任务并补跑。
  早上 9 点启动不会抢跑（那时数据还没发布），晚上到家开机则能把当天漏掉的补上。
- **抓取礼仪**：每个任务开工前做随机延迟，窗口复用 `SYNC_JITTER_SECONDS`（#1400）。
- **扩任务**：想再加一项，在 `app/services/scheduler/specs.py` 的 `_JOB_TEMPLATES` 加一行即可，
  配置项会自动出现在 `--status` 里；**同时**要在 `backend/.env.example` 登记开关
  （守卫 `scripts/guard_scheduler_env_example.py` 断言「每个进每日调度的 job 都有开关」，
  漏写即 CI 红——本段曾因此漏掉 7 个 job，见 #1186），并从 `_NOT_SCHEDULED` 移除
  （若它原先在那张表里；守卫 `guard_job_schedule_coverage.py` 断言两张表覆盖编排器全集）。
- **`asset_snapshot` 已在每日调度里**（23:45，#2132 / D63）：此前它只靠用户进全景页 /
  手动点触发（`sync_logs` 零运行记录），于是「资产走势」缺 19 个工作日
  （真库体检）。它必须晚于当日所有落库类 job（净值 21:30 / 现价 22:15 / 回填 22:35 /
  孤儿挂回 23:30），且不能跨零点（否则 `snapshot_date` 变成次日、标签日错位）；
  休市日照跑（补日历连续性）。口径边界见 `docs/spec/decisions.md` D62 / D63。

### 月度任务

| job | 触发（北京时间） | 内容 |
|-----|-----------------|------|
| `index_catalog` | 每月 1 日 03:30 | **指数名录整体重建**（#3817）：三源（新浪 / 中证 / 国证）+ 万得静态名录（#2217）合并去重，保留人工策展的 `is_core` / `core_rank`。它是「自选添加资产」搜索、指数详情页、基准对比的**引用底座**——名录里没有的指数，搜不到、加不了自选、详情页 404 |
| `fund_history_holdings` | 每月 1 日 03:00 | **历史季报持仓 / 行业配置只补缺期**（#4066 后续）：先查库判定目标池（持仓 ∪ 自选，≤500）里哪些基金缺近 3 年窗口（对齐 `manager_deep_analysis.WINDOW_YEARS`）的历史期次，只对缺期基金补缺失年份（单次 ≤50 只，剩余下月继续）；**只写两张明细表，不写 `funds.equity_position`**；无缺期常态零外部请求。新季度的最新一期由每周 `fund_position` 负责，本 job 与它正交 |

> 为什么准静态也要排期（#3817 实测）：它此前只登记在 `_NOT_SCHEDULED` 的「月度 / 手动」里，
> 结果**从无自动执行**——本地库最后一次成功是 2026-09-12，而万得静态名录 2026-10-16 才合入，
> 三个月无人回填，用户搜「万得全A」零命中、自选加不了。**「登记为月度」不等于「每月会跑」**。
> 整体重建（DELETE + 重建）是有意为之：条目量 ~4.2k，成本可忽略，覆盖式重建才能清掉源端下架的指数；
> 空数据守卫（三源全空即跳过）与 `is_core` 快照回填都在 job 内，见 `index_catalog_job.py`。
> 月度触发日撞周末/节假日会整日跳过（要等 2 个月），故已登记进 `REST_DAY_JOB_NAMES` 休市照跑。

### 配置（`backend/.env`，全部可选）

```ini
SCHEDULER_ENABLED=1                    # 总开关（模板 .env.example 已默认打开）
# SCHEDULER_TIMEZONE=Asia/Shanghai
# SCHEDULER_TEMPERATURE_CRON=0 20 * * *
# SCHEDULER_NAV_CRON=30 21 * * *
# SCHEDULER_PRICE_HISTORY_CRON=30 17 * * *   # 场内日线（股票/ETF/可转债）
# SCHEDULER_INDEX_DAILY_CRON=0 18 * * *      # 指数日线（万得系 + 交易所宽基）
# SCHEDULER_INDEX_CATALOG_CRON=30 3 1 * *     # 指数名录整体重建（每月 1 日）
# SCHEDULER_POSITION_PRICE_CRON=15 22 * * *
# SCHEDULER_ADVISOR_CRON=0 22 * * *
# SCHEDULER_ADVISOR_NAV_CRON=30 22 * * *      # 投顾组合净值序列（详情页走势图）
# SCHEDULER_ASSET_SNAPSHOT_CRON=45 23 * * *  # 资产快照（#2132 / D63）
# SCHEDULER_SKIP_NON_TRADING_DAY=true  # 休市不抓
# SCHEDULER_RUN_ON_START=true          # 启动补跑
# SCHEDULER_STARTUP_DELAY_SECONDS=180
# SCHEDULER_TEMPERATURE_ENABLED=true
# SCHEDULER_NAV_ENABLED=true
# SCHEDULER_POSITION_PRICE_ENABLED=true
# SCHEDULER_ADVISOR_ENABLED=true
# SCHEDULER_ADVISOR_NAV_ENABLED=true
# SCHEDULER_INDEX_CATALOG_ENABLED=true
```

### 不会启动的场景（都是刻意的）

| 场景 | 原因 |
|------|------|
| `SCHEDULER_ENABLED` 未打开 | 显式开关，默认关（模板文件里设为开） |
| pytest 进程 | `tests/conftest.py` 每个用例都调 `create_app()`，否则测试会真的发网络请求 |
| `CI=true` | CI 的更新由 `daily-snapshot` workflow 负责，不该重复 |
| Flask 重载**父**进程 | `flask run --debug` 父子两进程都会执行 `create_app()`；让子进程持有，
才能「改代码重载即生效」（父进程模块永远停在启动那一刻） |

### 排查

```bash
pdm run invoke sched.status     # 或 pdm run scheduler --status（只读）
```

输出包含：开关、时区、各任务 cron 与今日触发时刻、**上次成功时间**、单实例锁是否被占用。
日志检索关键字：`[每日调度]`。

### 出问题去哪看日志（文件日志，#1551）

两套材料互补，缺一不可：

| 材料 | 位置 | 回答的问题 |
|------|------|-----------|
| 任务审计 | `sync_logs` 表（`pdm run invoke sched.status` 里的「上次成功时间」） | **跑没跑过、成没成**（`success` / `failed` / `manual_intervention`） |
| 过程日志 | `backend/logs/fundmate_YYYY-MM-DD.log` | **哪一步炸的**：完整异常栈、HTTP 请求、重试次数与原始错误 |

文件日志由 `app/core/logging_config.py` 统一配置，`app/__init__.py` 调用一次即对
全部入口生效（Flask dev server / `pdm run sync` / `scheduler-daemon` / `invoke grab.*`）。

- **路径**：`backend/logs/fundmate_YYYY-MM-DD.log`（与 CMD 输出**逐字同格式**，不必换算）
- **轮转**：每日 00:00；**保留 7 天**，旧文件自动压成 `.zip`
- **级别**：默认 `DEBUG`（批跑排查要看到 HTTP 状态码与重试细节）
- **排查起手式**：

  ```bash
  grep -n "每日调度" backend/logs/fundmate_2026-09-16.log      # 当天各任务的起止与结论
  grep -n "manual_intervention\|IntegrityError" backend/logs/fundmate_*.log
  ```

- **可调项**（`backend/.env`，默认值即可用）：`LOG_DIR` / `LOG_LEVEL` /
  `LOG_RETENTION_DAYS` / `LOG_ENABLED=0`（关闭）。详见 `.env.example`「文件日志」段。
- **pytest 进程默认不落盘**：否则跑一遍测试就把 DEBUG 噪音写进 `backend/logs/` 并霸占
  7 天保留窗口；需要在测试里验证落盘时显式 `LOG_ENABLED=1`。

> **多进程已知限制**：`dev server` 与 `scheduler-daemon` 若同时运行，两个进程会写同一份
> 日志（单实例锁只保证**调度**不重复，不保证**进程**唯一）。文件名带进程号可以让两者各写
> 各的，但 loguru 的保留策略是按文件名里的时间占位符生成清理 glob 的，多一个占位符就清不掉
> 旧文件——两者只能取一，此处选**保留策略可用**。代价是跨零点轮转存在竞态（最坏情况是某次
> `rename` 失败并打一行错误日志）。
>
> **教训来源（#1550）**：货基净值去重查错表的缺陷从 2026-08-14 起每天让 `fund_nav` 失败一次，
> 而失败现场只存在于 CMD 窗口——窗口一关，证据全无；叠加当时「审计写入跟着一起崩」，
> `sync_logs` 里也查不到任何记录，于是静默了整整一个月。这就是本节的由来。

### 实现位置

- 调度器：`app/services/scheduler/specs.py`（配置 / 进程判定 / 交易日 / 补跑 / 单实例锁）
- 应用接线：`app/main.py` 的 `create_app()` → `start_daily_scheduler(debug=app.debug)`
- 守护进程：`app/tools/scheduler_daemon.py`（`pdm run scheduler-daemon`）
- 文件锁：`app/core/file_lock.py`（从 orchestrator 抽出，供调度器与编排器共用）
- 测试：`tests/services/test_local_daily_scheduler.py`（全离线，替身编排器）

---

## 每日定时调度（#1182 已落地）

资产快照与净值同步由**每日调度器**自动执行，无需用户打开页面。调度与计算解耦：
外部定时器只「喊一声」，`DataSyncOrchestrator` 在部署侧（或 CI runner）跑重活。

### 架构

- **计算层**：`DataSyncOrchestrator.run_all_jobs`（`app/services/sync/orchestrator.py`）
  按依赖顺序跑全部 SyncJob，**末尾**执行 `asset_snapshot` 落账，确保前面的净值/行情已刷新。
- **入口**：`app/tools/scheduler.py`（`pdm run scheduler`），由外部定时器每日调用；
  支持 `pdm run scheduler --job <name>`（单 job）与 `pdm run scheduler --full`（全量）。
- **触发器（外部，依赖外部定时器）**：
  - GitHub Actions：`.github/workflows/daily-snapshot.yml`，
    `cron: '0 17 * * *'`（UTC，＝北京次日凌晨 01:00），另提供 `workflow_dispatch` 手动触发。
  - 备选：SCF 定时器 / 系统 cron 在部署服务器执行 `pdm run scheduler`（详见 workflow 注释）。

> 注意：本通道跑的是**全量增量同步**（含 `asset_snapshot` 资产快照落账）；
> 上节的本机通道跑用户最关心的五项（`temperature` / `fund_nav` / `price_history` /
> `position_price` / `advisor_portfolio`），不含资产快照——资产快照只在 CI 侧做，
> 本机不做落账。（`price_history` 自 #1104 起进本机任务：它是场内「最新价 / 持仓盈亏 /
> 每日收益日历」的数据底座，只靠 CI 一次/天不足以自愈断档。）

### 连接生产库：user 域必须走 pooler（#2460 / #2462）

**根因（实测）**：Supabase 新项目的**直连**端点 `db.<ref>.supabase.co:5432` **只给 IPv6**
（CI 日志里解析出 `2406:da18:…`），而 **GitHub Actions runner 没有 IPv6 出口**，
libpq 直接报 `Network is unreachable`。于是即便 market 域（Turso）已修好，
调度仍在 user 域连接这一步整轮失败——#1490 那张告警卡因此挂了 58 天。

**修法**：换 pooler（Supavisor）端点（IPv4，有 A 记录），它**沿用同一份 DB 密码**，
用户名改 `postgres.<ref>`。故只需给出端点，由代码就地改写连接串：

```bash
# backend/.env（或 CI 的 env）
SUPABASE_POOLER_HOST=aws-1-ap-southeast-1.pooler.supabase.com
# 可选，默认 5432（session 模式；语义最接近直连）
# SUPABASE_POOLER_PORT=6543
```

实现：`app/core/db_factory.py::rewrite_supabase_direct_to_pooler()`，
在 `DatabaseConfig.for_user()` 里调用——**它是 user 域 URL 的唯一入口**，
故 engine 与 `[DB诊断]` 两条路都拿到改写后的 URL。未配 `SUPABASE_POOLER_HOST`
时**零行为变化**（本机有 IPv6 时直连照旧可用）；已经是 pooler 串时幂等不动。

**端口选 5432（session）而非 6543（transaction）**：本仓是一次性批处理、短事务，
且全仓 grep 无 `LISTEN` / `pg_advisory_*` / 临时表，session 模式少一层「每条语句可能
换后端连接」的语义差异。需要压连接数时用 `SUPABASE_POOLER_PORT=6543` 覆盖。

**定位端点的坑（#2462 卡面结论作废的原因）**：pooler 域名有 `aws-0-<region>` 与
`aws-1-<region>` **两套前缀**。本项目实测端点是 **`aws-1-`** 那一套；
只试 `aws-0-` 会一律得到 `FATAL: tenant/user postgres.<ref> not found`，
看起来像「该租户在 pooler 里查不到 / 项目被暂停」，其实只是前缀不对。

区分「租户不在该 region」与「租户在、仅密码错」不需要真密码——Supavisor 在鉴权**之前**
先校验租户，故用**故意错误的**密码连一次即可（`password authentication failed` = 租户存在，
`tenant/user ... not found` = 不在该 region）。2026-10-22 对 12 个候选端点的实测结论：
只有 `aws-1-ap-southeast-1`（新加坡）返回前者，5432 / 6543 两个端口都如此。

**验证方式**：`gh workflow run daily-snapshot.yml` 后看日志里
`[DB诊断] user 域 连接 OK`；若仍失败，诊断行会直接说明「只有 IPv6 记录」并给出两条出路
（配 `SUPABASE_POOLER_HOST`，或把调度挪到有 IPv6 的机器）。

### 每日更新的信息

- [x] 基金最新净值（`fund_nav` job，增量同步最近 N 天）
- [x] **场内日线**（`price_history` job，#1104）：股票 / ETF / 可转债每日 OHLC 落
      `price_history`（`close` 未复权、`adj_close` 前复权），增量按缺口回补
- [x] **持仓现价回写**（`position_price` job，#1104）：把已确认净值（场外）与最近交易日
      收盘价（场内）写进 `positions.current_price`，这是「持仓盈亏非零」的前提；只读库内数据，不联网
- [x] 基金组合配置 / 类型 / 经理等元数据（`fund_list` / `fund_detail_enrich` / `fund_type` / `fund_manager`）
- [x] 每日账户更新（盈利情况）：`asset_snapshot` job 落 `asset_snapshots` 表
      （家庭/账户两级，含货基每日收益 `money_fund_income_cents`，#863 P1-5）
- [x] 投顾组合持仓 / 调仓快照（`advisor_portfolio` job，且慢 + 天天全量在售组合）：
      持仓按 `(组合, 快照日)` 覆盖式更新；且慢**官方 GraphQL 调仓**（`source='qieman_official'`）
      优先，取不到或计划型组合（官方返回空）才由相邻两次快照对比推导
      （`_derive_adjust_from_snapshots`，`source='qieman'`）——故每天留一份快照仍是
      **计划型组合**调仓历史的唯一来源

### 季度更新（规划中）

- [ ] 持仓信息
- [ ] 打分信息

### 可观测性

- 单 job 失败不中断整体（`Orchestrator._execute_job` 捕获并继续下一个 job）。
- 每个 job 结果写入 `SyncLog`（`Orchestrator._save_sync_log`），可在库内追溯。
- 未捕获异常以退出码 1 结束进程 → workflow 标红，可接 Actions 失败通知。

### 幂等

- `asset_snapshot` 复用 `summary_service.write_asset_snapshot`（幂等 upsert）；
  `fund_nav` 写入前按 `(fund_code, date)` 去重。同一天重复执行不产生重复快照。
