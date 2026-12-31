# app/services/sync/orchestrator.py
"""
元数据同步调度器。

职责：
- 注册和管理所有 SyncJob 实例
- 解析同步目标代码列表（CSV / 持仓+自选 / 全量）
- 按依赖顺序执行多个 Job
- 同步前自动备份数据库
- 记录审计日志
"""

import csv
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy.orm import Session

# 项目根目录：从 app 包的物理路径推导
import app
from app.core.config import SYNC__FUND_LIST_SOURCE
from app.core.database import SQLALCHEMY_DATABASE_URL as DB_URL

# 文件锁实现已抽到 core（#1467）：进程内每日调度器与应用启动路径都要用它，
# 留在本模块会让它们为了借锁而连带加载 akshare。此处保留同名导入以兼容既有
# 调用方与测试的 monkeypatch 目标（`app.services.sync.orchestrator.acquire_lock`）。
from app.core.file_lock import acquire_lock
from app.core.symbol_utils import derive_security_type, split_symbol
from app.core.time_utils import as_shanghai, now_shanghai
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem
from app.models.sync_log import SyncLog
from app.services.adapters.advisor_source import AdvisorSourceRegistry
from app.services.adapters.akshare_adapter import AkshareAdapter
from app.services.adapters.eastmoney_adapter import EastmoneyAdapter
from app.services.adapters.eastmoney_security_lookup import EastmoneySecurityLookupAdapter
from app.services.adapters.em_f10_scale import ScaleHistoryAdapter
from app.services.adapters.jiucaishuo_adapter import JiucaishuoAdapter
from app.services.adapters.jsl_bond_adjust_adapter import JslBondAdjustAdapter
from app.services.adapters.manager_history import ManagerHistoryAdapter
from app.services.adapters.manager_tenure import ManagerTenureAdapter
from app.services.adapters.null_adapter import NullAdapter
from app.services.adapters.xalpha_adapter import XalphaAdapter
from app.services.bias.job import BiasJob
from app.services.fund.fund_utils import normalize_fund_code
from app.services.pnl import pnl_snapshot_store
from app.services.price.price_depth import held_symbols
from app.services.sync.jobs.advisor_portfolio_job import AdvisorPortfolioSyncJob
from app.services.sync.jobs.advisor_portfolio_nav_job import AdvisorPortfolioNavSyncJob
from app.services.sync.jobs.amac_institution_job import AmacInstitutionJob
from app.services.sync.jobs.asset_snapshot_job import AssetSnapshotJob
from app.services.sync.jobs.blackhorse_candidate_job import BlackhorseCandidateSyncJob
from app.services.sync.jobs.bond_adjust_log_job import BondAdjustLogSyncJob
from app.services.sync.jobs.capital_flow_daily_job import CapitalFlowDailyJob
from app.services.sync.jobs.channel_link_job import ChannelLinkSyncJob
from app.services.sync.jobs.convertible_bond_job import ConvertibleBondSyncJob
from app.services.sync.jobs.dividend_split_job import DividendSplitSyncJob
from app.services.sync.jobs.etf_index_valuation_job import EtfIndexValuationJob

# ETF 数据连接器批量入库（系统级 Key；走 etf_connectors.invoke_etf）
from app.services.sync.jobs.etf_pcf_daily_job import EtfPcfDailyJob
from app.services.sync.jobs.fund_company_backfill_job import FundCompanyBackfillJob
from app.services.sync.jobs.fund_detail_enrich_job import FundDetailEnrichJob
from app.services.sync.jobs.fund_dividend_job import FundDividendJob
from app.services.sync.jobs.fund_history_holdings_job import FundHistoryHoldingsJob
from app.services.sync.jobs.fund_leaderboard_job import FundLeaderboardSyncJob
from app.services.sync.jobs.fund_list_job import FundListSyncJob
from app.services.sync.jobs.fund_manager_job import FundManagerSyncJob
from app.services.sync.jobs.fund_nav_job import FundNavSyncJob
from app.services.sync.jobs.fund_position_job import FundPositionSyncJob
from app.services.sync.jobs.fund_rating_job import FundRatingSyncJob
from app.services.sync.jobs.fund_risk_ext_job import FundRiskExtJob
from app.services.sync.jobs.fund_risk_metrics_job import FundRiskMetricsSyncJob
from app.services.sync.jobs.fund_scale_history_job import FundScaleHistoryJob
from app.services.sync.jobs.fund_scale_job import FundScaleSyncJob
from app.services.sync.jobs.fund_style_job import FundStyleSyncJob
from app.services.sync.jobs.fund_type_job import FundTypeSyncJob
from app.services.sync.jobs.fund_valuation_reconcile_job import FundValuationReconcileJob
from app.services.sync.jobs.fund_valuation_snapshot_job import FundValuationSnapshotJob
from app.services.sync.jobs.hk_security_job import HKSecuritySyncJob
from app.services.sync.jobs.index_catalog_job import IndexCatalogSyncJob
from app.services.sync.jobs.index_constituent_job import INDEX_TARGETS, IndexConstituentSyncJob
from app.services.sync.jobs.index_daily_job import IndexDailySyncJob
from app.services.sync.jobs.index_earning_forecast_job import IndexEarningForecastJob
from app.services.sync.jobs.index_valuation_job import IndexValuationSyncJob
from app.services.sync.jobs.index_valuation_lg_job import IndexValuationLgSyncJob
from app.services.sync.jobs.index_wind_profile_job import IndexWindProfileSyncJob
from app.services.sync.jobs.industry_pbroe_job import IndustryPbroeSyncJob
from app.services.sync.jobs.manager_history_job import ManagerHistorySyncJob
from app.services.sync.jobs.manager_report_hotset_job import ManagerReportHotsetJob
from app.services.sync.jobs.manager_score_prefetch_job import ManagerScorePrefetchJob
from app.services.sync.jobs.manager_tenure_job import ManagerTenureSyncJob
from app.services.sync.jobs.market_asset_daily_job import MarketAssetDailySyncJob
from app.services.sync.jobs.nav_backfill_job import NavBackfillJob
from app.services.sync.jobs.nt_signal_job import NtSignalJob
from app.services.sync.jobs.orphan_backfill_job import OrphanBackfillJob
from app.services.sync.jobs.periodic_review_job import PeriodicReviewJob
from app.services.sync.jobs.position_price_job import PositionPriceSyncJob
from app.services.sync.jobs.price_history_job import PriceHistorySyncJob
from app.services.sync.jobs.securities_backfill_job import SecuritiesBackfillJob
from app.services.sync.jobs.security_industry_map_job import SecurityIndustryMapSyncJob
from app.services.sync.jobs.stock_list_job import StockListSyncJob
from app.services.sync.jobs.stock_valuation_job import StockValuationSyncJob
from app.services.sync.jobs.strategy_signal_job import StrategySignalJob
from app.services.sync.jobs.watchlist_alert_job import WatchlistAlertJob
from app.services.sync.target_guard import require_targets
from app.services.thermometer.jobs import TemperatureJob

BASE_DIR = Path(app.__path__[0]).parent


# ============================================================
# --full-sync 范围强制校验（#824 / #1776 ④）
# ============================================================

# 这些 Job 属于「逐标的全市场历史回填」型：--full-sync 会触发逐标的全网抓取，
# 数据量大（净值表 868MB 量级）且东财对出口 IP 限流封禁（eastmoney-antiscrape）。
# 它们走 --full-sync 时**必须**带 --targets / --target-file 限定范围，禁止裸 --full-sync。
# 列表型 / 指数型 Job（fund_list / stock_list / index_* / temperature 等）本身是「全市场刷新」，
# 不依赖用户目标池，裸 --full-sync 是其正常模式，不在此限。
SYMBOL_BACKFILL_JOBS = frozenset(
    {
        'fund_nav',
        'price_history',
        'fund_detail_enrich',
        'fund_manager',
        'fund_type',
        'fund_company_backfill',
        'fund_position',
        'fund_history_holdings',
        'fund_style',
        'position_price',
        'dividend_split',
        # #167：风险指标快照也属「逐标的」型——**它不联网**，故不是为了防限流，
        # 而是因为裸 --full-sync 会对全库 3 万只逐只读 3 年净值（十分钟级），
        # 明显不是调用方想要的事。要走全库，显式写 `--targets __full__`。
        'fund_risk_metrics',
        # #2585：下修历史是**逐只一次 HTTP**（集思录 HTML 片段接口）。裸 --full-sync
        # 会对全市场 500+ 只转债各发一次请求，既慢又是限流诱因；显式 --targets 才是
        # 「一次性全市场验证」的正确入口。
        'bond_adjust_log',
        # #1941：季频规模史也是**逐只一次 HTTP**（F10 gmbd）。全库 3 万只 ≈ 3 万次请求，
        # 与 fund_position 同量级 ⇒ 必须按目标池限量，裸 --full-sync 直接拒。
        'fund_scale_history',
        # #4197：历任基金表 B 逐只一次 HTTP（与 manager_tenure 同一出口），全库 26470 只
        # ≈ 7–15 小时且触东财限流；裸 --full-sync 必须拒，按热基金 / 显式 targets 限量。
        'manager_history',
    }
)
# 注意：`fund_leaderboard` 刻意**不在**本集合——它一次 HTTP 整体拉取 13 榜（约 24KB），
# 不含逐标的请求，裸 --full-sync 是其正常模式，不能被 require_full_sync_scope 拦。
# 同理它也不吃 resolve_targets() 的 fund/stock 池（targets 传空）。

# **会改历史价格表**的回填型 job（#1926）——收益日历物化快照的整表作废名单。
#
# 白名单而非「任何 full_sync 都清」：日历只读 `DailyWorth`（fund_nav 写）与
# `PriceHistory`（price_history 写），其余 job 改的是基金资料/持仓/列表，
# 与日历的任何数字都无关，清了只是白重算一遍。
#
# 为什么**只有 full_sync 需要钩子**：日常增量同步写的是「今天 / 近几天」，
# 落在 `pnl_calendar.PRICE_FRESH_DAYS` 新鲜窗内——那些日期**永不物化**，
# 读时恒现算，天然不会有过期行被读出去。而 `--full-sync` 回填的是窗口外的老日期，
# 那些行早已落库，只有整表清才能保证读到的不是回填前的旧值。
PRICE_BACKFILL_JOBS = frozenset({'fund_nav', 'price_history'})

# 周频 job：抓的是**全市场名录**（8000+ / 26000+ 条），业务上一周才变一次，没必要每天全量重抓。
#
# 实测（2026-10-22，run 39797606370）：每日调度在 CI 上 90 分钟被掐，而时间全花在这两个
# 名录 job 上——`stock_list` 29.4 分钟（东财 ETF 名录 502 → 回退同花顺）、`fund_list` 又跑了
# 52 分钟未完；它们当时排在执行计划**最前面**，于是 `fund_nav` / `price_history` /
# `asset_snapshot` 这些「当天必须刷新」的 job 一次都没轮到 ⇒ 用户看到的净值永远是旧值，
# 连「部分完成」都做不到（#1490）。
#
# 判据：距上次**成功**（`sync_logs.status='success'`）不足 N 天即跳过。取 6 而非 7，
# 是因为 CI 起跑有最长约 10 分钟的 jitter，卡 7 天会让「每周一次」漂成 8 天。
# fund_rating（#1440）同判据：晨星评级**月度更新**，日跑是 3MB×365 的无效下载。
WEEKLY_JOB_MIN_INTERVAL_DAYS = 6
WEEKLY_JOBS = ('stock_list', 'fund_list', 'index_catalog', 'fund_rating')


def require_full_sync_scope(job_name: str, full_sync: bool, has_targets: bool) -> None:
    """校验 --full-sync 是否带了范围。

    Args:
        job_name: 目标 Job 名。
        full_sync: 是否全量同步。
        has_targets: 是否提供了 --targets 或 --target-file 范围。

    Raises:
        ValueError: 当 full_sync 且 job 属于 SYMBOL_BACKFILL_JOBS 但无范围时。
    """
    if not full_sync:
        return
    if job_name in SYMBOL_BACKFILL_JOBS and not has_targets:
        raise ValueError(
            f'--full-sync 必须指定范围：用 --targets <code> 或 --target-file <csv> 限定 '
            f"'{job_name}' 的回填标的；禁止裸 --full-sync"
            '（逐标的全市场全量回填会触发数据源封禁且耗时极长）。'
        )


# ============================================================
# 执行计划（顺序即优先级）
# ============================================================


def build_execution_plan(targets: Dict[str, List[str]]) -> List[tuple]:
    """按「当天必须刷新的先跑」排出执行计划（#1490）。

    为什么顺序要这样定：旧顺序把头两个**周频名录 job**（`stock_list` / `fund_list`）放在
    最前面，实测它们吃光 90 分钟预算后，`fund_nav` / `asset_snapshot` 一次都没轮到 ⇒
    用户看到的净值与快照永远是旧值，**连「部分完成」都做不到**。

    分梯队的原则只有一句：**越影响用户当天所见，越靠前**；跑不完就丢队尾的元数据维护。
    （名录类已同时改为周频，见 `WEEKLY_JOBS`——两道保险：常态下它们根本不执行。）

    Args:
        targets: `resolve_targets()` 的结果，含 `fund` / `stock` / `etf` 三个键。

    Returns:
        `[(job_name, job_targets), ...]`，顺序即执行顺序。
    """
    fund_targets = targets.get('fund', [])
    stock_targets = targets.get('stock', [])
    # #1983：场内 ETF 的裸码只进 fund_position / fund_style（抓底层持仓 / 行业配置），
    # 不进 fund_nav / fund_type 等其他 job——它们对 ETF 的既有语义不变。
    etf_targets = targets.get('etf', [])

    return [
        # ── 第一梯队：用户当天就要看的数据 ──
        ('fund_nav', fund_targets),  # 净值增量同步（核心池）
        # 港股名录必须先于行情：price_history 按 securities.symbol 查映射，查不到即跳过。
        ('hk_security', []),
        ('price_history', stock_targets),  # 行情增量同步（核心池）
        ('dividend_split', stock_targets + fund_targets),  # 分红/送股抓取（#1179）
        # #1104：持仓现价回写——必须排在净值/行情之后、资产快照之前：
        # 快照的市值/盈亏读的正是 positions.current_price，顺序错了快照就还是旧价。
        # 不联网（只读库内已确认净值），故无请求风暴风险。
        ('position_price', []),
        # #167：风险指标快照必须排在净值之后（它读的就是 fund_nav 刚落库的序列），
        # 又要排在资产快照之前——快照锁的是「当日状态」，指标是状态的一部分。
        ('fund_risk_metrics', fund_targets),
        # #2225 P1：策略状态跃迁预警（读当日已落库净值 → 写站内提醒 + 状态快照）。
        # 必须排在这里的两个理由：①它读的就是上面刚落库的净值；②它只读净值、不改账面值，
        # 故排在 `asset_snapshot`（锁「当日最终账面值」）之前不会污染快照口径。
        # 一次性进程（CI 的 `pdm run scheduler`）只认这张表——`periodic_review` 当年漏登记
        # 这里，于是「看起来在跑其实没跑」，本 job 两条入口都登记。
        ('strategy_signal', []),
        # 国家队信号订阅（fundfof T+1 外部源 → 站内提醒）：目标池自订阅表，targets 空。
        ('nt_signal', []),
        # 自选提醒扫描（源 CNB #1684）：到价 / 单日跌幅 / 回撤 → 站内提醒。目标池自
        # 家庭表，targets 空；只读行情、不改账面值，故排在 `asset_snapshot` 之前。
        ('watchlist_alert', []),
        # #1182：资产快照落账放本梯队末尾，确保前面的净值/行情已刷新，快照取到最新值
        ('asset_snapshot', []),
        # ── 第二梯队：探市 / 指数快照（读库即回的数据底座）──
        # #1460：探市大类资产日频快照（20 资产 + 债券收益率轨）——每日落库一次，
        # 让 /api/market/overview 读库即回（毫秒级）；无外部目标池依赖，targets 传空。
        ('market_asset_daily', []),
        # 基金池优选：第三方 13 榜单次整体拉取 → fund_leaderboard_snapshots（探市页读库即回）。
        # 无逐标的 HTTP、不吃目标池；排在探市快照梯队即可，失败/关停时读侧标 stale。
        ('fund_leaderboard', []),
        # #2481：行业 PB-ROE 日频快照（一次请求拿申万一级全行业矩阵），落 market_composites。
        ('industry_pbroe', []),
        ('index_daily', ['__full__']),  # 指数日线（万得全A 全量 10 年，#275）
        ('index_constituents', INDEX_TARGETS),  # 指数成分回填（#1286 数据底座）
        # #4035：个股估值快照（Wind 股票域，目标池 active 持仓 ∪ 自选 A 股，job 内过滤只留 A 股）
        ('stock_valuation', stock_targets),
        # 2026-12-18 ETF 数据连接器批量入库：目标池由 job 自策展（限量、不扫全市场），
        # 故 targets 传空；系统 Key 走 resolve_token，与用户上下文彻底分流。
        ('etf_pcf_daily', []),
        ('etf_index_valuation', []),
        ('fund_dividend', []),
        ('index_earning_forecast', []),
        ('fund_risk_ext', []),
        ('capital_flow_daily', []),
        # 2026-12-27 经理评分月度预取（系统 Key，候选自扫 managers，targets 传空）
        ('manager_score_prefetch', []),
        # ── 第三梯队：基金元数据维护（目标池级；缺一天不影响记账准确性）──
        ('fund_detail_enrich', fund_targets),  # 补充基金详情（核心池）
        ('fund_type', fund_targets),  # 回填基金类型（核心池，#1155 根治项）
        # #1286 数据底座：拆成两条成本量级不同的链路（原 fund_meta 一条全干，见 #1403）
        #   fund_scale —— 单次 HTTP 返回全市场列表，§4.3.3 允许全量
        #   fund_position —— 逐只 HTTP（≈1.8s/只），§4.3.3 强制按目标池限量
        ('fund_scale', ['__full__']),
        # #1941：季频规模史（逐只 F10 `gmbd`，按目标池限量）——RF2 规模暴增的输入。
        # 排在 fund_scale 之后：`fund_scale` 是当期快照（单次 HTTP 全市场），本 job 是
        # 时序（逐只）。放目标池级：全量 3 万只 ≈ 3 万次请求（不可接受）。
        ('fund_scale_history', fund_targets),
        # #1440：晨星星级评级——同 fund_scale 的单次全市场列表（§4.3.3 例外），
        # 解析契约与口径实证见 docs/dev/fund-rating-collection.md。
        ('fund_rating', ['__full__']),
        ('fund_position', fund_targets + etf_targets),
        # #4066：历史持仓 / 行业配置只补缺期（先查库、无缺期零请求；与 fund_position 同目标池）
        ('fund_history_holdings', fund_targets + etf_targets),
        # #2478：风格箱与持仓明细同目标池（持仓+自选，含场内 ETF 裸码）；
        # 上游月度更新，job 内按 (fund_code, style_name, stat_date) 去重做增量。
        ('fund_style', fund_targets + etf_targets),
        ('fund_manager', fund_targets),  # 回填基金经理并关联基金公司（核心池）
        # 导入侧观察值 → funds.company_id（不联网、幂等、只填空缺）
        ('fund_company_backfill', []),
        # 孤儿交易回填（#950）：只补 position_id，不碰金额/确认日，故与外部数据源无关；
        # 排在分红拆分之后即可（它自己查库，不依赖任何 target 池）。
        ('orphan_backfill', []),
        ('advisor_portfolio', ['__full__']),  # 投顾组合持仓/调仓回填（#1167）
        # 投顾组合净值序列（详情页走势图）。目标池由 job 自解析为「用户触达的组合」
        # （自选 ∪ 持仓），`__full__` 在这里是「不用外部目标池」而非「全库刷」——
        # 全库 114 个组合逐只打 MCP 属于数据策略明令禁止的静默退化。
        ('advisor_portfolio_nav', ['__full__']),
        # ── 第四梯队：全市场名录（周频，见 WEEKLY_JOBS）──
        ('stock_list', ['__full__']),  # 全量刷新股票列表，不需要目标列表
        ('fund_list', ['__full__']),  # 全量刷新基金列表
        ('index_catalog', ['__full__']),  # 指数名录重建（#1286 聚合搜索底座）
        ('index_wind_profile', ['__full__']),  # 万得系档案（依赖名录先建，排在它之后）
    ]


# ============================================================
# 调度器主体
# ============================================================


class DataSyncOrchestrator:
    """
    元数据同步调度器。

    用法:
        with get_db() as db:
            orch = DataSyncOrchestrator(db)
            orch.run_all_jobs(full_sync=False)
    """

    def __init__(self, db: Session):
        self.db = db
        self.data_sources: Dict[str, Any] = {}
        self.jobs: Dict[str, Any] = {}
        self._register_data_sources()
        self._register_jobs()
        self._register_history_holdings_job()

    # ── 初始化 ──

    def _register_data_sources(self) -> None:
        """注册数据源适配器（硬编码，避免过度配置）"""
        self.data_sources['xalpha'] = XalphaAdapter()
        self.data_sources['akshare'] = AkshareAdapter()
        # #1168：天天基金/东财一等数据源（组合 akshare + xalpha）
        self.data_sources['eastmoney'] = EastmoneyAdapter()

    def _register_jobs(self) -> None:
        """注册所有同步任务，明确指定每个 Job 使用的数据源"""
        self.jobs['stock_list'] = StockListSyncJob(self.data_sources['akshare'], self.db)
        # 名录定向补录：只补「流水里有、名录里没有」的几只，与 stock_list 全量刷新正交
        self.jobs['securities_backfill'] = SecuritiesBackfillJob(EastmoneySecurityLookupAdapter(), self.db)
        # #1168：fund_list 选源可配置（默认 eastmoney），其余 Job 不变
        fund_list_src = SYNC__FUND_LIST_SOURCE
        if fund_list_src not in self.data_sources:
            logger.warning(f'配置的数据源 {fund_list_src} 未注册，回退 akshare')
            fund_list_src = 'akshare'
        self.jobs['fund_list'] = FundListSyncJob(self.data_sources[fund_list_src], self.db)
        # FundDetailEnrichJob 需要两个适配器：akshare 获取详情，xalpha 获取费率
        self.jobs['fund_detail_enrich'] = FundDetailEnrichJob(
            self.data_sources['akshare'], self.data_sources['xalpha'], self.db
        )
        self.jobs['fund_manager'] = FundManagerSyncJob(self.data_sources['akshare'], self.db)
        # #2082：任期只存在于天天基金 F10 经理页，**每只基金一次 HTTP**，故独立成 job，
        # 由调用方按目标池限量传 targets（本 job 不接受"空 targets → 全库"的兜底）。
        # adapter 用 ManagerTenureAdapter 而不是 NullAdapter：它确实在抓上游，
        # sync_logs.data_source 得如实写成 tiantian_f10。
        self.jobs['manager_tenure'] = ManagerTenureSyncJob(ManagerTenureAdapter(), self.db)
        # #4197：F10 表 B（历任基金 × 现任经理）+ 派生公司任职段；同样逐只 HTTP、按目标池限量，
        # 未给 targets 时默认热基金池（不放大全库，见 manager_history_job 模块 docstring）。
        self.jobs['manager_history'] = ManagerHistorySyncJob(ManagerHistoryAdapter(), self.db)
        # 消费导入侧观察值（user 域 fund_company_observations）补 funds.company_id：
        # 纯本地解析、不联网，故 NullAdapter 占位（同 amac_institution 的处理）。
        self.jobs['fund_company_backfill'] = FundCompanyBackfillJob(NullAdapter(), self.db)
        # 孤儿交易回填（#950）：把 position_id IS NULL 的流水按 symbol 身份挂回既有持仓。
        # 纯本地、不联网，NullAdapter 占位；与写入层的货基挂回互补——写入层只在**建仓那一刻**
        # 挂回货基/逆回购，其余标的建仓时不管，孤儿会永久滞留（tech-debt.md §1）。
        self.jobs['orphan_backfill'] = OrphanBackfillJob(NullAdapter(), self.db)
        self.jobs['fund_scale'] = FundScaleSyncJob(self.data_sources['akshare'], self.db)
        # #1440：晨星星级评级（东财评级总汇页，3 年期口径）。同为「单次 HTTP
        # 返回全市场列表」的全量例外，与 fund_scale 并列第三梯队；上游月度
        # 更新，入 WEEKLY_JOBS（日跑是 3MB×365 的无效下载）。
        self.jobs['fund_rating'] = FundRatingSyncJob(self.data_sources['akshare'], self.db)
        self.jobs['fund_position'] = FundPositionSyncJob(self.data_sources['akshare'], self.db)
        # #2478：基金风格箱（韭圈儿免登录 API）。逐只 1 次请求，同 fund_position
        # 按目标池限量；JiucaishuoAdapter 直接实例化（同 manager_tenure 的处理，
        # 不进 data_sources 字典——韭圈儿适配器只服务风格箱/行业恐贪两个消费方）。
        self.jobs['fund_style'] = FundStyleSyncJob(JiucaishuoAdapter(), self.db)
        self.jobs['fund_type'] = FundTypeSyncJob(self.data_sources['akshare'], self.db)
        # 投顾组合：一任务多平台（天天公开接口 + 且慢 MCP，Port 契约见 #1392）。
        # job 不认识具体平台，按 AdvisorPortfolio.platform 从注册表取适配器；
        # 注册表同时充当 SyncJob 的 adapter 槽位（sync_logs 审计读 get_name/get_version）。
        self.jobs['advisor_portfolio'] = AdvisorPortfolioSyncJob(AdvisorSourceRegistry(), self.db)
        # 投顾组合净值序列：与上面同一个注册表（审计槽位复用），但独立 job ——
        # 一个组合一次调用拉十年历史，与「当日快照」的失败面完全不同，混跑会互相拖累。
        self.jobs['advisor_portfolio_nav'] = AdvisorPortfolioNavSyncJob(AdvisorSourceRegistry(), self.db)
        self.jobs['fund_nav'] = FundNavSyncJob(self.data_sources['xalpha'], self.db)
        # #2141：收盘估值定格。天天基金 HTTP 直抓（非 akshare/xalpha 数据源），
        # NullAdapter 占位；目标池吃 fund 池（场外基金裸码），多时点由
        # daily_scheduler 的 cron 驱动，按 (fund_code, est_date) 幂等覆盖。
        self.jobs['fund_valuation_snapshot'] = FundValuationSnapshotJob(NullAdapter(), self.db)
        # #2142：预估→正式对照。纯 DB（读 daily_worth、写 fund_valuation_daily 对照列），
        # 无外部请求，NullAdapter 占位；target_kind=None 全量路径，不入 SYMBOL_BACKFILL_JOBS。
        self.jobs['fund_valuation_reconcile'] = FundValuationReconcileJob(self.db)
        # 净值缺失流水回填：entry_status='pending_nav' 流水等官方净值到位后重算份额/成本。
        # 纯 DB（读 daily_worth、写流水+持仓），NullAdapter 占位；target_kind=None
        # 全量路径（目标池是 pending 流水，job 自扫），不入 SYMBOL_BACKFILL_JOBS。
        self.jobs['nav_backfill'] = NavBackfillJob(self.db)
        self.jobs['price_history'] = PriceHistorySyncJob(self.data_sources['akshare'], self.db)
        self.jobs['index_constituents'] = IndexConstituentSyncJob(self.data_sources['akshare'], self.db)
        # #1285/#1394：指数估值（中证官方：市盈率 / 股息率）
        self.jobs['index_valuation'] = IndexValuationSyncJob(self.data_sources['akshare'], self.db)
        # #1407 拍板：分位基线（乐咕月频滚动 PE，近 5 年）
        self.jobs['index_valuation_lg'] = IndexValuationLgSyncJob(self.data_sources['akshare'], self.db)
        self._register_etf_jobs()
        # #1285 §3.8：跨渠道关联（指数↔ETF，主流宽基白名单）
        self.jobs['channel_link'] = ChannelLinkSyncJob(self.data_sources['akshare'], self.db)
        # #1285/#1393：可转债条款（强赎状态 + 静态条款，akshare 集思录）
        self.jobs['convertible_bond'] = ConvertibleBondSyncJob(self.data_sources['akshare'], self.db)
        # #2585：可转债**下修历史**（逐只一次 HTTP、按目标池限量；手动回填型，
        # 不进每日调度，登记见 daily_scheduler._NOT_SCHEDULED）。
        # 数据源是集思录 HTML 片段接口（免 cookie），故不走 data_sources。
        self.jobs['bond_adjust_log'] = BondAdjustLogSyncJob(JslBondAdjustAdapter(), self.db)
        # #1286：指数名录（聚合搜索可搜索的指数条目，与成分互补）
        self.jobs['index_catalog'] = IndexCatalogSyncJob(self.data_sources['akshare'], self.db)
        # 万得系档案（发布机构/基期/基点/成份数）：取数在 adapter 内直连 Wind 聚合网关，
        # 与 index_daily 的 Wind 路同范式用 NullAdapter 占位；依赖名录（_JOB_ORDER 排在它之后）。
        self.jobs['index_wind_profile'] = IndexWindProfileSyncJob(NullAdapter(), self.db)
        # #1981：个股 / 可转债 → 行业映射（申万宏源全量 31 请求 + 巨潮按 targets 补）。
        # 取数在 services/market/security_industry_map_service 内直连上游（两家**非东财**源），
        # 故与 market_asset_daily 同范式用 NullAdapter 占位。
        self.jobs['security_industry_maps'] = SecurityIndustryMapSyncJob(NullAdapter(), self.db)
        # #275：指数日线点位（万得全A 经韭圈儿公开接口，独立数据源）
        self.jobs['index_daily'] = IndexDailySyncJob(JiucaishuoAdapter(), self.db)
        # #1460：探市大类资产日频快照（数据经 market_service 直连 akshare，不经过 adapter，
        # 故 NullAdapter 占位；落库后 /api/market/overview 由实时现算改为读库组装）
        self.jobs['market_asset_daily'] = MarketAssetDailySyncJob(NullAdapter(), self.db)
        # #2481：行业 PB-ROE 日频快照（韭圈儿免登录 API，一次请求拿全行业矩阵）。
        # 与 market_asset_daily 同范式：数据经 adapter 自取（不走 data_sources），
        # 无外部目标池依赖（targets 传空）；落 market_composites 供探市读库即回。
        self.jobs['industry_pbroe'] = IndustryPbroeSyncJob(JiucaishuoAdapter(), self.db)
        # 基金池优选榜单快照：fundfof.com 免鉴权接口，一次请求换 13 榜（非 akshare/xalpha
        # 数据源，NullAdapter 占位）。整体拉取、不逐标的，target_kind=None、不入
        # SYMBOL_BACKFILL_JOBS；写入按 (board_key, fund_code, as_of) 幂等覆盖。
        self.jobs['fund_leaderboard'] = FundLeaderboardSyncJob(self.db)
        # #3718：黑马经理候选池——本地粗筛后逐人调 fundfof 任期接口（季度刷新），
        # 结果落 blackhorse_candidates 快照；请求路径只读该表。target_kind=None、
        # 不入 SYMBOL_BACKFILL_JOBS（候选池由 job 自己按规模/入行年限粗筛限量）。
        self.jobs['blackhorse_candidate'] = BlackhorseCandidateSyncJob(self.db)
        self.jobs['temperature'] = TemperatureJob(NullAdapter(), self.db)
        # #2494：乖离率（31 个申万一级 + 6 个宽基，**固定清单**）——只注册、不调度。
        # 注册解决两件事：sync_logs 里有自己的一行（此前结果只以一条 summary 挂在
        # temperature 的 errors 里，逐标的明细只能翻日志），以及 `pdm run sync --job bias`
        # 可单独补跑（重跑 temperature 会连带另外 6 个数据源一起打上游）。
        # 刻意不做两件事，缺一条都会退化成事故：
        #   ① 不进 daily_scheduler：日常仍由 TemperatureJob._fetch_data 内联跑一次
        #      （thermometer/jobs.py），同时调度会**同一天算两遍**（每遍 37 × request_interval 3s）；
        #      真要把它变成独立数据源，得先摘掉内联那段并切换探市读库来源——那是另一张卡。
        #   ② 不设目标池：_fetch_data 不消费 targets，按目标池分批会让**每批重算全量**
        #      ⇒ N 批 × 37 次外部请求（东财限流/封禁风险）。CLI 传 targets=None 即单次全量。
        self.jobs['bias'] = BiasJob(NullAdapter(), self.db)
        # AMAC 名录为 HTTP JSON 直抓（非 akshare/xalpha 数据源），NullAdapter 占位；
        # 此前仅 invoke grab.* 通道可达，注册后 pdm run sync --job 亦可直达（#1081 策展应用入口）
        self.jobs['amac_institution'] = AmacInstitutionJob(NullAdapter(), self.db)
        # #1179：分红 / 送股自动抓取（akshare），落库复用 ImportOrchestrator 路径
        self.jobs['dividend_split'] = DividendSplitSyncJob(self.data_sources['akshare'], self.db)
        # 纯本地（零外部请求）的那批 job 单独一组：注册逻辑与「联网抓取型」不同
        # （不吃 resolve_targets()、事务自己管），混在一起会让本函数继续变长。
        self._register_local_jobs()
        self._register_scale_history_job()

    def _register_etf_jobs(self) -> None:
        """注册 ETF 数据连接器批量入库 job（2026-12-18，第一批）。

        数据源是自有 REST 连接器（系统级 Key，走 ``resolve_token``），不是
        akshare/xalpha，故 NullAdapter 占位；目标池由各 job 自策展限量，不扫全市场。
        与 `_register_local_jobs` 同理下沉：避免 `_register_jobs` 继续变厚。
        """
        self.jobs['etf_pcf_daily'] = EtfPcfDailyJob(NullAdapter(), self.db)
        self.jobs['fund_dividend'] = FundDividendJob(NullAdapter(), self.db)
        self.jobs['etf_index_valuation'] = EtfIndexValuationJob(NullAdapter(), self.db)
        # 2026-12-18 第二批：盈利预测 / 第三方风险指标 / 指数资金流，同范式系统 Key + 策展限量
        self.jobs['index_earning_forecast'] = IndexEarningForecastJob(NullAdapter(), self.db)
        self.jobs['fund_risk_ext'] = FundRiskExtJob(NullAdapter(), self.db)
        self.jobs['capital_flow_daily'] = CapitalFlowDailyJob(NullAdapter(), self.db)
        # #4035：个股估值（Wind 股票域 PE/PB + 5 年分位，NullAdapter 占位）；目标池由
        # 调度 target_kind='stock' 注入，requires_targets=True 防空池退化全市场扫描。
        self.jobs['stock_valuation'] = StockValuationSyncJob(NullAdapter(), self.db)
        # 2026-12-27 经理评分批量预取（系统 Key，月度滚动，每日 ≤300 次；额度进 usage_ledger）
        self.jobs['manager_score_prefetch'] = ManagerScorePrefetchJob(NullAdapter(), self.db)

    def _register_local_jobs(self) -> None:
        """注册**纯本地**（零外部请求、不吃目标池）的 job。

        单独成方法的理由（2026-12-01，#2225 P1）：这批 job 的共同点是「自取目标 + 自己
        定事务边界」，与上面按 `data_sources` 分组注册的联网 job 完全不是一回事；
        而 `_register_jobs` 已顶到 `guard_service_size` 的函数行数上限（120），
        新增一条注册就该下沉，而不是把注释压得更短蒙过守卫。
        """
        # #1182：资产快照每日落账（家庭/账户两级，含货基每日收益），无外部数据源
        self.jobs['asset_snapshot'] = AssetSnapshotJob(self.db)
        # #167：风险收益指标日快照（最大回撤 / 本轮回撤 / 夏普族）。纯计算、**不联网** ——
        # 只读 daily_worth + fund_types，故 NullAdapter 占位。落它是为了让「按指标横向筛」
        # 与「回撤序列」可行：逐只现算撑不起全市场排序，且历史不可回溯。
        # 放在净值类 job 之后执行（见 run_all_jobs 的执行顺序）。
        self.jobs['fund_risk_metrics'] = FundRiskMetricsSyncJob(self.db)
        # #1104：持仓现价回写（已确认净值 / 货基面值 → positions.current_price）。
        # 只读库内已有净值、不联网，故 NullAdapter 占位；目标池自持仓表（user 域），
        # 不吃 resolve_targets() 的 fund/stock 池，故入参 targets 被忽略。
        self.jobs['position_price'] = PositionPriceSyncJob(self.db)
        # #875：定期复盘报告（周/月/季/年）生成落账。纯本地计算（复用 pnl 引擎
        # 区间超额 + 品种归因）、零外部请求，NullAdapter 占位；目标池自家庭表，
        # 不吃 resolve_targets()，入参 targets 被忽略。就绪判定在 job 内（最后交易日
        # 净值已落库才生成），挂在 fund_nav（21:30）之后的 cron 见 daily_scheduler。
        self.jobs['periodic_review'] = PeriodicReviewJob(self.db)
        # #2225 P1：策略状态跃迁预警。纯本地（读当日已落库净值 + 持仓），零外部请求，
        # NullAdapter 占位；目标池自 families 表（keyset 分页），不吃 resolve_targets()，
        # 入参 targets 被忽略。事务粒度是**每个家庭一次 commit**——非请求上下文的会话
        # 只关不提交，且一个家庭失败绝不能回滚别家（否则是静默漏报）。
        self.jobs['strategy_signal'] = StrategySignalJob(self.db)
        # 国家队信号订阅：外部 T+1 源（共享拉一次）+ 逐家庭扫描投递，目标池自订阅表，
        # 不吃 resolve_targets()，targets 被忽略；逐家庭独立 commit。
        self.jobs['nt_signal'] = NtSignalJob(self.db)
        # 自选提醒扫描（源 CNB #1684）：纯本地（读库内行情 + 规则）写站内通知，零外部请求；
        # 目标池自家庭表（user 域），不吃 resolve_targets()，targets 被忽略；逐家庭独立
        # commit。此前扫描只挂在 `GET /api/watchlist/alerts/`（前端零调用方）⇒ 永不触发。
        self.jobs['watchlist_alert'] = WatchlistAlertJob(self.db)
        # 港股名录补录：纯本地从 fund_holdings + watchlist 抽港股候选写 securities，
        # 零外部请求、自扫目标池；必须在 price_history 之前有记录（否则港股行情被跳过）。
        self.jobs['hk_security'] = HKSecuritySyncJob(self.db)
        # #4150：经理深度报告热集周重算 + 离线预生成（系统 Key 预算受限、不扣用户配额）
        self.jobs['manager_report_hotset'] = ManagerReportHotsetJob(self.db)

    def _register_scale_history_job(self) -> None:
        """注册季频规模史 job（#1941）：逐只 F10 `gmbd`，按目标池限量。

        **为什么单独一个方法**：`_register_jobs` 已顶到 `guard_service_size` 的函数
        行数上限（120），新增一条注册就该下沉，而不是把注释压得更短蒙过守卫
        （同 `_register_local_jobs` 的既有处理）。

        **adapter 为什么用 `ScaleHistoryAdapter` 而不是 `NullAdapter`**：本 job 确实
        在抓天天基金 F10，`sync_logs.data_source` 得如实写成 `tiantian_f10`
        （同 `manager_tenure` 的取舍）。
        """
        self.jobs['fund_scale_history'] = FundScaleHistoryJob(ScaleHistoryAdapter(), self.db)

    def _register_history_holdings_job(self) -> None:
        """注册历史持仓 / 行业配置只补缺期 job（#4066 后续）。

        同 `_register_scale_history_job` 下沉：`_register_jobs` 已顶到 120 行上限；
        目标池由调度 / CLI 注入，本 job 先查库判定缺期、无缺期零请求。
        """
        self.jobs['fund_history_holdings'] = FundHistoryHoldingsJob(self.data_sources['akshare'], self.db)

    # ── 目标代码解析 ──

    def resolve_targets(self, target_file: Optional[str] = None) -> Dict[str, List[str]]:
        """
        解析本次同步的目标代码列表，按类型分为 'fund' / 'stock' / 'etf'。

        优先级:
            1. 命令行传入的 --target-file CSV 文件
            2. 数据库中的持仓 + 自选标的
            3. 空列表（增量同步在无持仓时会跳过）

        Returns:
            {"fund": [...], "stock": [...], "etf": [...]}

            - 'fund'：裸 6 位基金代码（场外基金，既有语义不变）；
            - 'stock'：带交易所前缀的非基金 symbol（原样保留）。
              场内 ETF 的带前缀符号**也在本池**——`price_history` 靠它同步
              ETF 场内价格，剔除会断行情；
            - 'etf'（#1983）：场内 ETF 的带前缀符号归一化后的**裸 6 位码**，
              只喂给 `fund_position` 抓底层持仓 / 行业配置。裸码形态与
              `fund_holdings.fund_code` / 穿透读侧对齐（读侧从
              `EXCHANGE:SZ159857` 提取裸码 '159857' 与表内 fund_code 对账）。

        为什么 ETF 要同时出现在两个池：两个池的消费方不同——stock 池的
        `price_history` 要带前缀形态，etf 池的 `fund_position` 要裸码形态；
        两侧互不影响，缺任一侧都会断一条链路。
        """
        if target_file:
            codes = self._load_codes_from_csv(target_file)
        else:
            codes = self._load_codes_from_database()

        fund_codes: List[str] = []
        stock_codes: List[str] = []
        etf_codes: List[str] = []
        for c in codes:
            if c.isdigit() and len(c) == 6:
                # 裸 6 位数字：场外基金（既有语义，不变）
                fund_codes.append(c)
                continue
            bare = normalize_fund_code(c)
            market, _ = split_symbol(c)
            if bare and derive_security_type(bare, market) == 'etf':
                # 场内 ETF：带前缀符号原样留 stock 池（行情用），裸码再进
                # etf 池（底层持仓用，见上方 Returns 说明）
                etf_codes.append(bare)
                stock_codes.append(c)
                continue
            stock_codes.append(c)
        return {'fund': fund_codes, 'stock': stock_codes, 'etf': etf_codes}

    def _load_codes_from_csv(self, filepath: str) -> List[str]:
        """
        从 CSV 文件读取目标代码列表。

        CSV 格式要求:
            - 每行一个代码，第一列有效
            - 支持表头行（自动跳过 "code", "代码", "symbol"）
            - 使用 utf-8-sig 编码，兼容 Excel 导出的 BOM 头
        """
        codes = list()
        with open(filepath, encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            for row in reader:
                if not row:
                    continue
                code = row[0].strip().strip('"')
                if not code:
                    continue
                # 跳过表头行
                if code in ('code', '代码', 'symbol'):
                    continue
                codes.append(code)
        logger.info(f'从 CSV 文件读取到 {len(codes)} 个代码')
        return codes

    def _load_codes_from_database(self) -> List[str]:
        """
        从数据库的持仓表、自选表、以及历史流水里提取所有需要同步的代码。
        合并去重后返回。

        数据来源:
            - positions 表：用户实际持有的基金/股票（含已清仓行，见 #2773）
            - watchlist_items 表：用户关注但未持有的标的
            - transactions 表：**持有过**的场内标的（#2859）
        """

        codes = set()

        # 持仓标的
        # ⚠️ 不要加 ownership_status 过滤（#2773）：清仓行因 #2343「清仓不删行」仍留在表里，
        # 而「清仓后涨跌幅」要求清仓标的的净值继续被拉取。加一句
        # filter(Position.ownership_status == 'active') 会让该指标静默退化成 no_nav_after
        # ——不报错、不告警。守卫：tests/services/sync/test_sync_pool_includes_cleared.py
        positions = self.db.query(Position.symbol).distinct().all()
        for (symbol,) in positions:
            if symbol:
                codes.add(symbol)

        # 自选标的
        watchlist = self.db.query(WatchlistItem.symbol).distinct().all()
        for (symbol,) in watchlist:
            if symbol:
                codes.add(symbol)

        # 持有过、但持仓行已经不在了的场内标的（#2859）
        #
        # WHY：前两个来源都是**当前**的行。#2343（2026-10-18）之前清仓走的是
        # `db.delete(position)`，行被物理删除；流水不级联、仍在库里，于是标的
        # 两张表都不在 ⇒ 永远进不了同步 ⇒ 永远零行情，产品详情页是空图。
        # 本机实测 143 个场内标的零行情、其中 136 个不在池，637 条流水 position_id
        # 悬空。真相源取流水（清仓周期页同源），口径见 price_depth.held_symbols。
        # 守卫：tests/services/sync/test_sync_pool_includes_held.py
        for symbol in held_symbols(self.db):
            codes.add(symbol)

        logger.info(f'从数据库提取到 {len(codes)} 个目标代码')
        return list(codes)

    # ── 数据库备份 ──

    def _backup_database(self) -> None:
        """
        同步前自动备份数据库。
        根据 DB_URL 自动选择备份方式：
            - SQLite: 复制 .db 文件
            - PostgreSQL: 调用 pg_dump
            - MySQL: 调用 mysqldump
        备份保留最近 7 个。
        """
        backup_dir = BASE_DIR / 'data' / 'backups'
        backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = now_shanghai().strftime('%Y%m%d_%H%M%S')
        db_url = DB_URL

        if db_url.startswith('sqlite'):
            self._backup_sqlite(db_url, backup_dir, timestamp)
        elif db_url.startswith('postgresql'):
            self._backup_postgresql(db_url, backup_dir, timestamp)
        elif db_url.startswith('mysql'):
            self._backup_mysql(db_url, backup_dir, timestamp)
        else:
            logger.warning(f'不支持的数据库类型，跳过备份: {db_url.split(":")[0]}')

    def _backup_sqlite(self, db_url: str, backup_dir: Path, timestamp: str) -> None:
        """SQLite 文件级备份"""
        # 去掉 "sqlite:///" 前缀，得到文件路径
        if db_url.startswith('sqlite:///'):
            db_path = Path(db_url[10:])
            if not db_path.is_absolute():
                db_path = BASE_DIR / db_path
        else:
            db_path = Path(db_url)

        if not db_path.exists():
            logger.warning(f'SQLite 数据库文件不存在: {db_path}')
            return

        backup_path = backup_dir / f'showbuy_backup_{timestamp}.db'
        shutil.copy2(db_path, backup_path)
        logger.info(f'SQLite 备份完成: {backup_path}')
        self._rotate_backups(backup_dir, 'showbuy_backup_*.db')

    def _backup_postgresql(self, db_url: str, backup_dir: Path, timestamp: str) -> None:
        """PostgreSQL 逻辑备份"""
        if not shutil.which('pg_dump'):
            logger.warning('pg_dump 未安装，跳过备份')
            return
        backup_path = backup_dir / f'showbuy_backup_{timestamp}.sql'
        try:
            subprocess.run(['pg_dump', db_url, '-f', str(backup_path)], check=True, capture_output=True, timeout=300)
            logger.info(f'PostgreSQL 备份完成: {backup_path}')
            self._rotate_backups(backup_dir, 'showbuy_backup_*.sql')
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            logger.warning(f'pg_dump 备份失败: {e}')

    def _backup_mysql(self, db_url: str, backup_dir: Path, timestamp: str) -> None:
        """MySQL 逻辑备份"""
        if not shutil.which('mysqldump'):
            logger.warning('mysqldump 未安装，跳过备份')
            return
        backup_path = backup_dir / f'showbuy_backup_{timestamp}.sql'
        try:
            subprocess.run(
                ['mysqldump', f'--result-file={backup_path}', db_url], check=True, capture_output=True, timeout=300
            )
            logger.info(f'MySQL 备份完成: {backup_path}')
            self._rotate_backups(backup_dir, 'showbuy_backup_*.sql')
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            logger.warning(f'mysqldump 备份失败: {e}')

    @staticmethod
    def _rotate_backups(backup_dir: Path, pattern: str, keep: int = 7) -> None:
        """清理旧备份，只保留最近 keep 个"""
        backups = sorted(backup_dir.glob(pattern))
        for old in backups[:-keep]:
            old.unlink()

    # ── Job 执行 ──

    def run_job(self, job_name: str, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        """执行单个同步任务。

        Args:
            job_name: 任务名（如 'fund_nav'）；targets 为目标代码列表（可选，用于分层同步）

        Returns:
            包含 status 和 stats 的结果字典
        """
        if job_name not in self.jobs:
            raise ValueError(f'未知任务: {job_name}')

        job = self.jobs[job_name]
        require_targets(job_name, getattr(job, 'requires_targets', False), targets)
        logger.info(f'开始执行 {job_name} (全量={full_sync}, 目标数={len(targets) if targets else "全部"})')

        # 注入目标代码列表
        if targets:
            job.target_file_codes = targets

        result = job.run(full_sync, targets=targets)
        # `snapshot_time` 可能仍是 None：覆写 `run()` 的子类若在早退路径漏赋值，
        # 这里会 `datetime - None` 抛 TypeError，把「显式跳过」变成 CLI 非零退出
        # （#870 实测）。与 `_save_error_sync_log` 同口径降级为 now——
        # 「跳过」的 duration 记 0 秒是准确的，不该让审计链路把 job 结果吃掉。
        now = now_shanghai()
        result['duration'] = (now - (job.snapshot_time or now)).total_seconds()
        self._save_sync_log_with_fallback(job_name, result, full_sync)
        # 价格历史回填后整表作废物化快照（#1926）。
        #
        # 位置在审计落库**之后**且**自行 commit**：审计那步遇异常会 rollback，
        # 把作废挂在它前面会让「回填成功但缓存没清」静默发生——那正是物化最危险
        # 的失败形态（读到回填前的旧值，且不报任何错）。作废只删行、可重复执行，
        # 单独提交的代价是零。
        if full_sync and job_name in PRICE_BACKFILL_JOBS:
            purged = pnl_snapshot_store.purge_all(self.db)
            self.db.commit()
            if purged:
                logger.info(f'[{job_name}] 全量回填完成，作废收益日历物化快照 {purged} 行（#1926）')
        return result

    def _save_sync_log_with_fallback(self, job_name: str, result: Dict[str, Any], full_sync: bool) -> None:
        """审计落库必须「无论 job 结果如何都留下痕迹」（#1550）。

        `job.run()` 正常返回**不代表 Session 健康**：批量写入在 flush 阶段失败
        （如 UNIQUE 冲突）会把 Session 留在必须先 rollback 的状态，此时
        `_save_sync_log` 的 `commit()` 直接抛 PendingRollbackError。

        旧行为下这个异常会冒泡出 `run_job`，而 `daily_scheduler.run_sync_job`
        只做 `logger.exception` 吞掉——`sync_logs` 里连一行都没有。后果实测：
        fund_nav 自 2026-08-14（id=128）起静默失败整整一个月，只能在 CMD 里看见，
        且因为 `SyncLog.get_last_sync_time` 只认 status='success'，增量起点被永久
        钉死在同一天，永远无法自愈。

        因此：先 rollback 重写一次；仍失败则降级为最小字段的 error 记录，
        宁可丢字段也不能丢「这个 job 跑过且失败了」这件事。
        """
        try:
            self._save_sync_log(job_name, result, full_sync)
            return
        except Exception as exc:  # noqa: BLE001 - 审计失败不得冒泡
            logger.warning(f'{job_name} 审计落库失败（{exc}），rollback 后重试一次')
            self.db.rollback()

        try:
            self._save_sync_log(job_name, result, full_sync)
        except Exception as exc:  # noqa: BLE001 - 同上
            logger.exception(f'{job_name} 审计落库二次失败，降级为最小记录（原始错误: {exc}）')
            self._save_error_sync_log(job_name, full_sync, exc, status=str(result.get('status', 'error')))

    def _skip_if_recent(self, job_name: str) -> Optional[Dict[str, Any]]:
        """周频 job 距上次成功不足 N 天 ⇒ 返回「跳过」结果；否则返回 None（照常执行）。

        只认 `sync_logs.status == 'success'`：失败的那次不该计入频控，否则
        「昨天失败、今天该重试」会被当成「刚跑过」而**永久跳过** —— 那等于把
        一个会自愈的 job 变成死的。

        `started_at` 读回来是 naive 的东八区墙钟时间，与 `now_shanghai()` 直接相减会
        抛 TypeError（同 #1793 的形态），故两侧都过 `as_shanghai`。
        """
        if job_name not in WEEKLY_JOBS:
            return None
        last = SyncLog.get_last_sync_time(self.db, job_name)
        if last is None:
            return None
        elapsed_days = (now_shanghai() - as_shanghai(last)).total_seconds() / 86400
        if elapsed_days < WEEKLY_JOB_MIN_INTERVAL_DAYS:
            return {
                'job_name': job_name,
                'status': 'skipped',
                'reason': (f'周频 job：距上次成功 {elapsed_days:.1f} 天，未到 {WEEKLY_JOB_MIN_INTERVAL_DAYS} 天'),
                'stats': {'last_success_at': last.isoformat()},
                'duration': 0.0,
            }
        logger.info(f'{job_name} 距上次成功 {elapsed_days:.1f} 天 ≥ {WEEKLY_JOB_MIN_INTERVAL_DAYS} 天，本次执行')
        return None

    def _execute_job(self, job_name: str, full_sync: bool, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        执行单个 Job 并处理异常。
        单个 Job 失败不中断后续 Job。

        Returns:
            结果字典。如果失败，status 为 'error'。
        """
        try:
            result = self.run_job(job_name, full_sync, targets=targets)
            if result['status'] != 'success':
                logger.error(f'任务 {job_name} 失败（状态：{result["status"]}），继续执行下一个任务')
            else:
                logger.info(f'任务 {job_name} 完成')
            return result
        except Exception as e:
            logger.exception(f'任务 {job_name} 异常: {e}，继续执行下一个任务')
            # 异常路径同样落一条审计行（#1402）。
            # run_job 只在 job.run **正常返回**之后才调 _save_sync_log；一旦抛异常，
            # sync_logs 全链路无记录，「某 job 到底跑没跑过、失败在哪一步」无法回答。
            self._save_error_sync_log(job_name, full_sync, e)
            return {'job_name': job_name, 'status': 'error', 'error': str(e)}

    def run_all_jobs(self, full_sync: bool = False, target_file: Optional[str] = None) -> Dict[str, Any]:
        """
        按依赖顺序执行所有同步任务。

        执行顺序由 `build_execution_plan()` 决定——**顺序即优先级**：当天必须刷新的
        净值/行情/快照排第一梯队，全市场名录（周频）排最后（#1490）。

        单实例锁保证同时只有一个同步进程运行。
        """
        lock_file = BASE_DIR / 'data' / 'sync.lock'
        locked, fd = acquire_lock(lock_file)
        if not locked:
            raise RuntimeError('另一个同步进程正在运行')

        try:
            self._backup_database()

            # 解析目标代码列表
            targets = self.resolve_targets(target_file)
            execution_plan = build_execution_plan(targets)

            results = {}
            for job_name, job_targets in execution_plan:
                if job_name not in self.jobs:
                    continue
                # full_sync 是显式回填，不受周频频控约束（运维要能强制重抓）
                skipped = None if full_sync else self._skip_if_recent(job_name)
                if skipped is not None:
                    logger.info(f'跳过 {job_name}：{skipped["reason"]}')
                    results[job_name] = skipped
                    continue
                results[job_name] = self._execute_job(job_name, full_sync, job_targets)
            return results
        finally:
            if fd is not None:
                os.close(fd)
            lock_file.unlink(missing_ok=True)

    # ── 审计日志 ──

    def _save_sync_log(self, job_name: str, result: Dict[str, Any], full_sync: bool) -> None:
        """将同步结果写入 sync_logs 表"""
        job = self.jobs[job_name]
        now = now_shanghai()
        log_entry = SyncLog(
            job_name=job_name,
            status=result.get('status', 'unknown'),
            full_sync=full_sync,
            stats=str(result.get('stats', {})),
            error_detail=str(result.get('stats', {}).get('errors', [])),
            data_source=job.adapter.get_name(),
            data_source_version=job.adapter.get_version(),
            # started_at 是 NOT NULL：子类覆写 run() 时漏赋 snapshot_time 会让这里
            # 抛 IntegrityError，随之触发 run_job 的「审计降级重写」，多打一轮 warning
            # 并可能把正常的 success 行降级成 error 行。与 _save_error_sync_log 同口径。
            started_at=job.snapshot_time or now,
            finished_at=now,
            duration_seconds=result.get('duration', 0),
        )
        self.db.add(log_entry)
        self.db.commit()

    def _save_error_sync_log(self, job_name: str, full_sync: bool, error: Exception, status: str = 'error') -> None:
        """异常路径的审计落库（#1402）。

        与 `_save_sync_log` 的关键差别：本方法必须在「job 没跑完」时也安全，因此
        全程防御式取值：

        - `job.snapshot_time` 可能仍是 `None`（未进入 `run()` 就炸），而 `started_at`
          列是 NOT NULL，照抄 `_save_sync_log` 会再抛一次；
        - `self.jobs[job_name]` 可能根本不存在（`run_job` 对未知任务名抛 ValueError），
          用下标访问会把原始异常替换成 KeyError；
        - 审计写入本身失败绝不能向上抛——本方法存在的意义是「让失败可见」，
          若它自己炸掉，调用方正在冒泡的原始异常就被掩盖了。

        `status` 默认 `'error'`（调用方是「job 抛异常」）；`run_job` 的审计降级路径
        会传入 job 真实终态（如 `manual_intervention`），避免把「跑完了但失败」
        误记成「没跑完」。
        """
        job = self.jobs.get(job_name)
        now = now_shanghai()
        started_at = getattr(job, 'snapshot_time', None) or now
        try:
            log_entry = SyncLog(
                job_name=job_name,
                status=status,
                full_sync=full_sync,
                stats=None,
                error_detail=str(error),
                data_source=(job.adapter.get_name() if job is not None else None),
                data_source_version=(job.adapter.get_version() if job is not None else None),
                started_at=started_at,
                finished_at=now,
                duration_seconds=(now - started_at).total_seconds(),
            )
            self.db.add(log_entry)
            self.db.commit()
            logger.info(f'已为异常任务 {job_name} 写入 sync_logs（status=error）')
        except Exception:
            # 回滚并把自身异常降级为日志，保住调用方正在冒泡的原始异常
            self.db.rollback()
            logger.exception(f'写入 {job_name} 失败审计日志时出错（已忽略，不影响主流程）')
