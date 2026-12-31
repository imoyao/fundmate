# -*- coding: utf-8 -*-
# app/services/daily_scheduler.py
"""本机常驻的「每日数据抓取」调度器（进程内 APScheduler，#1467）。

为什么需要它
    `app/tools/scheduler.py` 是**外部触发**入口：由 CI schedule / 系统 cron 每天喊一次
    `pdm run scheduler`。本机没有常驻定时器时它根本不会自己跑——实测 CI 的
    daily-snapshot 因 secrets 缺失连续 7 天全红（见 `docs/spec/data-refresh-inventory.md`
    §5），本地库因此净值止于 2026-08-14、温度止于 2026-08-02。本模块补上「本机常驻」
    这一环：随 Flask 应用（或独立守护进程）启动，进程内按 cron 触发，不依赖任何外部定时器。

职责边界
    只做**调度**。真正的抓取与落库仍全部走 `DataSyncOrchestrator`，本模块不实现任何
    业务逻辑，也不自己解析「该抓哪些代码」——目标池由 `orchestrator.resolve_targets()`
    统一给出（持仓 + 自选），与外部触发路径完全同源。

硬约束（每条都有事故来源，勿删）
    1. **单实例**：只有拿到 `data/daily_scheduler.lock` 的进程才启动调度。`flask run --debug`
       下**重载父进程与子进程都会执行 create_app()**，没有锁就会各跑一份 → 同一天抓两遍。
       锁在进程退出时由内核释放（见 `app/core/file_lock.py`）。
    2. **不在测试 / CI 进程里启动**：`tests/conftest.py` 的 `app` fixture 每个测试都会调
       `create_app()`，无脑启动会在测试里拉起后台线程与真实网络请求。
    3. **重依赖延迟导入**：应用启动路径不得连带加载 akshare / orchestrator / pandas ——
       编排器只在任务真正触发时才构造（`_build_orchestrator`）。
    4. **不阻塞、不失败**：APScheduler 跑在后台线程；启动补跑也带延迟；任何启动异常都只
       记日志，绝不让「数据更新」这个增强项把应用启动搞挂。

触发时刻（北京时间，均可用环境变量覆盖，见 backend/.env.example）
    - `temperature`   20:00 —— 温度源（集思录中位 PB / 韭圈儿 / 行业拥挤度）盘后即出。
    - `fund_nav`      21:30 —— 场外基金净值通常 19:00~24:00 陆续公布，21:30 可覆盖大头；
      当晚漏掉的由次日增量的「上次成功日 − 1 天」窗口自动补齐（见 `FundNavSyncJob`）。
    - `fund_valuation_snapshot` 15:15 / 19:15 / 21:15（工作日，#2141）——
      收盘估值定格三时点，供收益日历「今日预估」回退；源端净值公布后即
      清空估值（GSZ），晚于净值落库的时点无意义。
    - `fund_valuation_reconcile` 08:30 / 22:30（#2142）——官方净值到位后翻 confirmed
      并记录偏差。晚 22:30 对照当晚 21:30 fund_nav 落库的昨日净值（T-1 硬护栏下
      day-D 官方最早 D+1 21:30 才入库）；晨 08:30 兜底（休市日 catch-up、源延迟恢复）。
      进 REST_DAY_JOB_NAMES：周末 fund_nav 补昨日净值后，周六晨间即可对照周五预估。
    - `position_price` 22:15 —— 把已确认净值回写 `positions.current_price`（#1104）。
      **必须晚于 `fund_nav`**：它读的就是后者刚落库的净值；早了会写入昨天的口径。
    - `asset_snapshot` 23:45 —— 家庭/账户当日资产快照落账（#2132 / D63）。
      **必须晚于当日所有落库类 job**（净值 21:30 / 现价 22:15 / 回填 22:35 /
      孤儿挂回 23:30），且**不能跨零点**（否则 `snapshot_date` 变成次日，标签日错位）。
      休市日照跑（`REST_DAY_JOB_NAMES`）：它的用途是**日历连续**的当日账面值。

用法
    - 应用内：`.env` 里置 `SCHEDULER_ENABLED=1`，`create_app()` 自动启动（默认路径）。
    - 独立守护：`pdm run scheduler-daemon`（后端不跑也想更新数据时用）。
    - 查看状态：`pdm run scheduler --status`（只读，不动数据）。
"""

import atexit
import os
import sys
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from loguru import logger

# 必须先导入全部域模型再做任何 DB 操作：否则跨域外键（如 ledgers.portfolio_id →
# portfolios.id）解析失败并抛 NoReferencedTableError —— #1182 的 `pdm run scheduler`
# 曾因此在启动时直接崩掉。本模块会被**不经 Flask 应用工厂**的脚本入口
# （app/tools/scheduler_daemon.py）直接 import，不能指望「蓝图顺带导入所有模型」，
# 故在此集中声明。约定与 tests/conftest.py、app/tools/scheduler.py 一致。
import app.domains.assets.models  # noqa: F401
import app.domains.families.models  # noqa: F401
import app.domains.funds.models  # noqa: F401
import app.domains.indices.models  # noqa: F401
import app.domains.ledgers.models  # noqa: F401
import app.domains.market.models  # noqa: F401
import app.domains.portfolios.models  # noqa: F401
import app.domains.positions.models  # noqa: F401
import app.domains.price_history.models  # noqa: F401
import app.domains.securities.models  # noqa: F401
import app.domains.strategy.models  # noqa: F401
import app.domains.summary.models  # noqa: F401
import app.domains.transactions.models  # noqa: F401
import app.domains.users.models  # noqa: F401
import app.domains.watchlist.models  # noqa: F401
from app.core.database import get_db
from app.core.file_lock import acquire_lock, release_lock
from app.core.jitter import apply_jitter, random_gap, resolve_jitter_seconds
from app.core.time_utils import today_shanghai
from app.core.trading_calendar import calendar_coverage, calendar_covers, is_trading_day
from app.models.sync_log import SyncLog
from app.services.scheduler.local_checks import LocalCheckSpec, build_checks, describe_checks, register_checks

# ── 环境变量名（集中在此，便于 .env.example 与文档对齐） ──────────────────

ENV_ENABLED = 'SCHEDULER_ENABLED'
ENV_TIMEZONE = 'SCHEDULER_TIMEZONE'
ENV_SKIP_NON_TRADING_DAY = 'SCHEDULER_SKIP_NON_TRADING_DAY'
ENV_RUN_ON_START = 'SCHEDULER_RUN_ON_START'
ENV_STARTUP_DELAY = 'SCHEDULER_STARTUP_DELAY_SECONDS'
ENV_TEMPERATURE_ENABLED = 'SCHEDULER_TEMPERATURE_ENABLED'
ENV_TEMPERATURE_CRON = 'SCHEDULER_TEMPERATURE_CRON'
ENV_NAV_ENABLED = 'SCHEDULER_NAV_ENABLED'
ENV_NAV_CRON = 'SCHEDULER_NAV_CRON'
ENV_PRICE_HISTORY_ENABLED = 'SCHEDULER_PRICE_HISTORY_ENABLED'
ENV_PRICE_HISTORY_CRON = 'SCHEDULER_PRICE_HISTORY_CRON'
ENV_HK_SECURITY_ENABLED = 'SCHEDULER_HK_SECURITY_ENABLED'
ENV_HK_SECURITY_CRON = 'SCHEDULER_HK_SECURITY_CRON'
ENV_POSITION_PRICE_ENABLED = 'SCHEDULER_POSITION_PRICE_ENABLED'
ENV_POSITION_PRICE_CRON = 'SCHEDULER_POSITION_PRICE_CRON'
ENV_INDEX_DAILY_ENABLED = 'SCHEDULER_INDEX_DAILY_ENABLED'
ENV_INDEX_DAILY_CRON = 'SCHEDULER_INDEX_DAILY_CRON'
# 万得系指数档案（发布机构/基期/基点/成份数）：补详情页「发布日期/样本数」空壳。
ENV_INDEX_WIND_PROFILE_ENABLED = 'SCHEDULER_INDEX_WIND_PROFILE_ENABLED'
ENV_INDEX_WIND_PROFILE_CRON = 'SCHEDULER_INDEX_WIND_PROFILE_CRON'
# 指数名录（#3817）：此前只登记在 _NOT_SCHEDULED（「月度 / 手动」），实际从无自动执行——
# 实测本地库停在 2026-09-12，而万得静态名录 #2217 于 2026-10-16 合入，三个月无人回填，
# 「搜不到万得指数」由此而来。准静态不等于可以不跑，故给月度 cron 真正排期。
ENV_INDEX_CATALOG_ENABLED = 'SCHEDULER_INDEX_CATALOG_ENABLED'
ENV_INDEX_CATALOG_CRON = 'SCHEDULER_INDEX_CATALOG_CRON'
ENV_ADVISOR_ENABLED = 'SCHEDULER_ADVISOR_ENABLED'
ENV_ADVISOR_CRON = 'SCHEDULER_ADVISOR_CRON'
ENV_ADVISOR_NAV_ENABLED = 'SCHEDULER_ADVISOR_NAV_ENABLED'
ENV_ADVISOR_NAV_CRON = 'SCHEDULER_ADVISOR_NAV_CRON'
ENV_FUND_HOLDING_ENABLED = 'SCHEDULER_FUND_HOLDING_ENABLED'
ENV_FUND_HOLDING_CRON = 'SCHEDULER_FUND_HOLDING_CRON'
ENV_FUND_HISTORY_HOLDINGS_ENABLED = 'SCHEDULER_FUND_HISTORY_HOLDINGS_ENABLED'
ENV_FUND_HISTORY_HOLDINGS_CRON = 'SCHEDULER_FUND_HISTORY_HOLDINGS_CRON'
ENV_FUND_STYLE_ENABLED = 'SCHEDULER_FUND_STYLE_ENABLED'
ENV_FUND_STYLE_CRON = 'SCHEDULER_FUND_STYLE_CRON'
ENV_INDUSTRY_PBROE_ENABLED = 'SCHEDULER_INDUSTRY_PBROE_ENABLED'
ENV_INDUSTRY_PBROE_CRON = 'SCHEDULER_INDUSTRY_PBROE_CRON'
# --- #1934：以下四个 job 早已注册进编排器与全量执行计划，却从未进本机每日调度 ---
ENV_INDEX_VALUATION_ENABLED = 'SCHEDULER_INDEX_VALUATION_ENABLED'
ENV_INDEX_VALUATION_CRON = 'SCHEDULER_INDEX_VALUATION_CRON'
# #4035：个股估值快照（Wind 股票域，active 持仓 ∪ 自选 A 股）
ENV_STOCK_VALUATION_ENABLED = 'SCHEDULER_STOCK_VALUATION_ENABLED'
ENV_STOCK_VALUATION_CRON = 'SCHEDULER_STOCK_VALUATION_CRON'
ENV_CONVERTIBLE_BOND_ENABLED = 'SCHEDULER_CONVERTIBLE_BOND_ENABLED'
ENV_CONVERTIBLE_BOND_CRON = 'SCHEDULER_CONVERTIBLE_BOND_CRON'
ENV_MARKET_ASSET_DAILY_ENABLED = 'SCHEDULER_MARKET_ASSET_DAILY_ENABLED'
ENV_MARKET_ASSET_DAILY_CRON = 'SCHEDULER_MARKET_ASSET_DAILY_CRON'
ENV_DIVIDEND_SPLIT_ENABLED = 'SCHEDULER_DIVIDEND_SPLIT_ENABLED'
ENV_DIVIDEND_SPLIT_CRON = 'SCHEDULER_DIVIDEND_SPLIT_CRON'
ENV_ORPHAN_BACKFILL_ENABLED = 'SCHEDULER_ORPHAN_BACKFILL_ENABLED'
ENV_ORPHAN_BACKFILL_CRON = 'SCHEDULER_ORPHAN_BACKFILL_CRON'
# #3716：基金经理画像数据季度回填。三项此前都注册在编排器、登记为「季度/手动」
# 却从未真正排期（真库实测 managers 4309 行仅 14 行有规模/任期）。现将它们纳入
# 季度 cron，避免再次出现「看起来做了、数据却永不自动更新」。
ENV_FUND_MANAGER_ENABLED = 'SCHEDULER_FUND_MANAGER_ENABLED'
ENV_FUND_MANAGER_CRON = 'SCHEDULER_FUND_MANAGER_CRON'
ENV_FUND_SCALE_ENABLED = 'SCHEDULER_FUND_SCALE_ENABLED'
ENV_FUND_SCALE_CRON = 'SCHEDULER_FUND_SCALE_CRON'
ENV_MANAGER_TENURE_ENABLED = 'SCHEDULER_MANAGER_TENURE_ENABLED'
ENV_MANAGER_TENURE_CRON = 'SCHEDULER_MANAGER_TENURE_CRON'
ENV_FUND_SCALE_HISTORY_ENABLED = 'SCHEDULER_FUND_SCALE_HISTORY_ENABLED'
ENV_FUND_SCALE_HISTORY_CRON = 'SCHEDULER_FUND_SCALE_HISTORY_CRON'
ENV_VALUATION_ENABLED = 'SCHEDULER_VALUATION_ENABLED'
ENV_VALUATION_CRON = 'SCHEDULER_VALUATION_CRON'
# --- B2（agent MCP 工具桥）：MCP 工具采样目录刷新。**不是**编排器 SyncJob（无目标池、
# 无 SyncLog 审计——它的产出是 mcp_provider_tools 表，verify/CLI 同表同口径），只是挂在
# 同一调度器上的轻量 cron（每天 4 次上游 tools/list）。休市日照跑：目录与行情无关。
ENV_MCP_CATALOG_ENABLED = 'SCHEDULER_MCP_CATALOG_ENABLED'
ENV_MCP_CATALOG_CRON = 'SCHEDULER_MCP_CATALOG_CRON'
DEFAULT_MCP_CATALOG_CRON = '40 8 * * *'
ENV_VALUATION_RECONCILE_ENABLED = 'SCHEDULER_VALUATION_RECONCILE_ENABLED'
ENV_VALUATION_RECONCILE_CRON = 'SCHEDULER_VALUATION_RECONCILE_CRON'
ENV_NAV_BACKFILL_ENABLED = 'SCHEDULER_NAV_BACKFILL_ENABLED'
ENV_NAV_BACKFILL_CRON = 'SCHEDULER_NAV_BACKFILL_CRON'
# #2132 / D63：资产快照（`asset_snapshots`）纳回本机每日调度。
# 此前 D21 把它排除在外（"按用户手动触发"），实测结果是快照**只能靠用户行为产生**
# （`sync_logs` 里零运行记录），于是「资产走势」= 用户哪天打开过那个页面。
ENV_ASSET_SNAPSHOT_ENABLED = 'SCHEDULER_ASSET_SNAPSHOT_ENABLED'
ENV_ASSET_SNAPSHOT_CRON = 'SCHEDULER_ASSET_SNAPSHOT_CRON'
# #875：定期复盘报告（周/月/季/年）生成。纯本地计算、零外部请求，但要**晚于净值落库**
# （fund_nav 21:30）才判「最后交易日净值已就绪」；就绪判定在 job 内，cron 只负责触发检查。
ENV_PERIODIC_REVIEW_ENABLED = 'SCHEDULER_PERIODIC_REVIEW_ENABLED'
ENV_PERIODIC_REVIEW_CRON = 'SCHEDULER_PERIODIC_REVIEW_CRON'
# #2225 P1：策略状态跃迁预警。纯本地计算（读当日已落库净值 + 持仓），零外部请求；
# 时点是硬约束——必须晚于净值 21:30 / 现价 22:15 / 回填 22:35，且排在资产快照 23:45
# 之前（它只读净值、不改账面值）。家庭数上限由 job 自己读
# `SCHEDULER_SIGNAL_ALERT_MAX_FAMILIES`（默认 2000），与 cron 注册无关。
ENV_SIGNAL_ALERT_ENABLED = 'SCHEDULER_SIGNAL_ALERT_ENABLED'
ENV_SIGNAL_ALERT_CRON = 'SCHEDULER_SIGNAL_ALERT_CRON'
# 国家队信号订阅（fundfof T+1 外部源）：数据收盘后生成，次日早间扫最稳妥（错开夜间
# 净值/快照梯队）；源不可达时 job 内静默跳过。家庭上限由 job 读
# `SCHEDULER_NT_SIGNAL_MAX_FAMILIES`，与 cron 注册无关。
ENV_NT_SIGNAL_ENABLED = 'SCHEDULER_NT_SIGNAL_ENABLED'
ENV_NT_SIGNAL_CRON = 'SCHEDULER_NT_SIGNAL_CRON'
# 自选提醒扫描（源 CNB #1684）：纯本地（读库内行情与规则）写站内通知，零外部请求；
# 必须晚于当日行情落库（净值 21:30 / 现价 22:15）——它判断的就是「按今天这份价」。
# 家庭数上限由 job 自己读 `SCHEDULER_WATCHLIST_ALERT_MAX_FAMILIES`（默认 2000）。
ENV_WATCHLIST_ALERT_ENABLED = 'SCHEDULER_WATCHLIST_ALERT_ENABLED'
ENV_WATCHLIST_ALERT_CRON = 'SCHEDULER_WATCHLIST_ALERT_CRON'
# 基金池优选榜单（探市页）：第三方 13 榜整体拉取，一次 HTTP、不逐标的、不吃目标池。
# 外部源自身可一键关停（FUND_LEADERBOARD_ENABLED）；这里是调度层开关。
ENV_FUND_LEADERBOARD_ENABLED = 'SCHEDULER_FUND_LEADERBOARD_ENABLED'
ENV_FUND_LEADERBOARD_CRON = 'SCHEDULER_FUND_LEADERBOARD_CRON'
# #3718：黑马候选池预计算（季度，逐人打 fundfof 任期接口）。外部源自身的
# `BLACKHORSE_FUNDOF_ENABLED` 可一键停；这里是调度层开关。
ENV_BLACKHORSE_CANDIDATE_ENABLED = 'SCHEDULER_BLACKHORSE_CANDIDATE_ENABLED'
ENV_BLACKHORSE_CANDIDATE_CRON = 'SCHEDULER_BLACKHORSE_CANDIDATE_CRON'
# 2026-12-18 第一批 ETF 数据连接器批量入库。target_kind=None：目标池由 job 自策展
# （华泰 500/日、易方达 500/日，限量绝不扫全市场），不吃用户持仓/自选池。
ENV_ETF_PCF_DAILY_ENABLED = 'SCHEDULER_ETF_PCF_DAILY_ENABLED'
ENV_ETF_PCF_DAILY_CRON = 'SCHEDULER_ETF_PCF_DAILY_CRON'
ENV_INDEX_EARNING_FORECAST_ENABLED = 'SCHEDULER_INDEX_EARNING_FORECAST_ENABLED'
ENV_INDEX_EARNING_FORECAST_CRON = 'SCHEDULER_INDEX_EARNING_FORECAST_CRON'
ENV_FUND_RISK_EXT_ENABLED = 'SCHEDULER_FUND_RISK_EXT_ENABLED'
ENV_FUND_RISK_EXT_CRON = 'SCHEDULER_FUND_RISK_EXT_CRON'
ENV_CAPITAL_FLOW_DAILY_ENABLED = 'SCHEDULER_CAPITAL_FLOW_DAILY_ENABLED'
ENV_CAPITAL_FLOW_DAILY_CRON = 'SCHEDULER_CAPITAL_FLOW_DAILY_CRON'
ENV_ETF_INDEX_VALUATION_ENABLED = 'SCHEDULER_ETF_INDEX_VALUATION_ENABLED'
ENV_ETF_INDEX_VALUATION_CRON = 'SCHEDULER_ETF_INDEX_VALUATION_CRON'
ENV_FUND_DIVIDEND_ENABLED = 'SCHEDULER_FUND_DIVIDEND_ENABLED'
ENV_FUND_DIVIDEND_CRON = 'SCHEDULER_FUND_DIVIDEND_CRON'
# 2026-12-27 经理评分批量预取（华泰系统 Key，月度滚动；每日 ≤400 次，整把 Key 500/日共享台账）
ENV_MANAGER_SCORE_PREFETCH_ENABLED = 'SCHEDULER_MANAGER_SCORE_PREFETCH_ENABLED'
ENV_MANAGER_SCORE_PREFETCH_CRON = 'SCHEDULER_MANAGER_SCORE_PREFETCH_CRON'
# 2026-12-27 经理深度报告热集周重算 + 离线预生成（#4150）
ENV_MANAGER_REPORT_HOTSET_ENABLED = 'SCHEDULER_MANAGER_REPORT_HOTSET_ENABLED'
ENV_MANAGER_REPORT_HOTSET_CRON = 'SCHEDULER_MANAGER_REPORT_HOTSET_CRON'

DEFAULT_TIMEZONE = 'Asia/Shanghai'
# 温度计：集思录中位 PB / 韭圈儿 / 行业拥挤度盘后即出
DEFAULT_TEMPERATURE_CRON = '0 20 * * *'
# 基金净值：场外净值 19:00~24:00 陆续公布
DEFAULT_NAV_CRON = '30 21 * * *'
# 收盘估值定格（#2141）：工作日 15:15 / 19:15 / 21:15 三时点捕捉
# 收盘估值快照（源端净值公布后即清空 GSZ，错过即无意义）。
# 时点错开现有 17:10 / 17:30 / 18:00 / 18:20 / 20:00 / 21:00 /
# 21:30 / 21:45 / 22:00 / 22:15。
# ⚠️ 星期必须写 `mon-fri` 而不是数字：APScheduler 的 `day_of_week`
# 是 **0 = 周一**，与 crontab 的 0 = 周日相反——实测 `* * 1-5`
# 排出来的是周二~周六；`mon-fri` 是单条 cron 表达「工作日」
# 的唯一正确写法。
DEFAULT_VALUATION_CRON = '15 15,19,21 * * mon-fri'
# 预估→正式对照（#2142）：fund_nav 有 T-1 硬护栏（#824，丢弃 date >= today），
# day-D 官方净值最早 D+1 21:30 落库 ⇒ 对照排在其后：晚 22:30 对照当晚净值，
# 晨 08:30 兜底（休市日 catch-up、源延迟恢复）。零外部请求的纯 DB job。
DEFAULT_VALUATION_RECONCILE_CRON = '30 8,22 * * *'
# 净值缺失流水回填（pending_nav → 官方净值重算份额/成本）：与对照同吃 T-1 落库
# 节奏（#824，day-D 官方净值最早 D+1 21:30 落库），排在对照之后 5 分钟；
# 晨 08:35 兜底（休市日 catch-up、源延迟恢复）。纯 DB 零外部请求。
DEFAULT_NAV_BACKFILL_CRON = '35 8,22 * * *'
# 资产快照落账（#2132 / D63）：纯本地计算、零外部请求，但**时刻是硬约束**——
# 它要拍的是「当日收盘后的账面值」，所以必须晚于所有会改动账面值的 job：
#   fund_nav 21:30（当日净值）→ position_price 22:15（现价回写）→
#   nav_backfill 22:35（pending_nav 重算）→ orphan_backfill 23:30（孤儿流水挂回，
#   影响类现金与总资产）。
# 又**不能晚于 24:00**：跨零点落库会让 `snapshot_date` 变成次日，标签日与
# 「当刻状态」错位（那正是 D62 禁止的「标签非时点」）。
# 故取 23:45——排在当日最后一个落库类 job 之后，且不跨日。
DEFAULT_ASSET_SNAPSHOT_CRON = '45 23 * * *'
# 定期复盘报告（#875）：纯本地计算，但「就绪判定」要看最后交易日净值是否已落库
# （fund_nav 21:30），故排在净值落库之后 15 分钟。job 内幂等（已生成的期间跳过），
# 每日触发一次检查即可——周期结束（周末/月末/季末/年末）的那几天自然会命中就绪。
DEFAULT_PERIODIC_REVIEW_CRON = '45 21 * * *'
# 策略状态跃迁预警（#2225 P1）：**必须晚于当日所有净值类 job**（净值 21:30 / 现价 22:15 /
# 回填 22:35）——它判定的就是「按今天这份净值，某只标的是否跨进了减仓/离场区间」；
# 早了会用到昨天的净值（`as_of` 停在 T-1，跃迁要等到次日才提醒）。
# 又**必须早于资产快照 23:45**：快照锁「当日最终账面值」，而本 job 只读净值、不改账面值，
# 插在它前面既不影响口径，也不会让两条 job 抢同一个 DB 会话。
DEFAULT_SIGNAL_ALERT_CRON = '45 22 * * *'
# 国家队信号订阅：fundfof dashboard 为 T+1（收盘后生成），次日早间扫一次即可捕捉
# 新异动；排在晨间类 job 之间，错开净值梯队。零写账面值，只读订阅表 + 写通知。
DEFAULT_NT_SIGNAL_CRON = '50 8 * * *'
# 自选提醒扫描（到价 / 单日跌幅 / 回撤）：**必须晚于净值与现价落库**
# （fund_nav 21:30 → position_price 22:15），否则判的是昨天的价；又**早于资产快照 23:45**。
# 取 22:20，错开现有梯队（22:00 / 22:15 / 22:30 / 22:35 / 22:45）。
DEFAULT_WATCHLIST_ALERT_CRON = '20 22 * * *'
# 基金池优选榜单：源端为日更第三方榜单，晚间净值陆续落库后抓一次（21:50，错开 21:30
# fund_nav 与 22:00 投顾组合）；不逐标的，单次请求换全部 13 榜。休市日照跑——榜单本身
# 周末也可能更新，stale 交给读侧按 as_of 判断。
DEFAULT_FUND_LEADERBOARD_CRON = '50 21 * * *'
# 场内日线（#1104）：A 股 15:00 收盘，日线数据盘后发布（ETF 两源当日 K 线常要次日才齐，
# 由缺口回补在下一次运行时补齐）。**必须早于持仓现价回写**——后者读的就是这里落库的收盘价。
DEFAULT_PRICE_HISTORY_CRON = '30 17 * * *'
# 港股名录补录（纯本地零请求）：必须早于 price_history 17:30 —— price_history 按
# securities.symbol 查映射，港股没有名录记录就被静默跳过。17:00 跑，缺口当天即补。
DEFAULT_HK_SECURITY_CRON = '0 17 * * *'
# 持仓现价回写（#1104）：净值走 daily_worth、场内走 price_history，故**必须晚于两者**。
# 与投顾组合（22:00）错开 15 分钟，避免两个 job 同时抢同一个 DB 会话与磁盘。
DEFAULT_POSITION_PRICE_CRON = '15 22 * * *'
# 指数日线（#275 / #861）：本机调度原先**不含**本任务，index_daily 只在 CI / 手工
# `grab.*` 时更新——实测数据停在 2026-09-08（陈旧 23 天）。
# A 股 15:00 收盘、腾讯日线盘后即出，排在 17:30 场内日线之后、20:00 温度计之前：
# 与两者都无依赖关系，只是错开 DB 会话与外部请求窗口（同一出口同时打两路易成突发指纹）。
DEFAULT_INDEX_DAILY_CRON = '0 18 * * *'
# 万得系指数档案：**每月一次，不进每日**。发布机构/基期/基点几乎不变，成份数按季度
# 调样，日更等于每天打 18 次 Wind MCP 换同一批数据（额度是真实成本）。排在指数名录
# （每月 1 日 03:30）之后 5 分钟：名录重建新增/下架的万得码，下一次档案补取即覆盖。
# 月度触发日撞周末/节假日照跑（与 index_catalog 同口径，见 REST_DAY_JOB_NAMES）。
DEFAULT_INDEX_WIND_PROFILE_CRON = '35 3 1 * *'
# 指数名录（#3817）：**每月一次，不进每日**。名录是三源（新浪 / 中证 / 国证）+ 万得静态行
# 的整体重建，条目日变更量极小（新发指数按周/月出），每日跑等于每天打三次上游换同一批数据；
# 但「准静态」不等于「不用跑」——它此前只登记在 _NOT_SCHEDULED，结果三个月无人执行，
# 万得系 18 条静态名录（#2217）始终没进库，用户搜「万得全A」零命中。
# 选每月 1 日 03:30：与其它月度 job（基金风格箱 2 日 22:30 / 经理 1、4、7、10 月 02:05）错开，
# 且排在当日行情类 job 之前——名录是它们的引用基础。
DEFAULT_INDEX_CATALOG_CRON = '30 3 1 * *'
# 投顾组合：排在净值之后——且慢调仓快照带当日净值占比，且调仓多发生在盘后，
# 排在净值前会用到前一日口径。且慢官方调仓（`/alfa/v1/graphql`）由本 job 一并抓，
# 快照推导只作为计划型组合（`LONG_WIN` 等）的降级路径。
DEFAULT_ADVISOR_CRON = '0 22 * * *'
# 投顾组合净值序列：排在投顾快照之后（22:30）。两者都用且慢 MCP，错开半小时既避开
# 同一时段的会话/限流窗口，也保证序列里已包含当日净值（组合净值 T+1 发布，
# 若当日尚未发布，本 job 拉到的是上一交易日，属正常）。
DEFAULT_ADVISOR_NAV_CRON = '30 22 * * *'
# 基金持仓明细 + 行业配置（#870）：**每周一次，不进每日**。
# 持仓是季报数据，日变更量恒为 0——每日跑 133 只 × 2 次请求纯属浪费外部请求，
# 还叠加东财限流风险（#1403 的原始形态）。选周一 23:00：排在净值（21:30）与投顾
# （22:00）、持仓现价（22:15）之后，避开同一时段抢 DB 会话。
# ⚠️ 星期必须写 `mon` 而不是数字：APScheduler 的 `day_of_week` 是 **0 = 周一**，
# 与 crontab 的 0 = 周日**相反**——实测写 `* * 1` 排出来的是周二。
DEFAULT_FUND_HOLDING_CRON = '0 23 * * mon'
# #4066 后续：历史季报持仓 / 行业配置「只补缺期」低频任务，**每月 1 日 03:00**。
# 新季度的最新一期已由每周 fund_position 自动滚入；本 job 只补目标池里缺历史期次的基金
# （先查库判定缺期，无缺期零外部请求；只写两张明细表、不写 funds.equity_position）。
# 月度触发日撞周末/节假日需照跑（否则要等 2 个月），故登记 REST_DAY_JOB_NAMES。
DEFAULT_FUND_HISTORY_HOLDINGS_CRON = '0 3 1 * *'
# 基金风格箱（#2478）：**每月一次，不进每日**。
# 上游（韭圈儿 get-style-history）按月更新：月末点 + 当月最新点，日变更量为 0，
# 每日跑纯属浪费（同 fund_position 的季报逻辑，只是频率换成月）。
# 选每月 2 日 22:30：确保当月首个时点（上游约月中刷新）已被覆盖，且错开
# 22:00 advisor / 22:15 position_price 的窗口。job 内按复合键去重做增量，
# 漏跑的日子下次全量去重自愈（但断档时点永久缺失，见 job docstring）。
DEFAULT_FUND_STYLE_CRON = '30 22 2 * *'

# --- #1934：四个「已注册却从未被调度」的 job 的默认 cron ---
#
# 为什么现在才排期：它们都在编排器与全量执行计划里，却不在本机调度清单，
# 于是「看起来做了」但真库从未执行过（#1397 / #1400 / #1460 / #1179 的实证）。
# 时点全部**错开**现有 7 项（17:30 price_history / 18:00 index_daily / 20:00
# temperature / 21:30 fund_nav / 22:00 advisor / 22:15 position_price / 周一23:00
# fund_position），避免同时抢 DB 会话与上游限流。
#
# 17:10 探市快照：场内收盘后（15:00）尽早落库，让 overview 读库优先生效；
# 不联网（NullAdapter，只读已落库的指数/基金数据），无请求风暴风险。
DEFAULT_MARKET_ASSET_DAILY_CRON = '10 17 * * *'
# 18:40 行业 PB-ROE（#2481）：韭圈儿上游随收盘更新（ROE 为 TTM、PB 随价），
# 排在 index_valuation(18:20) 之后、temperature(20:00) 之前，错开同时段；
# 探市行业比较读库即回，上游侧只此一次请求/天。
DEFAULT_INDUSTRY_PBROE_CRON = '40 18 * * *'
# 18:20 指数估值：中证官方收盘后约 1 小时下发，排在 index_daily(18:00) 之后
# 拉当日日线，再取同日估值，避免拿到「昨日日线 + 今日估值」的错配口径。
DEFAULT_INDEX_VALUATION_CRON = '20 18 * * *'
DEFAULT_STOCK_VALUATION_CRON = '45 18 * * mon-fri'  # Wind 问句较慢（23 只约 53s），收盘后工作日跑
# ETF 数据连接器（工作日收盘后；分红是公告数据、周频足够）
DEFAULT_ETF_PCF_DAILY_CRON = '30 16 * * mon-fri'
DEFAULT_INDEX_EARNING_FORECAST_CRON = '0 18 * * sun'  # 周频，预测值不天天变
DEFAULT_FUND_RISK_EXT_CRON = '0 18 * * mon-fri'
DEFAULT_CAPITAL_FLOW_DAILY_CRON = '0 20 * * mon-fri'
DEFAULT_ETF_INDEX_VALUATION_CRON = '0 17 * * mon-fri'
DEFAULT_FUND_DIVIDEND_CRON = '0 9 * * 1'
# 21:00 可转债条款：集思录收盘后更新，排在 fund_nav(21:30) 之前，
# 让「强赎计数」与当日净值同晚就绪（#1393 的列依赖它）。
DEFAULT_CONVERTIBLE_BOND_CRON = '0 21 * * *'
# 21:45 分红送股：公告类，增量为主（按 import_hash 幂等去重），
# 排在 fund_nav 之后错峰。
DEFAULT_DIVIDEND_SPLIT_CRON = '45 21 * * *'
# 23:30 孤儿交易回填（#950）：纯本地查库、不联网，排在当日**最后一个**落库类 job
# （周一 23:00 fund_position）之后跑最保险——那时刻持仓与分红拆分行都已就位，
# 回填看到的是当天最终状态，不会因「持仓尚未建好」把本可挂上的流水留在孤儿态。
# 错开 30 分钟同样是为了不与fund_position 抢 DB 会话（与 position_price 的错峰同理）。
DEFAULT_ORPHAN_BACKFILL_CRON = '30 23 * * *'

# #3716：基金经理画像三项季度回填。错开在每季度首月（1/4/7/10 月）2 号凌晨依次跑：
# fund_manager（单次 HTTP 拿全市场经理档案）→ fund_scale（单次 HTTP 全市场规模）
# → manager_tenure（持仓∪自选池逐只 F10，限量）。选 2 号而非 1 号，给跨月/跨季
# 的源侧数据发布留一天缓冲；三项均登记进 REST_DAY_JOB_NAMES —— 季度触发日若撞
# 周末/节假日，skip_non_trading_day 会整日跳过，一年就漏掉一次，故必须休市照跑。
DEFAULT_FUND_MANAGER_CRON = '5 2 2 1,4,7,10 *'
DEFAULT_FUND_SCALE_CRON = '20 2 2 1,4,7,10 *'
# #3982：任期回填**每日**跑（其余两项仍季度）——基金经理变更事件的唯一判据就是
# `manager_tenures` 落没落库，季度刷新会让「换经理」晚 3 个月才被看见。仍按持仓∪自选限量。
DEFAULT_MANAGER_TENURE_CRON = '35 2 * * *'
# #3718：黑马候选池季度预计算，排在同一季度窗口最后（50 2 2 1,4,7,10 *），
# 让 #3716 的 fund_manager / fund_scale / manager_tenure 三项先把本地数据补齐；
# 候选粗筛读的就是 managers.sum_scale / appointment_date。休市照跑（理由见下）。
DEFAULT_BLACKHORSE_CANDIDATE_CRON = '50 2 2 1,4,7,10 *'
# 2026-12-27 经理评分批量预取：每日 02:10（错峰、与交易日无关），每人刷新间隔 30 天
# （月度滚动），单日最多 400 次调用、受 500/日整把 Key 配额台账约束（交互预留 100）。
DEFAULT_MANAGER_SCORE_PREFETCH_CRON = '10 2 * * *'
# #4150 经理深度报告热集：每周日 03:00 重算动态表并离线预生成叙事缓存（预算受限）
DEFAULT_MANAGER_REPORT_HOTSET_CRON = '0 3 * * 0'
# #1941：季频规模史（`fund_scale_history`）季度回填。**东财 F10 `gmbd` 一次请求给全史**，
# 但仍是逐只（持仓∪自选实测 ~240 只 ⇒ ≈2–4 分钟），故按目标池限量、不每日跑
# （季报数据一年只变 4 次）。取季度窗口最末（`50 2 2 1,4,7,10 *` 之后 `55`）：
# 让 #3716 三项先把「基金 / 经理 / 规模」的当期数据补齐，本 job 补时序；
# 也与 `fund_scale`（单次 HTTP 全市场规模，20 2 2）错开，不与它抢 DB 会话。
# 休市照跑（`REST_DAY_JOB_NAMES`）：季度窗口 3 个月才一次，撞周末整日跳过就再等 3 个月。
DEFAULT_FUND_SCALE_HISTORY_CRON = '55 2 2 1,4,7,10 *'

# backend/ 目录（app/services/daily_scheduler.py → parents[2]）
BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_LOCK_FILE = BACKEND_DIR / 'data' / 'daily_scheduler.lock'

# 启动补跑的默认延迟：给应用启动/重载让路，避免与启动期 IO 抢资源
DEFAULT_STARTUP_DELAY_SECONDS = 180
# 错过触发时刻的宽限：笔记本合盖过夜、早上唤醒时仍补上当天那一次；超过则跳过（下一天再来）
MISFIRE_GRACE_SECONDS = 6 * 3600


# ── 配置 ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DailyJobSpec:
    """一个每日任务。

    Attributes:
        job_name: 编排器（DataSyncOrchestrator.jobs）里的 job 名。
        cron: 五段式 cron（分 时 日 月 周），按 `DailySchedulerConfig.timezone` 解释。
        target_kind: 目标代码类型，`None` 表示该 job 不需要目标池（如 temperature）；
            `'fund'` / `'stock'` 表示目标由 `orchestrator.resolve_targets()` 现取
            （持仓 + 自选）——**绝不能省**：`FundNavSyncJob` 拿到空 targets 会直接
            跳过（`_allow_empty_data=True`），等于空跑还不报错。
            #1983 起支持元组（如 `('fund', 'etf')`）：按声明顺序拼接多个目标池、
            去重保序后整体传给 job（fund_position 同时吃场外基金与场内 ETF 裸码池）。
        description: 人可读说明，进日志与 `--status`。
    """

    job_name: str
    cron: str
    target_kind: Optional[Union[str, Tuple[str, ...]]]
    description: str


@dataclass(frozen=True)
class DailySchedulerConfig:
    """调度器配置（全部来自环境变量，便于在 `.env` 里逐项调整）。"""

    enabled: bool
    timezone: str
    jobs: Tuple[DailyJobSpec, ...]
    jitter_seconds: int
    skip_non_trading_day: bool
    run_on_start: bool
    startup_delay_seconds: int
    # 本地巡检（#3078）：与 `jobs` 并列，但**不是** SyncJob，准入判据见 `local_checks`。
    checks: Tuple[LocalCheckSpec, ...] = ()
    # MCP 工具采样目录刷新（B2）：与 `jobs` 并列的轻量 cron，不走编排器（见 env 常量处注释）。
    mcp_catalog_enabled: bool = True
    mcp_catalog_cron: str = DEFAULT_MCP_CATALOG_CRON
    lock_file: Path = DEFAULT_LOCK_FILE

    def job_names(self) -> List[str]:
        return [spec.job_name for spec in self.jobs]


# job 名 → (开关环境变量, cron 环境变量, 默认 cron, 目标类型, 说明)
_JOB_TEMPLATES: Tuple[Tuple[str, str, str, str, Optional[Union[str, Tuple[str, ...]]], str], ...] = (
    (
        'temperature',
        ENV_TEMPERATURE_ENABLED,
        ENV_TEMPERATURE_CRON,
        DEFAULT_TEMPERATURE_CRON,
        None,
        '温度计（集思录 / 韭圈儿 / 行业拥挤度 / 乖离率）',
    ),
    (
        'fund_nav',
        ENV_NAV_ENABLED,
        ENV_NAV_CRON,
        DEFAULT_NAV_CRON,
        'fund',
        '自选 + 持仓的基金净值（当日增量）',
    ),
    (
        # 收盘估值定格（#2141）：target_kind='fund'——目标池 = 持仓 ∪
        # 自选的场外基金裸码（job 内再按 venue 排除场内标的）；
        # 空池 job 自行跳过。多时点幂等覆盖，不进 REST_DAY_JOB_NAMES：
        # 休市日源端不更新估值，空跑无意义。
        'fund_valuation_snapshot',
        ENV_VALUATION_ENABLED,
        ENV_VALUATION_CRON,
        DEFAULT_VALUATION_CRON,
        'fund',
        '场外基金收盘估值定格（天天 GSZ，工作日 15:15 / 19:15 / 21:15；#2141）',
    ),
    (
        # 预估→正式对照（#2142）：target_kind=None——目标池是「库里全部 estimated 行」
        # （对照 job 自己扫表），不是 fund/stock 代码池，resolve_targets() 给的池与它无关。
        # 纯 DB 零外部请求；进 REST_DAY_JOB_NAMES（周末 fund_nav 补昨日净值后，
        # 周六晨间即可对照周五预估）。
        'fund_valuation_reconcile',
        ENV_VALUATION_RECONCILE_ENABLED,
        ENV_VALUATION_RECONCILE_CRON,
        DEFAULT_VALUATION_RECONCILE_CRON,
        None,
        '场外基金预估→官方净值对照（官方到位后翻 confirmed + 记偏差；#2142）',
    ),
    (
        # 净值缺失流水回填：entry_status='pending_nav' 的流水等官方净值到位后重算
        # 份额/成本。target_kind=None——目标池是 pending 流水（job 自扫，同 reconcile
        # 范式）；纯 DB 零外部请求；进 REST_DAY_JOB_NAMES（休市日 catch-up 空跑无害）。
        'nav_backfill',
        ENV_NAV_BACKFILL_ENABLED,
        ENV_NAV_BACKFILL_CRON,
        DEFAULT_NAV_BACKFILL_CRON,
        None,
        '净值缺失流水回填（pending_nav → 官方净值到位后重算份额/成本并清标记）',
    ),
    (
        # 港股名录补录：纯本地从 fund_holdings + watchlist 抽港股，零外部请求。
        # 必须早于 price_history（17:30）——后者按 securities.symbol 查映射，港股
        # 无名录记录就被静默跳过。job 自扫目标池、不吃 resolve_targets()，target_kind=None。
        'hk_security',
        ENV_HK_SECURITY_ENABLED,
        ENV_HK_SECURITY_CRON,
        DEFAULT_HK_SECURITY_CRON,
        None,
        '港股名录补录（本地持仓+自选反推，零请求；早于行情）',
    ),
    (
        # 场内日线（#1104）：本机调度原先**不含**本 job，股票行情只靠 CI 每天跑一次，
        # 且增量写死「昨天→今天」没有任何自愈能力——结果持仓股票的最后行情停在 8/28，
        # 自选页最新价只能回落到导入快照。现增量已改为缺口回补（见 PriceHistorySyncJob）。
        # target_kind='stock'：目标池由 resolve_targets() 现取（持仓 + 自选的场内代码），
        # 空 targets 时 job 自己跳过，不会退化为全库。
        'price_history',
        ENV_PRICE_HISTORY_ENABLED,
        ENV_PRICE_HISTORY_CRON,
        DEFAULT_PRICE_HISTORY_CRON,
        'stock',
        '场内日线（股票 / ETF / 可转债，按缺口回补）',
    ),
    (
        # 指数日线（#275 基准对比 / #861 绩效分析底座）：双源——万得系走韭圈儿、
        # 交易所宽基（沪深300 等）走腾讯直连，见 sync/jobs/index_daily_job.py。
        # target_kind=None：目标池是**固定清单**（WIND/TENCENT_INDEX_TARGETS），
        # 与用户持仓/自选无关，套 resolve_targets() 只会拿到不相干的 fund/stock 代码。
        # job 是 best-effort（_allow_empty_data=True），非交易日/源失败静默跳过不阻断。
        'index_daily',
        ENV_INDEX_DAILY_ENABLED,
        ENV_INDEX_DAILY_CRON,
        DEFAULT_INDEX_DAILY_CRON,
        None,
        '指数日线（万得系 + 交易所宽基，增量自愈；#275 / #861）',
    ),
    (
        # 万得系指数档案：target_kind=None——目标池是 index_catalog 里 source='wind'
        # 的条目（job 自己查），与持仓/自选无关。尚缺 Token 时 job 记 degraded 跳过，
        # 不制造假故障。月度覆盖快照（基期/基点/成份数变化极慢），排在名录重建之后。
        'index_wind_profile',
        ENV_INDEX_WIND_PROFILE_ENABLED,
        ENV_INDEX_WIND_PROFILE_CRON,
        DEFAULT_INDEX_WIND_PROFILE_CRON,
        None,
        '万得系指数档案（发布机构/基期/基点/成份数，补详情页空壳）',
    ),
    (
        # 指数名录（#3817）：target_kind=None——目标池是三源 + 万得静态名录的**全量重建**，
        # 与持仓/自选无关。准静态但必须跑：此前只登记在 _NOT_SCHEDULED 里「月度 / 手动」，
        # 实际三个月无人执行，万得系 18 条静态名录（#2217）从未进库 ⇒ 搜不到「万得全A」。
        'index_catalog',
        ENV_INDEX_CATALOG_ENABLED,
        ENV_INDEX_CATALOG_CRON,
        DEFAULT_INDEX_CATALOG_CRON,
        None,
        '指数名录（三源合并 + 万得静态名录，整体重建；搜索/自选/详情页的引用底座）',
    ),
    (
        # 持仓现价回写（#1104）：把 daily_worth 的确认净值写回 positions.current_price，
        # 否则「导入时 avg_price == current_price」会让盈亏恒为 0。
        # target_kind=None：目标池是**持仓表本身**（user 域），不是 fund/stock 代码池；
        # 本 job 也不联网（只读库内净值），无请求风暴风险。
        'position_price',
        ENV_POSITION_PRICE_ENABLED,
        ENV_POSITION_PRICE_CRON,
        DEFAULT_POSITION_PRICE_CRON,
        None,
        '持仓现价回写（确认净值 / 场内收盘价 → 盈亏非零，#1104）',
    ),
    (
        # 投顾组合持仓/调仓快照（#1468）。target_kind 留 None 是刻意的：
        # 目标池是「组合代码」（ZHxxxx / LONG_WIN / 天天 combo），不是基金或股票代码，
        # resolve_targets() 只产 fund/stock 两类，强行套会拿到空列表。
        # 留 None 后 job 内部 _resolve_targets 会回退库内全部在售、且已有适配器的平台组合（#1392）。
        'advisor_portfolio',
        ENV_ADVISOR_ENABLED,
        ENV_ADVISOR_CRON,
        DEFAULT_ADVISOR_CRON,
        None,
        '投顾组合概览 / 持仓快照 / 官方调仓（且慢 + 天天；且慢计划型组合降级为快照推导）',
    ),
    (
        # 投顾组合净值序列（详情页走势图）。target_kind=None 同 advisor_portfolio：
        # 目标池是「组合代码」，resolve_targets() 只产 fund/stock 两类，套上去只会拿到空。
        # 目标池由 job 自解析为**用户触达**的组合（自选 ∪ 持仓），不是库内全量 114 只
        # ——后者是数据策略 §4.3.3 明令禁止的静默退化。
        # 首个查看某组合时走 advisor_nav.ensure_series 按需补拉，故本 job 缺席也不影响首屏。
        'advisor_portfolio_nav',
        ENV_ADVISOR_NAV_ENABLED,
        ENV_ADVISOR_NAV_CRON,
        DEFAULT_ADVISOR_NAV_CRON,
        None,
        '投顾组合净值序列（详情页走势图底数；且慢 MCP GetPortfolioNavHistoryV2）',
    ),
    (
        # 基金持仓明细 + 行业配置（#870）。#1983 起 target_kind=('fund', 'etf')：
        # 目标池 = 场外基金裸码 + 场内 ETF 裸码（resolve_targets 的 etf 池），
        # job 侧另有 MAX_TARGETS=500 硬上限与 `__full__` 显式跳过
        # （data-strategy.md §4.3.3）。
        # **本项默认 cron 是每周一次，不是每日**——见 DEFAULT_FUND_HOLDING_CRON 注释。
        'fund_position',
        ENV_FUND_HOLDING_ENABLED,
        ENV_FUND_HOLDING_CRON,
        DEFAULT_FUND_HOLDING_CRON,
        ('fund', 'etf'),
        '基金持仓明细 + 行业配置（季报口径，每周一次；#870 / #1983）',
    ),
    (
        # #4066 后续：历史持仓 / 行业配置只补缺期（月度 1 日 03:00）。
        # target_kind=('fund','etf') 与 fund_position 同目标池；先查库判定缺期再请求，
        # 补齐后常态零外部请求；只写明细表、不写 funds.equity_position（旧期不覆盖最新标量）。
        'fund_history_holdings',
        ENV_FUND_HISTORY_HOLDINGS_ENABLED,
        ENV_FUND_HISTORY_HOLDINGS_CRON,
        DEFAULT_FUND_HISTORY_HOLDINGS_CRON,
        ('fund', 'etf'),
        '基金历史持仓 / 行业配置只补缺期（月度低频；只写明细、不写标量；#4066）',
    ),
    (
        # 基金风格箱（#2478）。target_kind=('fund', 'etf') 同 fund_position：
        # 目标池 = 场外基金裸码 + 场内 ETF 裸码（ETF 也有风格箱，510300 实测
        # 大盘成长 45.6 / 大盘价值 18.0，宽基映射有效）。**月度 cron**，见
        # DEFAULT_FUND_STYLE_CRON 注释；job 侧 MAX_TARGETS=500 硬上限。
        'fund_style',
        ENV_FUND_STYLE_ENABLED,
        ENV_FUND_STYLE_CRON,
        DEFAULT_FUND_STYLE_CRON,
        ('fund', 'etf'),
        '基金投资风格箱（韭圈儿 8 分类，月度增量；#2478）',
    ),
    # --- #1934：以下四条是「已注册进编排器与全量执行计划、却从未进本机调度」的 job ---
    # 探市快照（#1460）：target_kind=None，因其目标池就是「要落快照的大类资产」，
    # 不是 fund/stock 代码池，套resolve_targets() 只会拿到不相干的代码。
    # 落了它，overview 的「读库优先」才真的有库可读（否则每天重复实时抓）。
    (
        'market_asset_daily',
        ENV_MARKET_ASSET_DAILY_ENABLED,
        ENV_MARKET_ASSET_DAILY_CRON,
        DEFAULT_MARKET_ASSET_DAILY_CRON,
        None,
        '探市大类资产日频快照（overview 读库优先的库源；#1460）',
    ),
    (
        # 基金池优选榜单快照：target_kind=None——一次 HTTP 整体拉取 13 榜（约 24KB），
        # 不吃 fund/stock 目标池，也不是逐标的回填（不入 SYMBOL_BACKFILL_JOBS）。
        # 失败/关停时保留旧快照，读侧用 stale 表达新鲜度，不造数。
        'fund_leaderboard',
        ENV_FUND_LEADERBOARD_ENABLED,
        ENV_FUND_LEADERBOARD_CRON,
        DEFAULT_FUND_LEADERBOARD_CRON,
        None,
        '基金池优选：第三方 13 榜每日快照（整体拉取；探市页读库即回）',
    ),
    # 行业 PB-ROE（#2481）：target_kind=None —— 目标池是「全行业矩阵」而非
    # fund/stock 代码池（一次请求拿申万一级全部行业），套 resolve_targets()
    # 只会拿到不相干的代码。日频快照落 market_composites，探市读库即回。
    (
        'industry_pbroe',
        ENV_INDUSTRY_PBROE_ENABLED,
        ENV_INDUSTRY_PBROE_CRON,
        DEFAULT_INDUSTRY_PBROE_CRON,
        None,
        '行业 PB-ROE 散点日频快照（申万一级全行业矩阵；#2481）',
    ),
    # 指数估值（#1397）：target_kind=None —— 目标池是固定指数清单
    # （INDEX_VALUATION_TARGETS），与用户持仓/自选无关。中证官方约收盘后 1 小时下发。
    (
        'index_valuation',
        ENV_INDEX_VALUATION_ENABLED,
        ENV_INDEX_VALUATION_CRON,
        DEFAULT_INDEX_VALUATION_CRON,
        None,
        '指数估值 PE / 股息率（中证官方；历史分位本期仍不提供；#1397）',
    ),
    # 个股估值（#4035）：target_kind='stock' —— 目标池由 resolve_targets() 现取
    # （active 持仓 ∪ 自选 A 股），job 内再过滤只留 A 股股票并转 Wind 代码；
    # Wind 股票域按需取 PE/PB + 近 5 年分位，落 stock_valuations 供自选 stock 品类视图读。
    (
        'stock_valuation',
        ENV_STOCK_VALUATION_ENABLED,
        ENV_STOCK_VALUATION_CRON,
        DEFAULT_STOCK_VALUATION_CRON,
        'stock',
        '个股估值 PE/PB + 近 5 年分位（Wind 股票域，用户触达范围；#4035）',
    ),
    # 2026-12-18 ETF 数据连接器：系统 Key 抓公开市场数据，目标池 job 自策展限量。
    (
        'etf_pcf_daily',
        ENV_ETF_PCF_DAILY_ENABLED,
        ENV_ETF_PCF_DAILY_CRON,
        DEFAULT_ETF_PCF_DAILY_CRON,
        None,
        'ETF 申赎成份清单（华泰柏瑞 PCF 17 字段，工作日收盘后）',
    ),
    (
        'etf_index_valuation',
        ENV_ETF_INDEX_VALUATION_ENABLED,
        ENV_ETF_INDEX_VALUATION_CRON,
        DEFAULT_ETF_INDEX_VALUATION_CRON,
        None,
        '指数估值增强（华泰 PE/PB/PS/PCF 与历史分位，同日原地补列）',
    ),
    (
        'fund_dividend',
        ENV_FUND_DIVIDEND_ENABLED,
        ENV_FUND_DIVIDEND_CRON,
        DEFAULT_FUND_DIVIDEND_CRON,
        None,
        '公开基金分红档案（易方达公告事实，周频回填；非用户到账流水）',
    ),
    # 2026-12-18 ETF 连接器第二批（系统 Key；目标池 job 自策展限量）
    (
        'index_earning_forecast',
        ENV_INDEX_EARNING_FORECAST_ENABLED,
        ENV_INDEX_EARNING_FORECAST_CRON,
        DEFAULT_INDEX_EARNING_FORECAST_CRON,
        None,
        '指数盈利预测（华泰 EPS/营收/归母净利 + 同比，周频估值锚）',
    ),
    (
        'fund_risk_ext',
        ENV_FUND_RISK_EXT_ENABLED,
        ENV_FUND_RISK_EXT_CRON,
        DEFAULT_FUND_RISK_EXT_CRON,
        None,
        '第三方风险指标（华宝 Alpha/Beta/夏普，独立表不污染自有快照）',
    ),
    (
        'capital_flow_daily',
        ENV_CAPITAL_FLOW_DAILY_ENABLED,
        ENV_CAPITAL_FLOW_DAILY_CRON,
        DEFAULT_CAPITAL_FLOW_DAILY_CRON,
        None,
        '指数资金流日频（华宝主力净流入，百万元；南方 ETF 路待路径实测）',
    ),
    # 可转债条款（#1400 / #1393）：target_kind=None —— 目标池是「在库的可转债」，
    # 按 symbol 覆盖式 upsert，不是持仓+自选池（只抓持仓会漏掉自选里的转债）。
    (
        'convertible_bond',
        ENV_CONVERTIBLE_BOND_ENABLED,
        ENV_CONVERTIBLE_BOND_CRON,
        DEFAULT_CONVERTIBLE_BOND_CRON,
        None,
        '可转债条款 + 集思录强赎计数（#1393 的列依赖它；#1400）',
    ),
    # 分红送股（#1179 / #3073）：target_kind=('fund','stock') —— `_fetch_data` 按标的逐只
    # 抓公告，收到空池就一次都不循环；此前配 None 让它 27 次执行 27 次 total=0 空转。
    (
        'dividend_split',
        ENV_DIVIDEND_SPLIT_ENABLED,
        ENV_DIVIDEND_SPLIT_CRON,
        DEFAULT_DIVIDEND_SPLIT_CRON,
        ('fund', 'stock'),
        '分红 / 送股事件（akshare 公告口径，按 import_hash 幂等；#1179）',
    ),
    (
        # 孤儿交易回填（#950）：target_kind=None —— 与目标池无关，纯本地扫描
        # `position_id IS NULL` 的交易，按 symbol 身份挂回既有持仓。
        # 不联网；幂等（挂过即离开候选集）；只补 position_id，不改金额/确认日。
        'orphan_backfill',
        ENV_ORPHAN_BACKFILL_ENABLED,
        ENV_ORPHAN_BACKFILL_CRON,
        DEFAULT_ORPHAN_BACKFILL_CRON,
        None,
        '孤儿交易回填（position_id IS NULL → 按 symbol 身份挂回持仓；不联网、幂等；#950）',
    ),
    (
        # 定期复盘报告（#875）：target_kind=None —— 目标池是**家庭表**（user 域），
        # 不是 fund/stock 代码池，套 resolve_targets() 只会拿到不相干的代码。
        # 纯本地计算（复用 pnl 引擎区间超额 + 品种归因）、零外部请求。
        # 就绪判定在 job 内：上一自然周期最后交易日净值已落库才生成；只读不写账面值，故排在资产快照（23:45 拍当日最终账面值）之前。
        'periodic_review',
        ENV_PERIODIC_REVIEW_ENABLED,
        ENV_PERIODIC_REVIEW_CRON,
        DEFAULT_PERIODIC_REVIEW_CRON,
        None,
        '定期复盘报告生成（周/月/季/年，区间绩效+基准超额+品种归因；就绪才落库；#875）',
    ),
    (
        # 策略状态跃迁预警（#2225 P1）：target_kind=None —— 目标池是**家庭表**（user 域），
        # 不是 fund/stock 代码池。纯本地计算、零外部请求；就绪/幂等判据在 job 内
        # （`last_as_of >= signal.as_of` 则整轮跳过），只读净值不改账面值，
        # 故排在资产快照（23:45 拍当日最终账面值）之前。
        'strategy_signal',
        ENV_SIGNAL_ALERT_ENABLED,
        ENV_SIGNAL_ALERT_CRON,
        DEFAULT_SIGNAL_ALERT_CRON,
        None,
        '策略状态跃迁预警（纯本地：读当日净值写站内提醒 + 状态快照；#2225 P1）',
    ),
    (
        # 国家队信号订阅：target_kind=None —— 目标池是订阅表（user 域），不是代码池。
        # 外部 T+1 源（fundfof），共享拉一次后逐家庭扫描；只读订阅表 + 写通知，不改账面值，
        # 排在晨间（08:50）。源不可达时 job 内静默跳过，不阻塞调度。
        'nt_signal',
        ENV_NT_SIGNAL_ENABLED,
        ENV_NT_SIGNAL_CRON,
        DEFAULT_NT_SIGNAL_CRON,
        None,
        '国家队宽基申赎信号订阅（fundfof T+1 源 → 站内提醒；逐家庭扫描）',
    ),
    (
        # 自选提醒扫描（源 CNB #1684）：target_kind=None —— 目标池是**家庭表**（user 域），
        # 不是 fund/stock 代码池。纯本地（读库内行情 + 规则）写站内通知，零外部请求。
        # 此前扫描只挂在 `GET /api/watchlist/alerts/`（前端无调用方）⇒ 规则存得进却永不
        # 触发；这条 job 把它真跑起来。幂等由 `refresh_alerts` 的 dedup_key 兜底。
        'watchlist_alert',
        ENV_WATCHLIST_ALERT_ENABLED,
        ENV_WATCHLIST_ALERT_CRON,
        DEFAULT_WATCHLIST_ALERT_CRON,
        None,
        '自选提醒扫描（纯本地：到价 / 单日跌幅 / 回撤 → 站内提醒；源 CNB #1684）',
    ),
    # --- #3716：基金经理画像三项，季度 cron（此前只登记「不调度」却从未真正排期）---
    # 排在资产快照之前：快照须保持末位（当日账面值拍在其他 job 全部落库之后）。
    (
        # 单次 HTTP 拿全市场经理档案（适配器进程内缓存），target_kind=None →
        # targets=None → job 取库内全部基金代码逐只内存过滤，回填 4309 位经理的
        # sum_scale/best_return/appointment_date（只补 NULL，不覆盖已有值）。
        'fund_manager',
        ENV_FUND_MANAGER_ENABLED,
        ENV_FUND_MANAGER_CRON,
        DEFAULT_FUND_MANAGER_CRON,
        None,
        '基金经理档案季度回填（规模/最佳回报/任职日，单次 HTTP 全市场；#3716）',
    ),
    (
        # 单次 HTTP 拿全市场规模列表（≈37s / 6976 只），target_kind=None，
        # 只更新库内已存在的基金、不新建，覆盖式写当期值。
        'fund_scale',
        ENV_FUND_SCALE_ENABLED,
        ENV_FUND_SCALE_CRON,
        DEFAULT_FUND_SCALE_CRON,
        None,
        '基金规模季度回填（全市场单次 HTTP，覆盖已入库基金；#3716）',
    ),
    (
        # #1941：季频规模史（逐只 F10 `gmbd`，一次请求给全史）。target_kind='fund' →
        # 持仓∪自选池；job 侧 MAX_TARGETS=500 硬上限、`__full__` / 空池显式跳过，
        # **绝不自动放大到全库**（3 万只 ≈ 3 万次请求）。季度 cron：季报数据一年 4 次。
        'fund_scale_history',
        ENV_FUND_SCALE_HISTORY_ENABLED,
        ENV_FUND_SCALE_HISTORY_CRON,
        DEFAULT_FUND_SCALE_HISTORY_CRON,
        'fund',
        '基金季频规模史（份额/净资产/申赎，持仓∪自选池逐只 F10，限量；#1941）',
    ),
    (
        # 任期逐只 F10（每只一次 HTTP），target_kind='fund' → 持仓∪自选池
        # （真库实测去重 208 只、覆盖 256 位经理）。job 侧 targets 为空时静默跳过，
        # 绝不自动放大到全库——漏斗的「候选黑马」扩池属后续卡，本期按关注池限量。
        'manager_tenure',
        ENV_MANAGER_TENURE_ENABLED,
        ENV_MANAGER_TENURE_CRON,
        DEFAULT_MANAGER_TENURE_CRON,
        'fund',
        '基金经理任期回填（持仓∪自选池逐只 F10，限量；#3716；#3982 起每日跑，事件提醒依赖它）',
    ),
    (
        # #3718：黑马候选池，target_kind=None —— 候选由 job 自扫本地经理表按
        # 规模/入行年限粗筛（最多 400 位），不是持仓∪自选代码池；也不吃 fund/etf
        # 目标。排在 #3716 三项之后，读的正是它们刚补齐的规模/任职日。
        'blackhorse_candidate',
        ENV_BLACKHORSE_CANDIDATE_ENABLED,
        ENV_BLACKHORSE_CANDIDATE_CRON,
        DEFAULT_BLACKHORSE_CANDIDATE_CRON,
        None,
        '黑马经理候选池季度预计算（fundfof 任期年化 + 规模门槛，探市只读缓存；#3718）',
    ),
    (
        # 2026-12-27 经理评分批量预取：target_kind=None（候选由 job 自扫 managers 按
        # 到期/规模排序，不吃持仓∪自选池）；华泰系统 Key、每日限额 400 次（月末滚动）。
        'manager_score_prefetch',
        ENV_MANAGER_SCORE_PREFETCH_ENABLED,
        ENV_MANAGER_SCORE_PREFETCH_CRON,
        DEFAULT_MANAGER_SCORE_PREFETCH_CRON,
        None,
        '经理评分月度预取（华泰，系统 Key，每日≤400 次渐进填库；2026-12-27）',
    ),
    (
        # #4150 经理深度报告热集：target_kind=None（动态查询规模/产品数/任职年限 +
        # 数据完备度 + 站内行为，不按收益率排序）；系统 Key 预算受限、不扣用户配额。
        'manager_report_hotset',
        ENV_MANAGER_REPORT_HOTSET_ENABLED,
        ENV_MANAGER_REPORT_HOTSET_CRON,
        DEFAULT_MANAGER_REPORT_HOTSET_CRON,
        None,
        '经理报告热集周重算与离线预生成（动态表，系统 Key 预算受限；#4150）',
    ),
    (
        # 资产快照落账（#2132 / D63）：target_kind=None —— 与目标池无关，纯本地计算
        # （家庭/账户两级当日账面值 + 当日货基收益），零外部请求。
        # 纳回本机每日调度的理由（实测，2026-10-21）：此前 D21 把它排除在外、
        # 只能靠用户进全景页/手动点触发，`sync_logs` 里**零运行记录**，
        # 于是「资产走势」= 用户哪天打开过那个页面（真库 44 天里缺 19 个工作日）。
        # 口径边界（D62）：这批行只做「**当日账面值**」的日历连续展示，
        # **不是**收益序列——时点序列归 `pnl_snapshot_store`（懒物化 + 失效重算）。
        'asset_snapshot',
        ENV_ASSET_SNAPSHOT_ENABLED,
        ENV_ASSET_SNAPSHOT_CRON,
        DEFAULT_ASSET_SNAPSHOT_CRON,
        None,
        '家庭/账户每日资产快照（当日账面值；幂等 upsert、零外部请求；#2132 / D63）',
    ),
)

# 编排器已注册、但**明确不进每日调度**的 job（#1934）。
#
# 这张表与 `_JOB_TEMPLATES` 共同构成「编排器注册过的 job 的完整去向」，
# `scripts/guard_job_schedule_coverage.py` 断言两者覆盖全集——
# 加job 的人若只改 `orchestrator._register_jobs` 而忘了这两张表之一，守门即红。
#
# ⚠️ 往这张表加条目前先问一句：**这个 job 的数据日变化吗、用户直接看得见吗？**
# 两个都是才该进每日调度（判据见 #1934 卡）。只满足「有用」不满足「日变+可见」，
# 就该留在本表里，并写清真实频率与依据 —— 否则等于把季报级/全库型 job 变成
# 每天打上游，风险远大于收益。
_NOT_SCHEDULED: Dict[str, Tuple[str, str]] = {
    # job 名 → (为什么不进每日调度, 建议的真实频率)
    # #2494：乖离率（31 个申万一级 + 6 个宽基，固定清单）**只注册、不调度**。
    # 它的数据其实「日变 + 用户直接可见」（探市行业/赛道排行读的就是它），但
    # 日常那一次已经由 TemperatureJob._fetch_data **内联**跑完（thermometer/jobs.py）。
    # 若这里再挂进 _JOB_TEMPLATES，同一天会算**两遍**——每遍 37 次外部请求 × 3s 限速，
    # 而两遍都会成功、日志全绿，只有上游请求数翻倍能看出来。
    # 要把它变成独立调度，前置动作是「摘掉 temperature 的内联调用 + 切换探市读库来源」，
    # 那属另一张卡；在那之前本条目就是**如实登记**，不是绕过守门。
    'bias': (
        '日常由 TemperatureJob._fetch_data 内联计算一次（37 个固定品种）；'
        '再进调度会同一天算两遍，需先摘内联调用才谈调度（#2494）',
        '随 temperature（20:00 内联）/ 手动补跑',
    ),
    'stock_list': ('全库列表型：单次调用即换全市场股票列表，日变更量极小', '月度 / 手动'),
    # 定向补录只补「流水里有、名录里没有」的几只（0.04~0.25s/只）。缺口从「用户导入 /
    # 建仓」那一刻才产生，导入成功后已由 securities_catalog 立即补过一轮，日常进调度
    # 绝大多数时候缺口为空 = 每天空跑；名录全量刷新是 stock_list 的事，两者范围正交。
    'securities_backfill': (
        '按缺口定向补录，导入成功后已异步触发；缺口为空时无事可做，进每日调度只换来空跑',
        '导入后自动触发 / 手动',
    ),
    'fund_list': ('全库列表型：同上；且东财/天天源对全库频抓敏感（限流）', '月度 / 手动'),
    'fund_detail_enrich': ('逐只详情（基金经理/费率/持仓等），成本高、日变更量小', '月度'),
    # #3716：fund_manager / fund_scale / manager_tenure 三项已从本表移入 _JOB_TEMPLATES，
    # 以季度 cron 真正排期（此前只在本表登记「季度/手动」却从未跑起来，等于数据永不更新）。
    'fund_company_backfill': ('基金公司主数据回填；覆盖率演进慢，且与 #1386 遗留同源', '月度'),
    # #1440：全市场晨星星级评级。东财评级总汇页单次 HTTP 即全市场（3.1MB / 18,568 只），
    # 但**晨星评级本身按月调整**（季度生效、官方 lastUpdate 约 10 天一次），
    # 日跑 99.9% 的行无变化——只满足「用户看得见」不满足「日变」，按 #1934 判据留本表。
    # 已登记进 orchestrator.WEEKLY_JOBS，由 CI 周频门控兜底（周频足够覆盖月更）。
    'fund_rating': ('晨星评级按月调整（日跑无变化）；单次 HTTP 即全市场，周频足够', '周频 CI / 手动'),
    'fund_type': ('基金分类映射，日变更量极小', '月度'),
    'index_constituents': ('指数成分股，季报级调整', '季度'),
    # #3817：index_catalog 已移入 _JOB_TEMPLATES（每月 1 日 03:30），已从本表移除。
    # #1981：行业分类映射。申万一级每年调整、证监会门类偶有修订，映射近乎静态——
    # 每日重刷 31 个请求换不到新信息，故与 index_constituents 同判：用户看得见
    # （penetration 行业分布直接展示）但数据日不变，不进每日调度。
    # 首次部署后需手动跑一次填充（否则表空、穿透会报 industry_map_missing）：
    #   pdm run sync --job security_industry_maps
    'security_industry_maps': ('行业分类映射准静态（申万年调 / 证监会门类偶修），日变更量极小', '月度 / 手动'),
    # #1407 拍板的分位基线：乐咕返回**月频**（月末采样），两次采样之间日变更量为 0，
    # 进每日调度等于每天打 9 次上游换回同一份数据；且分位窗口 5 年、样本 12 点/年，
    # 晚一个月刷新对分位读数无感。
    'index_valuation_lg': ('乐咕月频估值基线（月末采样），日变更量为 0；分位窗口 5 年、月度够用', '月度 / 手动'),
    'channel_link': ('跨渠道关联：随基金列表与指数名录变化，重跑需前置已更新', '周（依赖上游先更新）'),
    'amac_institution': ('公募机构持仓，季报级披露', '季度'),
    # #2132 / D63：`asset_snapshot` 已**移出本表**——D21 当年「按用户手动触发」的判断，
    # 在实测里站不住：`sync_logs` 零运行记录 ⇒ 快照只能靠用户行为产生，
    # 「资产走势」缺 19 个工作日（真库体检，2026-10-21）。它日变、用户直接看得见
    # （#1934 的两个判据都满足），且纯本地零外部请求，故改进每日调度（23:45）。
    # #2255：CNB 侧 #167 收敛带入的逐标的派生 job——从净值历史现算 3 年窗口风险指标，
    # 指标日变更极小（窗口指标平滑），且需按目标池限量回填（见 SYMBOL_BACKFILL_JOBS 纪律），
    # 不满足「日变 + 用户直接可见」双条件，故登记本表而非每日调度。
    'fund_risk_metrics': (
        '逐标的从净值历史派生的指标投影（3 年窗口指标日变更极小），按目标池按需回填',
        '周度 / 手动（按目标池）',
    ),
    # #2585：可转债下修历史。下修是**股东大会决议事件**——一只债一年最多几次，
    # 绝大多数债终其一生 0 次（实测洪涛转债 3 次已是高位），日变更量接近 0；
    # 且逐只一次 HTTP（目标池 500+ 只时是一轮小时级请求），进每日调度等于每天
    # 把同一批历史记录再请求一遍。故明确留在本表：按目标池手动/周度回填。
    'bond_adjust_log': (
        '下修是股东大会决议事件（日变更量接近 0），且逐只一次 HTTP；按目标池手动回填',
        '周度 / 手动（按目标池）',
    ),
    # #4197：F10 表 B（经理历任基金 + 公司任职段）。逐只一次 HTTP（热基金池 380 只 ≈ 数分钟），
    # 生涯档案变动极慢；按目标池手动回填，不与 manager_tenure 的季度排期混跑。
    'manager_history': ('逐只 F10 表 B：热基金池一次 380 请求；职业生涯档案变动极慢', '手动（默认热基金 / 按目标池）'),
}


def _truthy(raw: Optional[str], default: bool) -> bool:
    """解析「开关型」环境变量：空/未设 → default；1/true/yes/on（大小写不敏感）→ True。"""
    if raw is None or raw.strip() == '':
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def _int_or(raw: Optional[str], default: int) -> int:
    """解析整数环境变量；无法解析时回退默认值（不因配置笔误让调度停摆）。"""
    if raw is None or raw.strip() == '':
        return default
    try:
        return int(float(raw.strip()))
    except (TypeError, ValueError):
        logger.warning(f'[每日调度] 环境变量值 {raw!r} 不是整数，回退默认 {default}')
        return default


def load_config(env: Optional[Mapping[str, str]] = None) -> DailySchedulerConfig:
    """从环境变量装载调度配置。

    Args:
        env: 环境变量映射，默认取 `os.environ`（测试可注入 dict）。

    注意：抖动窗口固定复用 `SYNC_JITTER_SECONDS`（`app.core.jitter`），
    不另立一套「抓取礼仪」配置——外部 cron 与本机调度面对的是同一批数据源。
    """
    source: Mapping[str, str] = os.environ if env is None else env

    jobs: List[DailyJobSpec] = []
    for job_name, enabled_env, cron_env, default_cron, target_kind, description in _JOB_TEMPLATES:
        if not _truthy(source.get(enabled_env), True):
            continue
        jobs.append(
            DailyJobSpec(
                job_name=job_name,
                cron=(source.get(cron_env) or default_cron).strip(),
                target_kind=target_kind,
                description=description,
            )
        )

    return DailySchedulerConfig(
        enabled=_truthy(source.get(ENV_ENABLED), False),
        timezone=(source.get(ENV_TIMEZONE) or DEFAULT_TIMEZONE).strip(),
        jobs=tuple(jobs),
        jitter_seconds=resolve_jitter_seconds(),
        skip_non_trading_day=_truthy(source.get(ENV_SKIP_NON_TRADING_DAY), True),
        run_on_start=_truthy(source.get(ENV_RUN_ON_START), True),
        startup_delay_seconds=_int_or(source.get(ENV_STARTUP_DELAY), DEFAULT_STARTUP_DELAY_SECONDS),
        mcp_catalog_enabled=_truthy(source.get(ENV_MCP_CATALOG_ENABLED), True),
        mcp_catalog_cron=(source.get(ENV_MCP_CATALOG_CRON) or DEFAULT_MCP_CATALOG_CRON).strip(),
        checks=build_checks(source),
    )


# ── 进程判定（决定「这个进程该不该起调度器」） ──────────────────────────


def _in_test_process() -> bool:
    """当前是否 pytest 进程（含 fixture 阶段）。

    `tests/conftest.py` 的 `app` fixture 每个测试都调 `create_app()`；若在那里启动
    调度器，会拉起后台线程并可能在测试中发真实网络请求。`PYTEST_CURRENT_TEST` 只在
    测试运行期存在，故同时看 `pytest` 是否已进 `sys.modules`（覆盖 import 阶段）。
    """
    return 'pytest' in sys.modules or 'PYTEST_CURRENT_TEST' in os.environ


def _in_ci() -> bool:
    """当前是否 CI 环境（GitHub Actions 会设 `CI=true`）。

    CI 的每日更新由 `.github/workflows/daily-snapshot.yml` 走外部触发，
    既不该、也不需要进程内再起一份。
    """
    return _truthy(os.getenv('CI'), False)


def _is_reloader_parent(debug: Optional[bool] = None) -> bool:
    """当前是否 Werkzeug 重载的**父**进程。

    `flask run --debug` 会先在执行进程里 import 应用（父），再以
    `WERKZEUG_RUN_MAIN=true` 重新 exec 出真正干活的子进程——两者都会执行 `create_app()`。
    父进程不处理请求、模块永远停在启动那一刻（改代码不会重载），所以让**子进程**持有
    调度器：改了调度/同步代码后重载即生效。

    识别不到时**不做任何假设**（宁可父进程起）：单实例锁才是最终保证，这里只是优化。
    """
    if os.getenv('WERKZEUG_RUN_MAIN') == 'true':
        return False
    if os.getenv('FLASK_RUN_FROM_CLI') != 'true':
        return False
    return debug if debug is not None else _truthy(os.getenv('FLASK_DEBUG'), False)


def should_start(config: DailySchedulerConfig, debug: Optional[bool] = None) -> bool:
    """是否应在当前进程启动调度器（每条拒绝都给出可读原因）。"""
    if not config.enabled:
        logger.debug(f'[每日调度] {ENV_ENABLED} 未开启，跳过启动')
        return False
    if _in_test_process():
        logger.debug('[每日调度] 测试进程，跳过启动')
        return False
    if _in_ci():
        logger.info('[每日调度] CI 环境（CI=true），跳过启动（CI 由 daily-snapshot workflow 负责）')
        return False
    if _is_reloader_parent(debug):
        logger.info('[每日调度] 当前是 Flask 重载父进程，跳过启动（由重载后的子进程持有调度器）')
        return False
    if not config.jobs:
        logger.warning('[每日调度] 没有任何启用的任务（检查 SCHEDULER_*_ENABLED），跳过启动')
        return False
    return True


# ── 时间与交易日 ─────────────────────────────────────────────────────────


def is_rest_day(today: Optional[date] = None) -> bool:
    """今天是否休市（周末 / 法定节假日 / 调休补班周末）。

    口径唯一来自 `app.core.trading_calendar`：非开盘日净值与温度都不会更新，
    按点空跑只会白送一批请求 + 留下失败的 sync_log，故直接跳过。

    **但日历未覆盖该年份时不在这里跳过**（2027 陷阱，#2139）：
    `is_trading_day` 会把未覆盖年份保守判成「休市」⇒ 整年静默跳过 = 静默停摆。
    这里改成「**照常跑 + ERROR 留痕**」：多跑几次最多白送几个请求，
    而整年跳过会让净值、温度、指数估值全部停更且没有任何报错。
    """
    target = today or today_shanghai()
    if not calendar_covers(target):
        low, high = calendar_coverage()
        logger.error(
            '[每日调度] 交易日历未覆盖 {} 年（当前覆盖 {}-{}）：今天**不按休市跳过**，照常执行'
            '（否则整年静默停摆）。请升级 chinese_calendar 或改用市场日历（#2139）。',
            target.year,
            low,
            high,
        )
        return False
    return not is_trading_day(target)


# 休市日仍要运行的 job（#2016）：它们按**缺口增量回补**，休市日跑是为了补齐上一个
# 交易日没拿到的数据。
#
# 为什么必须有这个例外：数据源当日不齐（ETF 的当日 K 线要次日才齐），所以当天 17:30
# 那次只拿到 T-1，缺口本应由「下一次运行」补上。而全局 `skip_non_trading_day` 会把
# 周末整体跳过 —— 于是**周五的缺口要拖到周一 17:30 才补**，整个周末的持仓市值/盈亏
# 都在用周四的价（2026-10-10 实测：54 个标的里只有 19 个更新到最新交易日）。
#
# 没有缺口时它们空跑：增量窗口为空即跳过抓取，只花一次库内查询、0 次外部请求。
# 其余 job（温度 / 指数估值 / 投顾等）休市确实无新数据可抓，照旧跳过。
REST_DAY_JOB_NAMES: frozenset = frozenset(
    {
        'price_history',  # 场内日线：缺口回补本就是它的既有口径
        'fund_nav',  # 场外净值：增量窗口 = 上次成功日 − 1 天
        'position_price',  # 持仓现价回写：消费上面两者的落库结果，不补跑则持仓停在周五之前
        'fund_valuation_reconcile',  # 预估→正式对照（#2142）：周末 fund_nav 补昨日净值后，
        # 周六晨间即可对照周五预估；纯 DB 零成本，休市日空跑无害
        'nav_backfill',  # 净值缺失流水回填：官方净值 T-1 落库，休市日 catch-up 同理，纯 DB 零成本
        # 资产快照（#2132 / D63）：**刻意**在休市日照跑——它的用途是「日历连续的
        # 当日账面值」，周末不做就多两个断点；且休市日账面值只差「净值没变」，
        # 落一行零成本、零外部请求。与其它「回补型」不同：它不是补缺口，是补日历。
        'asset_snapshot',
        # 定期复盘报告（#875）：休市日照跑——周期结束点（周末/月末恰逢休市）往往就是
        # 「上一周期该生成」的判定时点；job 内已幂等（未就绪或已生成都会跳过），
        # 休市日空跑零成本、零外部请求。
        'periodic_review',
        # 策略状态跃迁预警（#2225 P1）：休市日**照跑**——休市日 `fund_nav` 会补上一交易日
        # 净值，若本 job 休市日不跑，周五的跃迁要等到周一才判。`as_of` 幂等保证补跑
        # 不产生重复消息（同一份净值第二轮直接跳过）。
        'strategy_signal',
        # 自选提醒扫描（源 CNB #1684）：休市日**照跑**——周末 `fund_nav` 补上一交易日净值后，
        # 提示的依据才刚就绪；`dedup_key` 按行情日期 / 周锚点去重，补跑不会重复写消息。
        'watchlist_alert',
        # 季频规模史（#1941）：与上面那个季度窗口同理——季度触发日撞周末/节假日时
        # 若整日跳过，数据要 stale 一整个季度。该 job 幂等（按 (fund_code, report_date)
        # 覆盖式写），休市日空跑只是几次 F10 请求。
        'fund_scale_history',
        # #4066：历史持仓补缺（月度 1 日）——撞周末/节假日跳过要等 2 个月；无缺期时
        # 只做一次查库（零外部请求），休市照跑无成本。
        'fund_history_holdings',
        # 基金经理画像三项（#3716）：季度触发日撞周末/节假日时，若按常规休市跳过，
        # 一年 4 次里可能漏 1~2 次，而下一个季度窗口要到 3 个月后——数据会 stale 一整个
        # 季度。三项均幂等（按唯一键覆盖/只补 NULL），休市日空跑也只是几次 HTTP，
        # 故登记为休市照跑，保证季度 cron 无论落在哪天都触发。
        'fund_manager',
        'fund_scale',
        'manager_tenure',
        # #3718：季度触发日撞周末/节假日时若跳过，一年 4 次会漏 1~2 次，
        # 下一次窗口要等 3 个月。候选池按 (mgr_id, as_of) 幂等覆盖，休市空跑也只是
        # 一次粗筛查库，故休市照跑。
        'blackhorse_candidate',
        # #3817：指数名录每月 1 日 03:30 整体重建。月度触发日撞周末/节假日时若跳过，
        # 要等 2 个月才有下一次窗口（「月度 / 手动」三个月没人跑就是这么漂的）。
        # 名录重建幂等（整体覆盖 + 白名单快照回填 + 三源全空跳过），休市照跑。
        'index_catalog',
        # 万得系指数档案同月度 1 日，触发日撞周末需照跑（否则要等 2 个月）。
        'index_wind_profile',
        # 经理评分月度预取（2026-12-27）：与交易日无关；休市日跳过会少 1/3 机会。
        'manager_score_prefetch',
        # #4150：周度触发日撞周末时跳过会整周漏掉热集重算，本周幂等覆盖、休市照跑。
        'manager_report_hotset',
    }
)


def runs_on_rest_day(job_name: str) -> bool:
    """该 job 在休市日是否照跑（回补型，见 `REST_DAY_JOB_NAMES`）。"""
    return job_name in REST_DAY_JOB_NAMES


def today_fire_time(cron: str, tzinfo: Any, now: datetime) -> Optional[datetime]:
    """今天该 cron 的触发时刻；今天不触发则返回 None。

    借 APScheduler 的 `CronTrigger` 解析，**不自写 cron 解析器**——保证「判断是否已到点」
    与实际调度用的是同一套语义（含 month/year 字段的边界行为）。
    """
    from apscheduler.triggers.cron import CronTrigger

    trigger = CronTrigger.from_crontab(cron, timezone=tzinfo)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    fire = trigger.get_next_fire_time(None, day_start)
    if fire is None or fire.date() != now.date():
        return None
    return fire


def catch_up_targets(
    config: DailySchedulerConfig,
    now: datetime,
    last_success_dates: Mapping[str, Optional[date]],
) -> List[str]:
    """启动补跑：今天「已过触发时刻、却还没有成功记录」的任务列表。

    以「今天该 cron 的触发时刻是否已过」为界，而不是「今天是否成功过」——否则早上 9 点
    一启动就会抢在数据发布前空跑一遍；而「过了点却还没成功」（机器关机 / 应用没开）
    正是需要补跑的场景，不补就会整天空档。
    """
    tzinfo = ZoneInfo(config.timezone)
    if now.tzinfo is None:
        now = now.replace(tzinfo=tzinfo)

    rest_day = config.skip_non_trading_day and is_rest_day(now.date())

    due: List[str] = []
    for spec in config.jobs:
        if rest_day:
            # 休市日只补回补型；其余 job 无新数据可抓（#2016）
            if not runs_on_rest_day(spec.job_name):
                continue
            # 休市日的回补型**不受「今日触发时刻是否已过」限制**：它补的是上一个交易日的
            # 缺口，与今天几点启动无关——否则周六上午启动还得干等到 17:30 才补上
        else:
            fire = today_fire_time(spec.cron, tzinfo, now)
            if fire is None or now < fire:
                continue
        last_success = last_success_dates.get(spec.job_name)
        if last_success is None or last_success < now.date():
            due.append(spec.job_name)
    return due


# ── 执行 ────────────────────────────────────────────────────────────────


def _build_orchestrator(db):
    """惰性构造编排器。

    两重原因：① 应用启动路径不得加载 akshare（见模块头约束 3）；② 便于测试整体替换，
    避免单测里真的发网络请求。
    """
    from app.services.sync.orchestrator import DataSyncOrchestrator

    return DataSyncOrchestrator(db)


def last_success_date(job_name: str) -> Optional[date]:
    """该 job 最后一次**成功**同步的日期（无记录返回 None）。

    以 `sync_logs` 为准（编排器每跑完一个 job 都会写一行）。SQLite 侧
    `started_at` 存的是东八区墙钟时间的 naive datetime，取 `.date()` 即当地日期。
    """
    with get_db() as db:
        last = SyncLog.get_last_sync_time(db, job_name)
    return last.date() if last else None


def run_sync_job(spec: DailyJobSpec, jitter_seconds: int = 0) -> Dict[str, Any]:
    """跑一个编排器 job（供调度线程与 CLI 调用）。

    独立 DB 会话（`get_db()`），绝不复用任何请求上下文会话。异常在此收敛为结构化结果：
    后台线程里抛出的异常只会变成 APScheduler 的一行日志，调用方看不到失败原因。

    Returns:
        编排器的结果字典；失败时 `status='error'`。
    """
    if jitter_seconds > 0:
        # 抓取礼仪（#1400）：固定时刻触发对数据源是机器人指纹，开工前先随机延迟
        apply_jitter(jitter_seconds, label=f'每日调度 {spec.job_name}')

    try:
        with get_db() as db:
            orchestrator = _build_orchestrator(db)
            targets = None
            if spec.target_kind is not None:
                # 目标池统一由编排器解析（持仓 + 自选），与 `pdm run scheduler` 同源。
                # 空列表交给 job 自行处理：净值类 job 允许空数据，会正常记一条 success。
                # #1983：target_kind 可以是元组（fund_position 吃 fund + etf 两池）——
                # 按声明顺序拼接、去重保序。
                kinds = (spec.target_kind,) if isinstance(spec.target_kind, str) else spec.target_kind
                resolved = orchestrator.resolve_targets()
                targets = []
                for kind in kinds:
                    for code in resolved.get(kind, []):
                        if code not in targets:
                            targets.append(code)
            return orchestrator.run_job(spec.job_name, targets=targets)
    except Exception as exc:  # noqa: BLE001 - 调度线程必须兜住一切
        logger.exception(f'[每日调度] {spec.job_name} 执行异常：{exc}')
        return {'job_name': spec.job_name, 'status': 'error', 'error': str(exc)}


def run_mcp_catalog_refresh() -> Dict[str, Dict[str, str]]:
    """刷新 MCP 工具采样目录（agent 工具桥 B2；调度线程与 CLI 共用入口）。

    惰性导入：应用启动路径不得加载 MCP 传输链（同 `_build_orchestrator` 的惰性纪律）。
    """
    from app.services.mcp.connection_check import refresh_catalog

    return refresh_catalog()


def _run_mcp_catalog_refresh() -> None:
    """调度线程入口：结果收敛为日志（同 `_run_job` 的兜底纪律，不向线程外抛）。"""
    try:
        results = run_mcp_catalog_refresh()
    except Exception as exc:  # noqa: BLE001 - 调度线程必须兜住一切
        logger.exception(f'[每日调度] MCP 工具目录刷新异常：{exc}')
        return
    failed = {name: outcome for name, outcome in results.items() if 'error' in outcome}
    if failed:
        logger.warning(f'[每日调度] MCP 工具目录刷新完成（{len(failed)} 个域失败）：{results}')
    else:
        logger.info(f'[每日调度] MCP 工具目录刷新完成：{results}')


# ── 调度器 ──────────────────────────────────────────────────────────────


class DailyScheduler:
    """进程内每日调度器（`BackgroundScheduler` 的薄封装）。

    只做三件事：单实例加锁、注册 cron 任务、把执行结果记进日志。状态（`sync_logs`）
    由编排器负责，本类不重复落库。
    """

    def __init__(self, config: DailySchedulerConfig):
        self.config = config
        self._scheduler = None
        self._lock_fd: Optional[int] = None
        self._started = False
        self._stopping = False
        self._exit_hook = None

    @property
    def running(self) -> bool:
        return bool(self._started and self._scheduler is not None and self._scheduler.running)

    def start(self) -> bool:
        """启动调度器；未拿到单实例锁时返回 False（属正常情况，不算失败）。"""
        if self.running:
            return True
        if not self._acquire_leader_lock():
            return False

        try:
            self._scheduler = self._build_scheduler()
            self._register_jobs(self._scheduler)
            self._stopping = False
            self._scheduler.start()
            self._started = True
            self._install_exit_hook()
        except Exception:
            # 启动失败必须还锁，否则「一次失败」会永久占住单实例名额直到进程退出
            self._release_leader_lock()
            raise

        self._log_plan()
        return True

    def shutdown(self, wait: bool = False) -> None:
        """停止调度器并释放单实例锁。"""
        self._stopping = True
        self._uninstall_exit_hook()
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=wait)
            except Exception as exc:  # noqa: BLE001 - 关机路径不允许抛
                logger.warning(f'[每日调度] 关闭调度器时出错（已忽略）：{exc}')
        self._scheduler = None
        self._started = False
        self._release_leader_lock()

    # ── 内部 ──

    def _install_exit_hook(self) -> None:
        """挂「先于线程池关闭」的退出钩子，防解释器退出期向已关闭线程池提交任务。

        背景（2026-12-23 实机事故）：`flask run --debug` 的 stat 重载器改文件即 `sys.exit(3)`，
        而 BackgroundScheduler 是 daemon 线程、APScheduler 自身不注册退出钩子。解释器退出时
        `threading._shutdown()` 先跑 `_threading_atexits`（含 `concurrent.futures._python_exit`
        关池），**后**于普通 `atexit`；旧进程在关池后仍活着几分钟，`startup_catch_up` 到点
        触发即抛 `RuntimeError: cannot schedule new futures after shutdown`。
        在 `self._scheduler.start()`（已建好默认 ThreadPoolExecutor、已注册 `_python_exit`）
        之后调 `threading._register_atexit`：利用其 LIFO 顺序，我们的钩子先于关池执行。
        """
        if self._exit_hook is not None:
            return

        def _hook() -> None:
            try:
                self.shutdown(wait=False)
            except Exception:  # noqa: BLE001 - 解释器收尾阶段绝不再向外抛
                pass

        try:
            register = getattr(threading, '_register_atexit', None)
            if register is not None:
                register(_hook)
            else:  # pragma: no cover - 非 CPython 实现兜底
                atexit.register(_hook)
        except RuntimeError:
            # 解释器已置 _SHUTTING_DOWN，拒绝新注册；直接标记停止，不再跑新任务
            self._stopping = True
            return
        self._exit_hook = _hook

    def _uninstall_exit_hook(self) -> None:
        """摘除本实例的退出钩子，避免显式 shutdown 后钩子滞留引用旧实例。"""
        hook, self._exit_hook = self._exit_hook, None
        if hook is None:
            return
        atexits = getattr(threading, '_threading_atexits', None)
        if isinstance(atexits, list):
            # `threading._register_atexit` 用 `functools.partial(func)` 包装后追加
            atexits[:] = [c for c in atexits if getattr(c, 'func', c) is not hook]
        atexit.unregister(hook)

    def _acquire_leader_lock(self) -> bool:
        locked, fd = acquire_lock(self.config.lock_file)
        if not locked:
            logger.info(
                f'[每日调度] {self.config.lock_file.name} 已被其它进程持有，本进程不启动调度器'
                '（同一台机器只跑一份：应用内调度与 `pdm run scheduler-daemon` 二选一即可）'
            )
            return False
        self._lock_fd = fd
        return True

    def _release_leader_lock(self) -> None:
        release_lock(self._lock_fd)
        self._lock_fd = None

    def _build_scheduler(self):
        from apscheduler.schedulers.background import BackgroundScheduler

        return BackgroundScheduler(
            timezone=ZoneInfo(self.config.timezone),
            job_defaults={
                # 同一 job 不并发（净值同步本身也不幂等安全，重复跑纯属浪费请求）
                'max_instances': 1,
                # 错过触发时刻（休眠 / 正好在重启）合并成一次，而不是把错过的每次补跑
                'coalesce': True,
                'misfire_grace_time': MISFIRE_GRACE_SECONDS,
            },
        )

    def _register_jobs(self, scheduler) -> None:
        from apscheduler.triggers.cron import CronTrigger

        tzinfo = ZoneInfo(self.config.timezone)
        for spec in self.config.jobs:
            scheduler.add_job(
                self._run_job,
                trigger=CronTrigger.from_crontab(spec.cron, timezone=tzinfo),
                id=spec.job_name,
                name=f'每日 {spec.job_name}（{spec.description}）',
                args=[spec],
                replace_existing=True,
            )

        # 巡检的注册细节（cron / id / 为何不受休市跳过）在 `local_checks`：本模块只管起停。
        register_checks(scheduler, tzinfo, self.config.checks)

        if self.config.mcp_catalog_enabled:
            scheduler.add_job(
                _run_mcp_catalog_refresh,
                trigger=CronTrigger.from_crontab(self.config.mcp_catalog_cron, timezone=tzinfo),
                id='mcp_catalog',
                name=f'MCP 工具目录刷新（{self.config.mcp_catalog_cron}，agent 工具桥采样）',
                replace_existing=True,
            )

        if self.config.run_on_start:
            # 启动补跑：应用一起就开始更新（当天已过点却没成功时），而不是干等到明天
            run_date = datetime.now(tzinfo) + timedelta(seconds=self.config.startup_delay_seconds)
            scheduler.add_job(
                self._startup_catch_up,
                trigger='date',
                run_date=run_date,
                id='startup_catch_up',
                name='启动补跑（错过的当日任务）',
                replace_existing=True,
            )

    def _run_job(self, spec: DailyJobSpec) -> None:
        if self._stopping:
            return
        if self.config.skip_non_trading_day and is_rest_day():
            if not runs_on_rest_day(spec.job_name):
                logger.info(f'[每日调度] {spec.job_name} 跳过：今天休市（无新数据可抓）')
                return
            # 回补型照跑：补上一个交易日未发布的数据（#2016）；无缺口时是空跑
            logger.info(f'[每日调度] {spec.job_name} 休市日照跑（补上一个交易日的缺口）')

        logger.info(f'[每日调度] 开始 {spec.job_name}（{spec.description}）')
        result = run_sync_job(spec, jitter_seconds=self.config.jitter_seconds)
        status = result.get('status')
        if status == 'success':
            logger.info(f'[每日调度] {spec.job_name} 完成：{result.get("stats")}')
        else:
            logger.warning(f'[每日调度] {spec.job_name} 未成功：status={status} {result.get("error") or ""}')

    def _startup_catch_up(self) -> None:
        if self._stopping:
            return
        # 休市日不再整体跳过：回补型 job 仍要补上一个交易日的缺口（#2016）。
        # 「该补哪些」交给 catch_up_targets 按 runs_on_rest_day 过滤，此处不重复判断。
        now = datetime.now(ZoneInfo(self.config.timezone))
        last_dates = {spec.job_name: last_success_date(spec.job_name) for spec in self.config.jobs}
        due = catch_up_targets(self.config, now, last_dates)
        if not due:
            logger.info('[每日调度] 启动补跑：当日任务均已执行或尚未到点，无需补跑')
            return

        logger.info(f'[每日调度] 启动补跑：{due}（当日已过触发时刻但无成功记录）')
        by_name = {spec.job_name: spec for spec in self.config.jobs}
        for job_name in due:
            self._run_job(by_name[job_name])
            # 两个任务连打不同数据源，之间加随机间隔，避免形成突发请求
            random_gap(label='补跑任务间隔')

    def _log_plan(self) -> None:
        plan = '；'.join(f'{job.id} 下次 {getattr(job, "next_run_time", None)}' for job in self._scheduler.get_jobs())
        logger.info(
            f'[每日调度] 已启动（时区 {self.config.timezone}，抖动窗口 {self.config.jitter_seconds}s，'
            f'休市跳过={self.config.skip_non_trading_day}）：{plan}'
        )


# ── 模块级单例（应用内启动的唯一入口） ──────────────────────────────────

_scheduler: Optional['DailyScheduler'] = None
_scheduler_guard = threading.Lock()


def get_daily_scheduler() -> Optional[DailyScheduler]:
    """取当前进程的调度器实例（未启动返回 None）。"""
    return _scheduler


def start_daily_scheduler(
    config: Optional[DailySchedulerConfig] = None,
    debug: Optional[bool] = None,
) -> Optional[DailyScheduler]:
    """启动进程内每日调度（幂等）。

    Args:
        config: 配置，默认从环境变量装载。
        debug: 调用方的 debug 标记（Flask 传 `app.debug`），用于识别重载父进程；
            传 None 时回退读 `FLASK_DEBUG` 环境变量。

    Returns:
        运行中的调度器实例；未启用 / 不满足启动条件 / 启动失败均返回 None
        ——**调用方无需区分**，这是增强项而非可用性前提。
    """
    global _scheduler
    with _scheduler_guard:
        if _scheduler is not None and _scheduler.running:
            return _scheduler

        try:
            resolved = config or load_config()
            if not should_start(resolved, debug=debug):
                return None
            scheduler = DailyScheduler(resolved)
            if not scheduler.start():
                return None
        except Exception as exc:  # noqa: BLE001 - 调度启动失败绝不阻断应用启动
            logger.exception(f'[每日调度] 启动失败（不影响应用运行）：{exc}')
            return None

        _scheduler = scheduler
        return scheduler


def shutdown_daily_scheduler(wait: bool = False) -> None:
    """停止当前进程的调度器（应用退出时调用；未启动时是 no-op）。"""
    global _scheduler
    with _scheduler_guard:
        if _scheduler is None:
            return
        _scheduler.shutdown(wait=wait)
        _scheduler = None


# ── 运维观测 ────────────────────────────────────────────────────────────


def _is_lock_held(lock_file: Path) -> Optional[bool]:
    """锁文件当前是否被占用（True 占用 / False 空闲 / None 探测失败）。"""
    locked, fd = acquire_lock(lock_file)
    if not locked:
        return True
    release_lock(fd)
    return False


def describe_status(config: Optional[DailySchedulerConfig] = None) -> List[str]:
    """返回人可读的调度状态（`pdm run scheduler --status`）。

    只读：不动数据、不启调度，DB 不可读时降级为提示而不是抛错——「查状态」不应该
    比「跑任务」还脆。
    """
    resolved = config or load_config()
    tzinfo = ZoneInfo(resolved.timezone)
    now = datetime.now(tzinfo)

    held = _is_lock_held(resolved.lock_file)
    lock_state = {True: '运行中（单实例锁被占用）', False: '未运行（单实例锁空闲）', None: '未知（探测失败）'}[held]

    lines = [
        f'开关 {ENV_ENABLED}={resolved.enabled}（测试 / CI 进程会被强制跳过）',
        f'时区 {resolved.timezone}；抖动窗口 {resolved.jitter_seconds}s；'
        f'休市跳过 {resolved.skip_non_trading_day}；启动补跑 {resolved.run_on_start}'
        f'（延迟 {resolved.startup_delay_seconds}s）',
        f'单实例锁 {resolved.lock_file} → {lock_state}',
        f'当前时间 {now:%Y-%m-%d %H:%M:%S}（{"开盘日" if is_trading_day(now.date()) else "休市"}）',
    ]

    try:
        with get_db() as db:
            for spec in resolved.jobs:
                fire = today_fire_time(spec.cron, tzinfo, now)
                last = SyncLog.get_last_sync_time(db, spec.job_name)
                lines.append(
                    f'  · {spec.job_name:<12} cron={spec.cron:<12} '
                    f'今日触发={fire.strftime("%H:%M") if fire else "不触发"} '
                    f'上次成功={last.strftime("%Y-%m-%d %H:%M") if last else "无记录"}  {spec.description}'
                )
            lines.extend(describe_checks(db, resolved.checks, now))
    except Exception as exc:  # noqa: BLE001 - 只读命令，DB 不可用时降级提示
        lines.append(f'  · 读取 sync_logs 失败（数据库不可用？）：{exc}')

    if not resolved.jobs:
        lines.append('  · 没有任何启用的任务（检查 SCHEDULER_*_ENABLED）')
    return lines
