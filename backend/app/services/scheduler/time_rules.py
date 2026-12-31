# -*- coding: utf-8 -*-
"""每日调度器：进程判定、交易日与触发时刻规则。"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime
from typing import Any, List, Mapping, Optional
from zoneinfo import ZoneInfo

from loguru import logger

from app.core.time_utils import today_shanghai
from app.core.trading_calendar import calendar_coverage, calendar_covers, is_trading_day

from .config_loader import _truthy
from .specs import ENV_ENABLED, DailySchedulerConfig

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
