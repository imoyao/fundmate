# -*- coding: utf-8 -*-
"""本机每日调度器（#1467）单测。

覆盖：配置解析 / 启动判定（测试·CI·重载父进程）/ 交易日跳过 / 启动补跑 / 单实例锁 /
任务执行时「目标池必须传下去」。**全部离线**：编排器一律替换为替身，不碰任何数据源。
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

import app.services.scheduler as ds

TZ = ZoneInfo('Asia/Shanghai')

# 固定日期，避免用例随「跑测试那天」漂移：
# 2026-09-14 是周一（开盘日），2026-09-12 是周六（休市），2026-10-01 是法定节假日。
MONDAY = date(2026, 9, 14)
SATURDAY = date(2026, 9, 12)
NATIONAL_DAY = date(2026, 10, 1)


def _config(**overrides) -> ds.DailySchedulerConfig:
    """构造测试配置（默认两个任务、不抖动、不需要真实数据库）。"""
    base = {
        'enabled': True,
        'timezone': 'Asia/Shanghai',
        'jobs': (
            ds.DailyJobSpec('temperature', '0 20 * * *', None, '温度计'),
            ds.DailyJobSpec('fund_nav', '30 21 * * *', 'fund', '净值'),
        ),
        'jitter_seconds': 0,
        'skip_non_trading_day': True,
        'run_on_start': False,
        'startup_delay_seconds': 180,
        # MCP 目录刷新默认关：job 注册测试钉的是编排器 job 全集，B2 的轻量 cron 单独测
        'mcp_catalog_enabled': False,
    }
    base.update(overrides)
    return ds.DailySchedulerConfig(**base)


@pytest.fixture(autouse=True)
def _reset_singleton():
    """用例之间清掉模块级单例，避免上一个用例启动的调度器泄漏到下一个。"""
    yield
    ds.shutdown_daily_scheduler(wait=False)
    ds.service._scheduler = None


# ── 配置解析 ────────────────────────────────────────────────────────────


class TestLoadConfig:
    def test_default_is_disabled_with_full_job_list(self):
        cfg = ds.load_config({})
        # 必须显式打开：否则 conftest 每个用例都会 create_app()，测试里就会真的起抓取线程
        assert cfg.enabled is False
        # 末四项是 #1934 补进本机调度的（此前它们只注册在编排器里，从未自动跑过），
        # 末项 orphan_backfill 是 #950 新增的孤儿交易回填
        assert cfg.job_names() == [
            'temperature',
            'fund_nav',
            'fund_valuation_snapshot',
            'fund_valuation_reconcile',
            'nav_backfill',
            # 港股名录补录：本地零请求，必须早于 price_history（按 securities.symbol 查映射）
            'hk_security',
            'price_history',
            'index_daily',
            # 万得系指数档案（月度）：补详情页「发布日期/样本数」空壳
            'index_wind_profile',
            # #3817：指数名录整体重建（月度），搜索/自选/详情页的引用底座
            'index_catalog',
            'position_price',
            'advisor_portfolio',
            # #2817：投顾组合净值序列（详情页走势底数），紧跟持仓快照之后
            'advisor_portfolio_nav',
            'fund_position',
            # #4066：历史持仓 / 行业配置只补缺期（月度低频，与 fund_position 同目标池）
            'fund_history_holdings',
            'fund_style',
            'market_asset_daily',
            # 基金池优选：第三方 13 榜整体拉取，不吃 fund/stock 目标池
            'fund_leaderboard',
            'industry_pbroe',
            'index_valuation',
            # #4035：个股估值快照（Wind 股票域，目标池 active 持仓 ∪ 自选 A 股）
            'stock_valuation',
            # 2026-12-18 ETF 连接器第一批批量入库
            'etf_pcf_daily',
            'etf_index_valuation',
            'fund_dividend',
            # 2026-12-18 ETF 连接器第二批批量入库
            'index_earning_forecast',
            'fund_risk_ext',
            'capital_flow_daily',
            'convertible_bond',
            'dividend_split',
            'orphan_backfill',
            # #875：定期复盘报告（周/月/季/年）——只读净值、不写账面值，排在快照之前
            'periodic_review',
            # #2225 P1：纯本地 job，读当日净值写站内提醒，必须早于资产快照拍板
            'strategy_signal',
            # 国家队信号订阅：外部 T+1 源 → 站内提醒，排在快照之前
            'nt_signal',
            # 源 CNB #1684：自选提醒扫描（此前只挂 GET 端点、前端零调用方 ⇒ 永不触发）
            'watchlist_alert',
            # #3716：基金经理画像三项季度回填（各自 env 开关，默认启用；排在快照之前）
            'fund_manager',
            'fund_scale',
            # #1941：季频规模史（持仓∪自选池逐只 F10，限量；独立开关，默认启用）
            'fund_scale_history',
            'manager_tenure',
            # #3718：黑马候选池季度预计算（独立开关，默认启用；排在快照之前）
            'blackhorse_candidate',
            # 2026-12-27 经理评分月度预取（华泰系统 Key，每日≤400 次，排快照之前）
            'manager_score_prefetch',
            # #4150 经理报告热集周重算 + 离线预生成（动态表，系统 Key 预算受限）
            'manager_report_hotset',
            # #2132 / D63：资产快照纳回本机每日调度（此前只靠用户行为触发），排最后
            'asset_snapshot',
        ]
        assert cfg.timezone == ds.DEFAULT_TIMEZONE
        assert cfg.skip_non_trading_day is True
        assert cfg.run_on_start is True
        assert cfg.startup_delay_seconds == ds.DEFAULT_STARTUP_DELAY_SECONDS
        # B2：MCP 目录刷新默认开（env 可关），默认 cron 每日 08:40
        assert cfg.mcp_catalog_enabled is True
        assert cfg.mcp_catalog_cron == ds.DEFAULT_MCP_CATALOG_CRON
        env_cfg = ds.load_config({'SCHEDULER_MCP_CATALOG_ENABLED': '0', 'SCHEDULER_MCP_CATALOG_CRON': '10 9 * * *'})
        assert env_cfg.mcp_catalog_enabled is False
        assert env_cfg.mcp_catalog_cron == '10 9 * * *'
        crons = {spec.job_name: spec.cron for spec in cfg.jobs}
        assert crons['temperature'] == ds.DEFAULT_TEMPERATURE_CRON
        assert crons['fund_nav'] == ds.DEFAULT_NAV_CRON
        assert crons['fund_valuation_snapshot'] == ds.DEFAULT_VALUATION_CRON
        assert crons['fund_valuation_reconcile'] == ds.DEFAULT_VALUATION_RECONCILE_CRON
        assert crons['nav_backfill'] == ds.DEFAULT_NAV_BACKFILL_CRON
        assert crons['price_history'] == ds.DEFAULT_PRICE_HISTORY_CRON
        assert crons['index_daily'] == ds.DEFAULT_INDEX_DAILY_CRON
        assert crons['index_wind_profile'] == ds.DEFAULT_INDEX_WIND_PROFILE_CRON
        assert crons['index_catalog'] == ds.DEFAULT_INDEX_CATALOG_CRON
        assert crons['position_price'] == ds.DEFAULT_POSITION_PRICE_CRON
        assert crons['advisor_portfolio'] == ds.DEFAULT_ADVISOR_CRON
        assert crons['advisor_portfolio_nav'] == ds.DEFAULT_ADVISOR_NAV_CRON
        assert crons['fund_position'] == ds.DEFAULT_FUND_HOLDING_CRON
        assert crons['fund_history_holdings'] == ds.DEFAULT_FUND_HISTORY_HOLDINGS_CRON
        assert crons['fund_style'] == ds.DEFAULT_FUND_STYLE_CRON
        assert crons['market_asset_daily'] == ds.DEFAULT_MARKET_ASSET_DAILY_CRON
        assert crons['fund_leaderboard'] == ds.DEFAULT_FUND_LEADERBOARD_CRON
        assert crons['industry_pbroe'] == ds.DEFAULT_INDUSTRY_PBROE_CRON
        assert crons['index_valuation'] == ds.DEFAULT_INDEX_VALUATION_CRON
        assert crons['convertible_bond'] == ds.DEFAULT_CONVERTIBLE_BOND_CRON
        assert crons['dividend_split'] == ds.DEFAULT_DIVIDEND_SPLIT_CRON
        assert crons['orphan_backfill'] == ds.DEFAULT_ORPHAN_BACKFILL_CRON
        assert crons['strategy_signal'] == ds.DEFAULT_SIGNAL_ALERT_CRON
        assert crons['manager_score_prefetch'] == ds.DEFAULT_MANAGER_SCORE_PREFETCH_CRON
        assert crons['manager_report_hotset'] == ds.DEFAULT_MANAGER_REPORT_HOTSET_CRON
        assert crons['asset_snapshot'] == ds.DEFAULT_ASSET_SNAPSHOT_CRON
        # 顺序即依赖（#1104）：现价回写读的是净值 job 刚落库的 daily_worth、
        # 以及场内日线 job 刚落库的 price_history.close，早于两者会写到旧口径。
        names = cfg.job_names()
        assert names.index('fund_nav') < names.index('position_price')
        assert names.index('price_history') < names.index('position_price')
        # 孤儿回填（#950）必须排在 fund_position 之后：它按身份把孤儿流水挂回持仓，
        # 看到的是当天最终状态。排在 fund_position 之前会因「持仓尚未建好」，
        # 把本可挂上的流水继续留在孤儿态——而那正是本 job 要消灭的东西。
        # #2132 / D63 后它**不再排最后**：资产快照（23:45）要拍「当日收盘后的账面值」，
        # 必须晚于孤儿挂回（23:30，影响类现金与总资产）——故末位换成快照。
        assert names.index('orphan_backfill') < names.index('asset_snapshot')
        assert names.index('asset_snapshot') == len(names) - 1

    def test_fund_position_is_weekly_not_daily(self):
        """回归（#870）：持仓是季报数据，日变更量为 0——必须是每周，不能是每日。

        每日跑 133 只 × 2 次外部请求既无新数据，又叠加东财限流风险（#1403 的原始形态）。
        同时锁死「星期用英文缩写」这一点：APScheduler 的 day_of_week 是 0=周一，
        与 crontab 的 0=周日相反，写成数字会静默排到错的那一天。
        """
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from apscheduler.triggers.cron import CronTrigger

        cfg = ds.load_config({})
        spec = next(s for s in cfg.jobs if s.job_name == 'fund_position')
        tz = ZoneInfo(cfg.timezone)
        trigger = CronTrigger.from_crontab(spec.cron, timezone=tz)
        # 2026-09-30 是周三 → 下一次触发应落在下周一（10-05）23:00
        fire = trigger.get_next_fire_time(None, datetime(2026, 9, 30, 23, 30, tzinfo=tz))
        assert fire.strftime('%a') == 'Mon'
        assert (fire.hour, fire.minute) == (23, 0)

    def test_fund_style_is_monthly_not_daily(self):
        """回归（#2478）：风格箱上游按月更新（月末点 + 当月最新点），日变更量为 0。

        必须是**每月一次**：每日跑既无新数据，又白占上游请求配额（逐只 1 请求/只）。
        选 2 日而非 1 日：上游当月首个时点约月中刷新，1 日跑会系统性漏掉当月新点。
        """
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from apscheduler.triggers.cron import CronTrigger

        cfg = ds.load_config({})
        spec = next(s for s in cfg.jobs if s.job_name == 'fund_style')
        tz = ZoneInfo(cfg.timezone)
        trigger = CronTrigger.from_crontab(spec.cron, timezone=tz)
        # 2026-10-05 周一 → 下一次触发应落在 11 月 2 日 22:30（非次日）
        fire = trigger.get_next_fire_time(None, datetime(2026, 10, 5, 22, 35, tzinfo=tz))
        assert (fire.month, fire.day) == (11, 2)
        assert (fire.hour, fire.minute) == (22, 30)

    def test_position_price_job_has_no_target_kind(self):
        """现价回写的目标池是**持仓表本身**（user 域），不是 fund/stock 代码池。

        套成 'fund' 会拿到「持仓+自选」的基金代码列表，与本 job 的语义无关；
        本 job 只读库内净值、不联网，targets 一律忽略。
        """
        cfg = ds.load_config({})
        spec = next(s for s in cfg.jobs if s.job_name == 'position_price')
        assert spec.target_kind is None

    def test_advisor_job_has_no_target_kind(self):
        """投顾 job 的目标池是「组合代码」，不能套 fund/stock/etf。

        resolve_targets() 产 fund/stock/etf 三类；这里 target_kind 必须为 None，
        让 job 内部 _resolve_targets 回退库内全部在售组合。套成 'fund' 会拿到空列表，
        而该 job 空目标不报错，结果是「每天记一条 success 但什么都没同步」的静默空跑。
        """
        cfg = ds.load_config({})
        spec = next(s for s in cfg.jobs if s.job_name == 'advisor_portfolio')
        assert spec.target_kind is None
        # #2817：净值序列同理，目标池由 job 自解析为「用户触达」的组合
        nav_spec = next(s for s in cfg.jobs if s.job_name == 'advisor_portfolio_nav')
        assert nav_spec.target_kind is None

    def test_advisor_job_can_be_disabled_alone(self):
        cfg = ds.load_config({ds.ENV_ENABLED: 'true', ds.ENV_ADVISOR_ENABLED: '0'})
        assert cfg.job_names() == [
            'temperature',
            'fund_nav',
            'fund_valuation_snapshot',
            'fund_valuation_reconcile',
            'nav_backfill',
            # 港股名录补录：自有开关，关 advisor 不影响它；早于 price_history
            'hk_security',
            'price_history',
            'index_daily',
            # 万得系指数档案：自有开关，不随 index_daily 一起关
            'index_wind_profile',
            # #3817：指数名录整体重建（月度），搜索/自选/详情页的引用底座
            'index_catalog',
            'position_price',
            # #2817：净值序列是**独立 job**，关掉 advisor_portfolio 不影响它
            'advisor_portfolio_nav',
            'fund_position',
            # #4066：历史持仓补缺有独立开关，关 advisor 不影响它
            'fund_history_holdings',
            'fund_style',
            'market_asset_daily',
            # 基金池优选：第三方 13 榜整体拉取，不吃 fund/stock 目标池
            'fund_leaderboard',
            'industry_pbroe',
            'index_valuation',
            # #4035：个股估值快照（Wind 股票域，目标池 active 持仓 ∪ 自选 A 股）
            'stock_valuation',
            # 2026-12-18 ETF 连接器第一批批量入库
            'etf_pcf_daily',
            'etf_index_valuation',
            'fund_dividend',
            # 2026-12-18 ETF 连接器第二批批量入库
            'index_earning_forecast',
            'fund_risk_ext',
            'capital_flow_daily',
            'convertible_bond',
            'dividend_split',
            'orphan_backfill',
            # #875：独立 job，关掉 advisor_portfolio 不影响它
            'periodic_review',
            # #2225 P1：纯本地 job，读当日净值写站内提醒，必须早于资产快照拍板
            'strategy_signal',
            'nt_signal',
            'watchlist_alert',
            # #3716：基金经理画像三项季度回填（各自 env 开关，默认启用；排在快照之前）
            'fund_manager',
            'fund_scale',
            # #1941：季频规模史（持仓∪自选池逐只 F10，限量；独立开关，默认启用）
            'fund_scale_history',
            'manager_tenure',
            # #3718：黑马候选池季度预计算（独立开关，默认启用；排在快照之前）
            'blackhorse_candidate',
            # 2026-12-27 经理评分月度预取（华泰系统 Key，每日≤400 次，排快照之前）
            'manager_score_prefetch',
            # #4150 经理报告热集周重算 + 离线预生成（动态表，系统 Key 预算受限）
            'manager_report_hotset',
            'asset_snapshot',
        ]

    def test_price_history_job_targets_stock_pool(self):
        """场内日线（#1104）必须带 'stock' 目标池：丢了 target_kind 会拿空池「成功」空跑。"""
        cfg = ds.load_config({})
        spec = next(s for s in cfg.jobs if s.job_name == 'price_history')
        assert spec.target_kind == 'stock'

    @pytest.mark.parametrize('raw,expected', [('1', True), ('true', True), ('on', True), ('0', False), ('no', False)])
    def test_enabled_switch_parsing(self, raw, expected):
        assert ds.load_config({ds.ENV_ENABLED: raw}).enabled is expected

    def test_per_job_switch_and_cron_override(self):
        cfg = ds.load_config(
            {
                ds.ENV_ENABLED: 'true',
                ds.ENV_TEMPERATURE_ENABLED: '0',
                ds.ENV_ADVISOR_ENABLED: '0',
                ds.ENV_POSITION_PRICE_ENABLED: '0',
                ds.ENV_PRICE_HISTORY_ENABLED: '0',
                ds.ENV_INDEX_DAILY_ENABLED: '0',
                ds.ENV_FUND_HOLDING_ENABLED: '0',
                ds.ENV_NAV_CRON: '5 22 * * 1-5',
            }
        )
        # #1934 补进调度的四项没被上面的开关关掉，故仍在列表里（fund_nav 排最前）
        assert cfg.job_names() == [
            'fund_nav',
            'fund_valuation_snapshot',
            'fund_valuation_reconcile',
            'nav_backfill',
            # 港股名录补录有自有开关，不随 price_history 一起关；排在快照之前
            'hk_security',
            # 万得系指数档案有自有开关，不随 index_daily 一起关
            'index_wind_profile',
            # #3817：指数名录有自有开关，不随 index_daily 一起关
            'index_catalog',
            # #2817：上面关掉的是 advisor_portfolio，净值序列 job 有自己的开关，仍在列表里
            'advisor_portfolio_nav',
            # #4066：历史持仓补缺有独立开关，未被上面关掉，仍在列表里
            'fund_history_holdings',
            'fund_style',
            'market_asset_daily',
            # 基金池优选：第三方 13 榜整体拉取，不吃 fund/stock 目标池
            'fund_leaderboard',
            'industry_pbroe',
            'index_valuation',
            # #4035：个股估值快照（Wind 股票域，目标池 active 持仓 ∪ 自选 A 股）
            'stock_valuation',
            # 2026-12-18 ETF 连接器第一批批量入库
            'etf_pcf_daily',
            'etf_index_valuation',
            'fund_dividend',
            # 2026-12-18 ETF 连接器第二批批量入库
            'index_earning_forecast',
            'fund_risk_ext',
            'capital_flow_daily',
            'convertible_bond',
            'dividend_split',
            'orphan_backfill',
            'periodic_review',
            # #2225 P1：纯本地 job，读当日净值写站内提醒，必须早于资产快照拍板
            'strategy_signal',
            'nt_signal',
            'watchlist_alert',
            # #3716：三项季度 job 有各自开关，未被上面关掉，仍在列表里（排在快照之前）
            'fund_manager',
            'fund_scale',
            # #1941：季频规模史有独立开关，未被上面关掉，仍在列表里
            'fund_scale_history',
            'manager_tenure',
            # #3718：黑马候选池季度预计算（独立开关，默认启用；排在快照之前）
            'blackhorse_candidate',
            # 2026-12-27 经理评分月度预取（华泰系统 Key，每日≤400 次，排快照之前）
            'manager_score_prefetch',
            # #4150 经理报告热集周重算 + 离线预生成（动态表，系统 Key 预算受限）
            'manager_report_hotset',
            'asset_snapshot',
        ]
        assert cfg.jobs[0].cron == '5 22 * * 1-5'
        # target_kind 必须留着：丢了它净值 job 会拿到空目标池并「成功」空跑
        assert cfg.jobs[0].target_kind == 'fund'

    def test_new_jobs_have_no_target_kind(self):
        """#1934 补进的目标池都不是「持仓+自选」，target_kind 必须为 None。

        套成 'fund' / 'stock' 会拿到不相干的代码池：market_asset_daily 的对象是
        「要落快照的大类资产」、industry_pbroe 是「全行业矩阵」、index_valuation 是固定指数清单、
        convertible_bond 按在库 symbol 全量 upsert。套错的结果是
        「每天记一条 success 但什么都没同步」的静默空跑。
        #2142 的 fund_valuation_reconcile 同理：目标池是「库里全部 estimated 行」，
        不是 fund/stock 代码池。

        **`dividend_split` 已移出本清单（#3073）**：它的 `_fetch_data` 是
        `for code in targets`，本来就按标的逐只抓分红/送转公告，fund + stock 正是它要的池。
        此前把它归进「事件型数据、不需要目标池」，结果 27 次执行 27 次 `total=0`
        ——**恰好是这条 docstring 想防的静默空跑，由分类本身制造出来**。
        该 job 现在声明 `requires_targets`，判据见 `tests/services/sync/test_target_guard.py`。
        """
        cfg = ds.load_config({})
        for name in (
            'market_asset_daily',
            # 榜单快照是单次 HTTP 整体拉取，套目标池会变成静默空跑
            'fund_leaderboard',
            'industry_pbroe',
            'industry_pbroe',
            'index_valuation',
            # 2026-12-18 ETF 连接器第一批批量入库
            'etf_pcf_daily',
            'etf_index_valuation',
            'fund_dividend',
            # 2026-12-18 ETF 连接器第二批批量入库
            'index_earning_forecast',
            'fund_risk_ext',
            'capital_flow_daily',
            'convertible_bond',
            'fund_valuation_reconcile',
            # 2026-12-27 经理评分预取：候选由 job 自扫 managers（到期/规模排序），不吃目标池
            'manager_score_prefetch',
            # #4150 热集候选由动态表自扫，不吃目标池
            'manager_report_hotset',
        ):
            spec = next(s for s in cfg.jobs if s.job_name == name)
            assert spec.target_kind is None, f'{name} 的 target_kind 应为 None'

    def test_timezone_override(self):
        assert ds.load_config({ds.ENV_TIMEZONE: 'UTC'}).timezone == 'UTC'

    def test_invalid_startup_delay_falls_back(self):
        assert ds.load_config({ds.ENV_STARTUP_DELAY: '今天'}).startup_delay_seconds == (
            ds.DEFAULT_STARTUP_DELAY_SECONDS
        )

    def test_jitter_reuses_sync_env(self, monkeypatch):
        """抖动沿用 SYNC_JITTER_SECONDS，不另立一套「抓取礼仪」配置。"""
        monkeypatch.setenv('SYNC_JITTER_SECONDS', '42')
        assert ds.load_config({}).jitter_seconds == 42


# ── 启动判定 ────────────────────────────────────────────────────────────


class TestShouldStart:
    def test_disabled_by_default(self):
        assert ds.should_start(ds.load_config({})) is False

    def test_skipped_in_test_process(self):
        """本用例就跑在 pytest 里。

        本用例跑在 pytest 进程里，should_start 的测试进程守卫必须生效——
        否则会真的拉起后台抓取线程并发起网络请求。
        （app fixture 现只对显式依赖它的用例构建；不构建也不影响这条守卫。）
        """
        assert ds.should_start(_config()) is False

    def test_starts_when_all_guards_pass(self, monkeypatch):
        monkeypatch.setattr(ds.time_rules, '_in_test_process', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_in_ci', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_is_reloader_parent', lambda debug=None: False)
        assert ds.should_start(_config()) is True

    def test_skipped_in_ci(self, monkeypatch):
        monkeypatch.setattr(ds.time_rules, '_in_test_process', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_in_ci', lambda: True)
        monkeypatch.setattr(ds.time_rules, '_is_reloader_parent', lambda debug=None: False)
        assert ds.should_start(_config()) is False

    def test_skipped_in_reloader_parent(self, monkeypatch):
        monkeypatch.setattr(ds.time_rules, '_in_test_process', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_in_ci', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_is_reloader_parent', lambda debug=None: True)
        assert ds.should_start(_config()) is False

    def test_skipped_without_any_job(self, monkeypatch):
        monkeypatch.setattr(ds.time_rules, '_in_test_process', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_in_ci', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_is_reloader_parent', lambda debug=None: False)
        assert ds.should_start(_config(jobs=())) is False

    def test_reloader_parent_detection(self, monkeypatch):
        # flask run --debug 的执行进程：有 FLASK_RUN_FROM_CLI、没有 WERKZEUG_RUN_MAIN
        monkeypatch.setenv('FLASK_RUN_FROM_CLI', 'true')
        monkeypatch.delenv('WERKZEUG_RUN_MAIN', raising=False)
        assert ds._is_reloader_parent(debug=True) is True

        # 重载后的子进程（真正干活的那个）：不该被跳过
        monkeypatch.setenv('WERKZEUG_RUN_MAIN', 'true')
        assert ds._is_reloader_parent(debug=True) is False

        # 非 debug 时 flask run 不起重载器，没有父子之分
        monkeypatch.delenv('WERKZEUG_RUN_MAIN', raising=False)
        assert ds._is_reloader_parent(debug=False) is False

        # 非 flask CLI（如 pdm run scheduler-daemon）不参与该判定
        monkeypatch.delenv('FLASK_RUN_FROM_CLI', raising=False)
        assert ds._is_reloader_parent(debug=True) is False


# ── 交易日 ──────────────────────────────────────────────────────────────


class TestRestDay:
    def test_weekend_is_rest_day(self):
        assert ds.is_rest_day(SATURDAY) is True

    def test_holiday_is_rest_day(self):
        assert ds.is_rest_day(NATIONAL_DAY) is True

    def test_ordinary_monday_is_trading_day(self):
        assert ds.is_rest_day(MONDAY) is False

    def test_no_arg_uses_today_shanghai(self):
        # 回归：_startup_catch_up 以 is_rest_day() 无参调用，today=None 时
        # 走 today_shanghai()（已返回 date，不可再 .date()），此前会崩
        # AttributeError: 'datetime.date' object has no attribute 'date'
        result = ds.is_rest_day()
        assert isinstance(result, bool)
        assert result is (not ds.is_trading_day(ds.today_shanghai()))

    def test_uncovered_year_is_not_treated_as_rest_day(self):
        """日历未覆盖该年时**不能**整天跳过。

        `is_trading_day` 对未覆盖年份保守判休市 ⇒ 若这里照用，调度会整年
        静默跳过（净值/温度/指数估值全部停更且无报错）。正确行为是「照常跑 +
        ERROR 留痕」——多跑几次最多白送几个请求，整年跳过则是静默停摆。
        """
        from app.core.trading_calendar import calendar_coverage

        _, high = calendar_coverage()
        assert ds.is_rest_day(date(high + 1, 6, 1)) is False


# ── 触发时刻解析 ────────────────────────────────────────────────────────


class TestTodayFireTime:
    def test_returns_today_fire_time(self):
        now = datetime(2026, 9, 14, 10, 0, tzinfo=TZ)
        assert ds.today_fire_time('30 21 * * *', TZ, now) == datetime(2026, 9, 14, 21, 30, tzinfo=TZ)

    def test_none_when_cron_does_not_fire_today(self):
        now = datetime(2026, 9, 14, 10, 0, tzinfo=TZ)  # 周一
        assert ds.today_fire_time('0 3 * * 6', TZ, now) is None  # 仅周六触发


# ── 启动补跑 ────────────────────────────────────────────────────────────


class TestCatchUpTargets:
    def test_nothing_due_before_fire_time(self):
        """早上 9 点启动不该抢跑：数据还没发布，跑一次纯属浪费 + 会写成失败审计。"""
        now = datetime(2026, 9, 14, 9, 0, tzinfo=TZ)
        assert ds.catch_up_targets(_config(), now, {}) == []

    def test_only_passed_job_is_due(self):
        now = datetime(2026, 9, 14, 20, 30, tzinfo=TZ)
        assert ds.catch_up_targets(_config(), now, {}) == ['temperature']

    def test_all_due_after_last_fire_time(self):
        now = datetime(2026, 9, 14, 22, 0, tzinfo=TZ)
        assert ds.catch_up_targets(_config(), now, {}) == ['temperature', 'fund_nav']

    def test_skipped_when_already_succeeded_today(self):
        now = datetime(2026, 9, 14, 23, 0, tzinfo=TZ)
        dates = {'temperature': MONDAY, 'fund_nav': MONDAY}
        assert ds.catch_up_targets(_config(), now, dates) == []

    def test_due_when_last_success_is_stale(self):
        now = datetime(2026, 9, 14, 23, 0, tzinfo=TZ)
        dates = {'temperature': date(2026, 9, 11), 'fund_nav': None}
        assert ds.catch_up_targets(_config(), now, dates) == ['temperature', 'fund_nav']

    def test_rest_day_only_catches_up_backfill_jobs(self):
        """休市日只补「回补型」（#2016）。

        原行为是休市日一律返回空，实测代价：数据源当日不齐（ETF 当日 K 线次日才齐），
        周五 17:30 只拿到 T-1，缺口本应由下一次运行补——而周末被整体跳过，于是拖到
        周一才补，整个周末的持仓市值/盈亏都在用周四的价。
        """
        now = datetime(2026, 9, 12, 23, 0, tzinfo=TZ)  # 周六
        # temperature 休市无新数据可抓；fund_nav 是回补型，要补缺口
        assert ds.catch_up_targets(_config(), now, {}) == ['fund_nav']

    def test_rest_day_backfill_ignores_fire_time(self):
        """休市日的回补型**不受「今天几点」限制**：周六上午启动也要能补上周五的缺口。

        否则用户周六早上开机，要干等到 21:30 才补上——那时他早看完了。
        """
        now = datetime(2026, 9, 12, 9, 0, tzinfo=TZ)  # 周六 09:00，远早于净值 21:30
        assert ds.catch_up_targets(_config(), now, {}) == ['fund_nav']

    def test_rest_day_backfill_skipped_when_already_succeeded(self):
        """今天已成功过就不重复补（幂等：只在 last_success 早于今天时才补）。"""
        now = datetime(2026, 9, 12, 9, 0, tzinfo=TZ)
        assert ds.catch_up_targets(_config(), now, {'fund_nav': SATURDAY}) == []

    def test_rest_day_backfill_list_is_explicit(self):
        """回补型名单是**显式白名单**，加/删都要有意识。

        判定依据：休市日跑它**能补齐上一个交易日的数据**，且无缺口时空跑成本≈0
        （增量窗口为空即不抓取，只花一次库内查询、0 次外部请求）。
        """
        assert ds.REST_DAY_JOB_NAMES == frozenset(
            {
                'price_history',
                'fund_nav',
                'position_price',
                'fund_valuation_reconcile',
                'nav_backfill',
                # #2132 / D63：资产快照休市日照跑——它补的是**日历**不是缺口
                # （用途是「日历连续的当日账面值」），周末不做就多两个断点。
                'asset_snapshot',
                # #875：休市日照跑——周期结束点常恰逢休市，正是「该生成」的判定时点
                'periodic_review',
                # #2225 P1：休市日照跑「靠前一日净值发生跃迁」，不能等开盘才提醒
                'strategy_signal',
                # 源 CNB #1684：周末 fund_nav 补上一交易日净值后，自选提醒的依据才就绪
                'watchlist_alert',
                # #1941：季频规模史与上面季度窗口同理——撞周末/节假日整日跳过要 stale
                # 一整个季度；按 (fund_code, report_date) 幂等覆盖，休市空跑只是几次 F10 请求
                'fund_scale_history',
                # #4066：历史持仓补缺（月度 1 日）撞周末/节假日跳过要等 2 个月；
                # 无缺期时只查库零外部请求，休市照跑无成本
                'fund_history_holdings',
                # #3716：季度触发日撞周末/节假日时若跳过，一年 4 次会漏 1~2 次，
                # 下一窗口要等 3 个月——四项幂等，故休市照跑
                'fund_manager',
                'fund_scale',
                'manager_tenure',
                # #3718：黑马候选季度预计算同样幂等，休市照跑（撞周末不漏一整个季度）
                'blackhorse_candidate',
                # #3817：指数名录月度重建——撞周末/节假日整日跳过要等 2 个月，且整体重建幂等
                'index_catalog',
                # 万得系指数档案同为月度 1 日，撞周末需照跑
                'index_wind_profile',
                # 2026-12-27 经理评分月度预取：与交易日无关；休市日跳过会少 1/3 机会
                'manager_score_prefetch',
                # #4150 周度热集重算：撞周末跳过会整周漏掉
                'manager_report_hotset',
            }
        )
        assert ds.runs_on_rest_day('price_history') is True
        assert ds.runs_on_rest_day('fund_nav') is True
        assert ds.runs_on_rest_day('position_price') is True
        # 预估→正式对照（#2142）：周末 fund_nav 补昨日净值后，周六晨间即可对照周五预估
        assert ds.runs_on_rest_day('fund_valuation_reconcile') is True
        # 净值缺失回填（#2179）：pending_nav 流水等官方净值到位后重算，纯 DB 零成本
        assert ds.runs_on_rest_day('nav_backfill') is True
        # 温度 / 指数估值 / 投顾：休市确实无新数据可抓
        assert ds.runs_on_rest_day('temperature') is False
        assert ds.runs_on_rest_day('index_valuation') is False
        assert ds.runs_on_rest_day('advisor_portfolio') is False

    def test_rest_day_can_be_ignored(self):
        now = datetime(2026, 9, 12, 23, 0, tzinfo=TZ)
        cfg = _config(skip_non_trading_day=False)
        assert ds.catch_up_targets(cfg, now, {}) == ['temperature', 'fund_nav']

    def test_naive_now_is_localized(self):
        now = datetime(2026, 9, 14, 22, 0)  # 无 tzinfo
        assert ds.catch_up_targets(_config(), now, {}) == ['temperature', 'fund_nav']


# ── 执行 ────────────────────────────────────────────────────────────────


class _FakeOrchestrator:
    """编排器替身：记录调用参数，绝不联网。"""

    def __init__(self, result=None, targets=None):
        self.result = result if result is not None else {'job_name': 'x', 'status': 'success', 'stats': {}}
        self.targets_by_kind = targets if targets is not None else {'fund': ['000001'], 'stock': []}
        self.calls = []

    def resolve_targets(self):
        return self.targets_by_kind

    def run_job(self, job_name, full_sync=False, targets=None):
        self.calls.append((job_name, targets))
        return self.result


class TestRunSyncJob:
    def test_resolved_targets_are_passed_down(self, monkeypatch):
        """净值 job 必须拿到「持仓 + 自选」解析出来的代码。

        不传目标时 `FundNavSyncJob` 会因空目标池直接跳过（`_allow_empty_data=True`）
        并返回 success——表现为「调度天天跑、净值天天不更新、且不报错」，
        是最难排查的一类故障，故用测试钉死。
        """
        fake = _FakeOrchestrator()
        monkeypatch.setattr(ds.runner, '_build_orchestrator', lambda db: fake)

        spec = ds.DailyJobSpec('fund_nav', '30 21 * * *', 'fund', '净值')
        result = ds.run_sync_job(spec, jitter_seconds=0)

        assert result['status'] == 'success'
        assert fake.calls == [('fund_nav', ['000001'])]

    def test_targetless_job_passes_none(self, monkeypatch):
        fake = _FakeOrchestrator()
        monkeypatch.setattr(ds.runner, '_build_orchestrator', lambda db: fake)

        spec = ds.DailyJobSpec('temperature', '0 20 * * *', None, '温度计')
        ds.run_sync_job(spec, jitter_seconds=0)

        assert fake.calls == [('temperature', None)]

    def test_multi_pool_target_kind_concatenates_in_order(self, monkeypatch):
        """#1983：target_kind 为元组时按声明顺序拼接多池、去重保序。

        fund_position 吃 fund + etf 两池；同一只代码在两池都出现时
        （理论上不该，防御性）只传一次。
        """
        fake = _FakeOrchestrator(
            targets={
                'fund': ['004369', '005827'],
                'etf': ['159857', '004369'],
                'stock': ['SH600519'],
            }
        )
        monkeypatch.setattr(ds.runner, '_build_orchestrator', lambda db: fake)

        spec = ds.DailyJobSpec('fund_position', '0 9 * * 1', ('fund', 'etf'), '持仓明细')
        ds.run_sync_job(spec, jitter_seconds=0)

        assert fake.calls == [('fund_position', ['004369', '005827', '159857'])]

    def test_fund_position_targets_fund_and_etf_pools(self):
        """#1983：本机调度的 fund_position 必须吃 fund + etf 双池。

        丢了 etf 池，场内 ETF 的底层持仓永远同步不到（#1983 的病灶）。
        """
        cfg = ds.load_config({})
        spec = next(s for s in cfg.jobs if s.job_name == 'fund_position')
        assert spec.target_kind == ('fund', 'etf')

    def test_exception_is_returned_not_raised(self, monkeypatch):
        """后台线程里抛异常只会变成一行日志，调用方看不到原因——故必须收敛为结果。"""

        def _boom(db):
            raise RuntimeError('数据源不可用')

        monkeypatch.setattr(ds.runner, '_build_orchestrator', _boom)
        spec = ds.DailyJobSpec('fund_nav', '30 21 * * *', 'fund', '净值')

        result = ds.run_sync_job(spec, jitter_seconds=0)

        assert result['status'] == 'error'
        assert '数据源不可用' in result['error']

    def test_jitter_applied_when_configured(self, monkeypatch):
        calls = []
        monkeypatch.setattr(ds.runner, 'apply_jitter', lambda window, label='': calls.append((window, label)))
        monkeypatch.setattr(ds.runner, '_build_orchestrator', lambda db: _FakeOrchestrator())

        ds.run_sync_job(ds.DailyJobSpec('fund_nav', '30 21 * * *', 'fund', '净值'), jitter_seconds=600)

        assert calls == [(600, '每日调度 fund_nav')]


class TestRunJobOnRestDay:
    """`_run_job` 的休市判定：回补型照跑、其余跳过（#2016）。"""

    def _make_scheduler(self, tmp_path, monkeypatch, calls):
        def _fake_run(spec, jitter_seconds=0):
            calls.append(spec.job_name)
            return {'job_name': spec.job_name, 'status': 'success', 'stats': {}}

        monkeypatch.setattr(ds.service, 'run_sync_job', _fake_run)
        monkeypatch.setattr(ds.service, 'is_rest_day', lambda today=None: True)
        return ds.DailyScheduler(_config(lock_file=tmp_path / 'rest.lock'))

    def test_backfill_job_runs_on_rest_day(self, tmp_path, monkeypatch):
        calls = []
        scheduler = self._make_scheduler(tmp_path, monkeypatch, calls)

        scheduler._run_job(ds.DailyJobSpec('fund_nav', '30 21 * * *', 'fund', '净值'))

        assert calls == ['fund_nav']

    def test_non_backfill_job_skipped_on_rest_day(self, tmp_path, monkeypatch):
        calls = []
        scheduler = self._make_scheduler(tmp_path, monkeypatch, calls)

        scheduler._run_job(ds.DailyJobSpec('temperature', '0 20 * * *', None, '温度计'))

        assert calls == []


# ── 单实例锁与调度器生命周期 ────────────────────────────────────────────


class TestSingleInstanceLock:
    def test_second_scheduler_cannot_start(self, tmp_path):
        cfg = _config(lock_file=tmp_path / 'daily_scheduler.lock')

        first = ds.DailyScheduler(cfg)
        assert first.start() is True
        try:
            assert first.running is True
            # 同机第二份（如 dev 的重载子进程、或应用 + 守护进程同时在跑）必须起不来
            second = ds.DailyScheduler(cfg)
            assert second.start() is False
            assert second.running is False
        finally:
            first.shutdown()

        # 释放后立刻可再启动：锁由内核回收，不存在需要人工清理的 stale 锁
        third = ds.DailyScheduler(cfg)
        assert third.start() is True
        third.shutdown()

    def test_registers_cron_jobs_and_startup_catch_up(self, tmp_path):
        cfg = _config(lock_file=tmp_path / 's1.lock', run_on_start=True)
        scheduler = ds.DailyScheduler(cfg)
        assert scheduler.start() is True
        try:
            ids = {job.id for job in scheduler._scheduler.get_jobs()}
        finally:
            scheduler.shutdown()
        assert ids == {'temperature', 'fund_nav', 'startup_catch_up'}

    def test_no_startup_job_when_run_on_start_disabled(self, tmp_path):
        cfg = _config(lock_file=tmp_path / 's2.lock', run_on_start=False)
        scheduler = ds.DailyScheduler(cfg)
        assert scheduler.start() is True
        try:
            ids = {job.id for job in scheduler._scheduler.get_jobs()}
        finally:
            scheduler.shutdown()
        assert ids == {'temperature', 'fund_nav'}

    def test_mcp_catalog_job_registration_and_switch(self, tmp_path):
        """B2：MCP 目录刷新是独立轻量 cron（非编排器 job），受配置开关控制。"""
        cfg = _config(lock_file=tmp_path / 'mcp1.lock', mcp_catalog_enabled=True, mcp_catalog_cron='40 8 * * *')
        scheduler = ds.DailyScheduler(cfg)
        assert scheduler.start() is True
        try:
            job = next(j for j in scheduler._scheduler.get_jobs() if j.id == 'mcp_catalog')
        finally:
            scheduler.shutdown()
        # cron 生效：下次触发对准 08:40（不随 job_defaults 的补跑语义漂移）
        assert (job.next_run_time.hour, job.next_run_time.minute) == (8, 40)

        off = _config(lock_file=tmp_path / 'mcp2.lock', mcp_catalog_enabled=False)
        scheduler_off = ds.DailyScheduler(off)
        assert scheduler_off.start() is True
        try:
            ids = {job.id for job in scheduler_off._scheduler.get_jobs()}
        finally:
            scheduler_off.shutdown()
        assert 'mcp_catalog' not in ids, '关闭后不得注册'

    def test_start_daily_scheduler_is_noop_in_test_process(self, tmp_path):
        assert ds.start_daily_scheduler(_config(lock_file=tmp_path / 's3.lock')) is None
        assert ds.get_daily_scheduler() is None

    def test_start_daily_scheduler_is_idempotent(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ds.time_rules, '_in_test_process', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_in_ci', lambda: False)
        monkeypatch.setattr(ds.time_rules, '_is_reloader_parent', lambda debug=None: False)

        cfg = _config(lock_file=tmp_path / 's4.lock')
        scheduler = ds.start_daily_scheduler(cfg)
        try:
            assert scheduler is not None
            assert scheduler.running is True
            # 重复调用（如 create_app() 被再次执行）不得起第二份
            assert ds.start_daily_scheduler(cfg) is scheduler
        finally:
            ds.shutdown_daily_scheduler()

        assert ds.get_daily_scheduler() is None


class TestInterpreterExitShutdown:
    """解释器退出期不得再向已关闭的线程池提交任务（2026-12-23 实机崩溃回归）。"""

    def test_exit_hook_runs_before_python_exit_and_unregisters(self, tmp_path):
        import concurrent.futures.thread as cf_thread
        import threading

        scheduler = ds.DailyScheduler(_config(lock_file=tmp_path / 'exit1.lock'))
        assert scheduler.start() is True
        try:
            atexits = threading._threading_atexits
            # `threading._register_atexit` 包装为 partial(func)，LIFO 执行 ⇒ 索引越大越早执行
            pool_exit_idx = next(i for i, c in enumerate(atexits) if getattr(c, 'func', c) is cf_thread._python_exit)
            hook_idx = next(i for i, c in enumerate(atexits) if getattr(c, 'func', c) is scheduler._exit_hook)
            assert hook_idx > pool_exit_idx

            # 直接调用钩子：停调度、置停止位、摘除钩子
            hook = scheduler._exit_hook
            hook()
            assert scheduler.running is False
            assert scheduler._stopping is True
            assert all(getattr(c, 'func', c) is not hook for c in threading._threading_atexits)
        finally:
            scheduler.shutdown()

    def test_stopping_flag_blocks_new_job_and_catch_up(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ds.service, 'run_sync_job', lambda *a, **k: pytest.fail('停止期不得跑 job'))
        scheduler = ds.DailyScheduler(_config(lock_file=tmp_path / 'exit2.lock'))
        scheduler._stopping = True

        scheduler._run_job(ds.DailyJobSpec('fund_nav', '30 21 * * *', 'fund', '净值'))
        scheduler._startup_catch_up()

    def test_subprocess_exit_with_busy_pool_has_no_submit_after_shutdown(self, tmp_path):
        """真子进程复现：主线程立即退出，池内仍有 2.5s 任务占住非 daemon 工作线程。

        修复前：`_python_exit` 把 None 放进队列，空闲 worker 退出时把 `executor._shutdown`
        置 True，而 daemon 的 APScheduler 线程仍活着，1s 后 `startup_catch_up` 到点提交即炸。
        """
        import subprocess
        import sys
        from pathlib import Path

        backend_dir = Path(ds.__file__).resolve().parents[3]
        lock_file = tmp_path / 'subproc.lock'
        code = (
            'import sys, time, logging\n'
            'logging.basicConfig(level=logging.ERROR, stream=sys.stderr)\n'
            'from pathlib import Path\n'
            'import app.services.scheduler as ds\n'
            'cfg = ds.load_config({})\n'
            "cfg = __import__('dataclasses').replace("
            '    cfg, jobs=(), checks=(), run_on_start=True, startup_delay_seconds=1,'
            f'    mcp_catalog_enabled=False, lock_file=Path({str(lock_file)!r}))\n'
            's = ds.DailyScheduler(cfg)\n'
            'assert s.start() is True\n'
            "s._scheduler._executors['default']._pool.submit(time.sleep, 2.5)\n"
            'sys.exit(3)\n'
        )
        import os

        env = {**os.environ, 'PYTHONPATH': str(backend_dir)}
        proc = subprocess.run(
            [sys.executable, '-c', code],
            cwd=str(backend_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        output = (proc.stdout or '') + (proc.stderr or '')
        assert proc.returncode == 3, f'子进程异常退出：{proc.returncode}\n{output}'
        assert 'cannot schedule new futures' not in output, output


# ── 状态输出 ────────────────────────────────────────────────────────────


class TestDescribeStatus:
    def test_mentions_jobs_and_lock_state(self, tmp_path):
        lines = ds.describe_status(_config(lock_file=tmp_path / 's5.lock'))
        text = '\n'.join(lines)
        assert 'temperature' in text
        assert 'fund_nav' in text
        # 测试进程没有持有锁 → 应报「未运行」
        assert '未运行' in text

    def test_reports_running_when_lock_held(self, tmp_path):
        cfg = _config(lock_file=tmp_path / 's6.lock')
        holder = ds.DailyScheduler(cfg)
        assert holder.start() is True
        try:
            assert '运行中' in '\n'.join(ds.describe_status(cfg))
        finally:
            holder.shutdown()


# ── 文件锁 ──────────────────────────────────────────────────────────────


class TestFileLock:
    def test_second_acquire_fails_until_release(self, tmp_path):
        from app.core.file_lock import acquire_lock, release_lock

        lock = tmp_path / 'probe.lock'
        ok1, fd1 = acquire_lock(lock)
        assert ok1 is True
        ok2, fd2 = acquire_lock(lock)
        assert (ok2, fd2) == (False, None)
        release_lock(fd1)
        ok3, fd3 = acquire_lock(lock)
        assert ok3 is True
        release_lock(fd3)

    def test_release_is_idempotent_for_none(self):
        from app.core.file_lock import release_lock

        release_lock(None)  # 不抛异常即可


# ══════════════════════════════════════════════════════════════════
# #2132 / D63：asset_snapshot 纳回本机每日调度
# ══════════════════════════════════════════════════════════════════


class TestAssetSnapshotScheduled:
    """`asset_snapshot` 进每日调度（D63）：表项 / 开关 / 时刻依赖 / 休市日。"""

    def test_in_job_templates(self):
        """调度表里必须有它，且不在「明确不调度」表里（两表互斥）。"""
        names = [t[0] for t in ds._JOB_TEMPLATES]
        assert 'asset_snapshot' in names
        assert 'asset_snapshot' not in ds._NOT_SCHEDULED

    def test_env_switch_can_disable_it(self):
        """开关关掉 ⇒ 不进调度（与其它 job 同一套开关语义）。"""
        cfg = ds.load_config({ds.ENV_ASSET_SNAPSHOT_ENABLED: '0'})
        assert 'asset_snapshot' not in [j.job_name for j in cfg.jobs]
        cfg_on = ds.load_config({})
        assert 'asset_snapshot' in [j.job_name for j in cfg_on.jobs]

    def test_cron_default_is_2345(self):
        """默认 23:45——晚于当日所有落库类 job，且不跨零点。"""
        assert ds.DEFAULT_ASSET_SNAPSHOT_CRON == '45 23 * * *'

    def test_cron_later_than_every_ledger_writing_job(self):
        """必须晚于所有会改动账面值的 job（净值 / 现价 / 回填 / 孤儿挂回）。

        这是**顺序硬约束**：早了会把「昨天的口径」拍成今天的快照。
        用 cron 的「时:分」分钟数比较（同一时区、同一日内）。
        """

        def minute_of(cron: str) -> int:
            """cron 的**最晚**触发时刻（当日分钟数）。

            crontab 格式是「**分 时**」（不是 HH:MM）；多时点（如 `'35 8,22 * * *'`）
            取最晚那个小时——依赖顺序看的是「最晚一次也别早于对方」。
            """
            minute_part, hour_part = cron.split()[0], cron.split()[1]
            hour = max(int(x) for x in hour_part.split(','))
            return hour * 60 + int(minute_part)

        snap = minute_of(ds.DEFAULT_ASSET_SNAPSHOT_CRON)
        must_precede = [
            ds.DEFAULT_NAV_CRON,
            ds.DEFAULT_POSITION_PRICE_CRON,
            ds.DEFAULT_NAV_BACKFILL_CRON,
            ds.DEFAULT_ORPHAN_BACKFILL_CRON,
        ]
        for cron in must_precede:
            assert snap > minute_of(cron), f'快照 {ds.DEFAULT_ASSET_SNAPSHOT_CRON} 必须晚于 {cron}'

    def test_runs_on_rest_day(self):
        """休市日照跑（补日历连续性，不是补缺口）。"""
        assert ds.runs_on_rest_day('asset_snapshot') is True

    def test_target_kind_is_none(self):
        """目标池无关（job 自扫 family）——不能套 resolve_targets 的 fund/stock 池。"""
        spec = next(t for t in ds._JOB_TEMPLATES if t[0] == 'asset_snapshot')
        assert spec[4] is None

    def test_description_mentions_boundary(self):
        """说明里必须写清口径边界（只做当日账面值，不是收益序列）。"""
        spec = next(t for t in ds._JOB_TEMPLATES if t[0] == 'asset_snapshot')
        assert '账面值' in spec[5]
        assert 'D63' in spec[5] or '#2132' in spec[5]


# ══════════════════════════════════════════════════════════════════
# #3078：本地巡检进进程内调度（不是 SyncJob，走独立通道）
# ══════════════════════════════════════════════════════════════════


class TestLocalCheckScheduling:
    """`cold_set_bloat_guard` 必须真的被注册成定时任务。

    卡的起因是「docstring 写着周报级、实际只有人手点才会跑」——判据因此不能只断言
    「配置里有它」，必须断言 APScheduler 里真的多了一个 job，且走的是巡检通道。
    """

    def test_registered_in_scheduler(self, tmp_path):
        from app.services.scheduler import local_checks

        check = local_checks.build_checks({})[0]
        cfg = _config(lock_file=tmp_path / 's7.lock', checks=(check,))
        holder = ds.DailyScheduler(cfg)
        assert holder.start() is True
        try:
            job = holder._scheduler.get_job(check.job_name)
            assert job is not None, '没注册进 APScheduler ⇒ 仍然是「没人让它跑」'
            # 走 run_local_check 而不是 _run_job：后者的休市跳过对巡检不适用
            # （休市日同样会有回填写入，而周频只有一次机会）。
            assert job.func is local_checks.run_local_check
        finally:
            holder.shutdown()

    def test_registered_job_is_not_a_sync_job(self):
        """巡检不注入目标池：`DailyJobSpec` 那条通道会被要求 target_kind。"""
        from app.services.scheduler import local_checks

        check = local_checks.build_checks({})[0]
        assert not isinstance(check, ds.DailyJobSpec)
        assert not hasattr(check, 'target_kind'), '巡检不吃目标池；有 target_kind 说明又被塞回 job 通道'

    def test_check_ids_do_not_collide_with_scheduled_jobs(self, tmp_path):
        """撞名时 APScheduler 的 replace_existing 会静默顶掉一个日跑 job。"""
        from app.services.scheduler import local_checks

        cfg = ds.load_config({'SCHEDULER_COLD_SET_GUARD_ENABLED': '1'})
        overlap = {c.job_name for c in cfg.checks} & {j.job_name for j in cfg.jobs}
        assert not overlap
        assert local_checks.build_checks({}), '缺省启用'
