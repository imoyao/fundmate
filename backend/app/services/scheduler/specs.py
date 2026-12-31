# -*- coding: utf-8 -*-
"""每日调度器：作业模板与配置数据类（#1467 / #1934）。"""

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from app.services.scheduler.local_checks import LocalCheckSpec

from .defaults import (
    DEFAULT_ADVISOR_CRON,
    DEFAULT_ADVISOR_NAV_CRON,
    DEFAULT_ASSET_SNAPSHOT_CRON,
    DEFAULT_BLACKHORSE_CANDIDATE_CRON,
    DEFAULT_CAPITAL_FLOW_DAILY_CRON,
    DEFAULT_CONVERTIBLE_BOND_CRON,
    DEFAULT_DIVIDEND_SPLIT_CRON,
    DEFAULT_ETF_INDEX_VALUATION_CRON,
    DEFAULT_ETF_PCF_DAILY_CRON,
    DEFAULT_FUND_DIVIDEND_CRON,
    DEFAULT_FUND_HISTORY_HOLDINGS_CRON,
    DEFAULT_FUND_HOLDING_CRON,
    DEFAULT_FUND_LEADERBOARD_CRON,
    DEFAULT_FUND_MANAGER_CRON,
    DEFAULT_FUND_RISK_EXT_CRON,
    DEFAULT_FUND_SCALE_CRON,
    DEFAULT_FUND_SCALE_HISTORY_CRON,
    DEFAULT_FUND_STYLE_CRON,
    DEFAULT_HK_SECURITY_CRON,
    DEFAULT_INDEX_CATALOG_CRON,
    DEFAULT_INDEX_DAILY_CRON,
    DEFAULT_INDEX_EARNING_FORECAST_CRON,
    DEFAULT_INDEX_VALUATION_CRON,
    DEFAULT_INDEX_WIND_PROFILE_CRON,
    DEFAULT_INDUSTRY_PBROE_CRON,
    DEFAULT_LOCK_FILE,
    DEFAULT_MANAGER_REPORT_HOTSET_CRON,
    DEFAULT_MANAGER_SCORE_PREFETCH_CRON,
    DEFAULT_MANAGER_TENURE_CRON,
    DEFAULT_MARKET_ASSET_DAILY_CRON,
    DEFAULT_NAV_BACKFILL_CRON,
    DEFAULT_NAV_CRON,
    DEFAULT_NT_SIGNAL_CRON,
    DEFAULT_ORPHAN_BACKFILL_CRON,
    DEFAULT_PERIODIC_REVIEW_CRON,
    DEFAULT_POSITION_PRICE_CRON,
    DEFAULT_PRICE_HISTORY_CRON,
    DEFAULT_SIGNAL_ALERT_CRON,
    DEFAULT_STOCK_VALUATION_CRON,
    DEFAULT_TEMPERATURE_CRON,
    DEFAULT_VALUATION_CRON,
    DEFAULT_VALUATION_RECONCILE_CRON,
    DEFAULT_WATCHLIST_ALERT_CRON,
)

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
