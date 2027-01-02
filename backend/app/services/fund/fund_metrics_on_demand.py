# -*- coding: utf-8 -*-
"""基金收益/风险指标「缺则现算 + 落快照」的按需异步回填（#4303）。

## 设计转向（2026-12-31 用户拍板）

``fund_compare``（#3702）有意「只读快照、不现算」：对比是加分项，绝不拿旧口径数字
硬比。代价是快照仅由 ``fund_risk_metrics`` 周期 job 预热「持仓 ∪ 自选」池，池外基金
在对比 / 详情里全部「—」。本模块把这条设计推进为「缺则现算 + 落快照」：主请求只读
判定，缺才丢后台线程——与 ``manager_evidence_on_demand``（#4238）同一套
``async_backfill`` 闸门（写锁串行 / locked 退避 / in-flight 去重），不改冻结基线文件。

## 复用（不新造第二套口径）

- 净值：:func:`async_backfill._backfill_fund_nav`——浏览触发按需取（#2120 P0-2）的
  既有 worker，pingzhongdata 一次拿全历史、T 日不回填、货基分流、`INSERT OR IGNORE`
  幂等写库；不触碰 ``enforce_cold_write_cap`` 冷集上限（那条上限拦的是 SyncJob
  批量回填路径，浏览/按需路径按设计豁免）；
- 指标：``FundRiskMetricsSyncJob.run(targets=[code])``——与周期 job 同一份
  ``compute_risk_metrics`` 与覆盖式 upsert，``caliber_version`` 天然一致；
- 收益（ret_1m/3m/1y）由同一 NAV 管线产出。**不接天天 F10 现成指标**：上游口径与
  本地 acc_nav 计算不一致，两套收益数字比空数据更伤信任（#4303 替代方案）。

## v1 边界：首填即固化，不做过期重算

快照落库后 ``ensure_*`` 直接走快路径（``fund_risk_metrics`` 行很小且不在冷集清理
范围），``as_of`` 诚实随行下发。过期重算会撞「冷集净值被保留策略清走 → 用浅窗口
覆盖深窗口快照」的口径漂移坑，留待后续卡（前端已可按 ``as_of`` 判断时效）。

## 兜底

- 上游抓取失败 / 无净值：负缓存（默认 30 分钟）防反复冷开白等，诚实空态不 500；
- 现算是纯本地计算，失败**不进**负缓存（便宜，下次访问自然重试）；
- ``FUND_METRICS_ONDEMAND_ENABLED=0/false/no/off`` 一键关停。
"""

from __future__ import annotations

import os
from typing import Any, Iterable, List, Optional

from loguru import logger
from sqlalchemy import func

from app.core.cache import CacheService
from app.core.time_utils import now_shanghai
from app.services.common import async_backfill

_TRUTHY_OFF = {'0', 'false', 'no', 'off'}
_NEG_CACHE_TTL_SECONDS = 30 * 60
#: 净值「新鲜」窗口（自然日）：latest 距今超过该窗视为陈旧（防抓了个寂寞还当成功）。
_NAV_STALE_DAYS = 3

_cache = CacheService(namespace='fund_metrics_on_demand')


def enabled() -> bool:
    return os.getenv('FUND_METRICS_ONDEMAND_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def _neg_ttl() -> int:
    try:
        return max(60, int(os.getenv('FUND_METRICS_NEG_TTL', str(_NEG_CACHE_TTL_SECONDS))))
    except ValueError:
        return _NEG_CACHE_TTL_SECONDS


def _remember_miss(code: str) -> None:
    try:
        _cache.set(f'fund_metrics_miss:{code}', '1', ttl=_neg_ttl())
    except Exception as e:  # noqa: BLE001 - 缓存故障不影响主流程
        logger.warning(f'风险指标负缓存写入失败 {code}: {e}')


def _is_negative(code: str) -> bool:
    try:
        return _cache.get(f'fund_metrics_miss:{code}') is not None
    except Exception:  # noqa: BLE001 - 读缓存失败按「非负缓存」处理，宁可多试一次
        return False


def _is_valid_code(code: str) -> bool:
    return len(code) == 6 and code.isdigit()


def _has_snapshot(db: Any, code: str) -> bool:
    """已有当前口径快照 → 快路径，零外部请求。

    **不按 `basis` 过滤**：`distorted`（净值跳变剔除）/`insufficient` 同样是该基金
    「已算过」的终态快照（job 照写、详情页照读并带 caveat）。若只认 `acc_nav`，
    跳变基金会被当缺失 ⇒ 每次请求都重新派发全历史抓取 + 重算 + 落库：既永远
    「准备中」（`pending_keys` 不收口，前端骨架无限轮询），又在 SQLite 上反复与
    请求线程争写锁（2027-01 实测 compare 首屏从 1.5s 被拖到 8s）。
    """
    from app.domains.funds.models import FundRiskMetrics  # noqa: PLC0415
    from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION  # noqa: PLC0415

    row = (
        db.query(FundRiskMetrics.id)
        .filter(
            FundRiskMetrics.fund_code == code,
            FundRiskMetrics.caliber_version == CALIBER_VERSION,
        )
        .first()
    )
    return row is not None


def _nav_bounds(db: Any, code: str) -> tuple[int, Optional[Any]]:
    """(daily_worth 行数, 最新净值日)。行数含货基表（货基本就无风险快照，只用来区分
    「上游有数据但写进了货基表」与「上游什么都没有」）。"""
    from app.domains.funds.models import DailyWorth, MoneyFundDailyWorth  # noqa: PLC0415

    nav_count = db.query(func.count(DailyWorth.id)).filter(DailyWorth.fund_code == code).scalar() or 0
    money_count = (
        db.query(func.count(MoneyFundDailyWorth.id)).filter(MoneyFundDailyWorth.fund_code == code).scalar() or 0
    )
    latest = db.query(func.max(DailyWorth.date)).filter(DailyWorth.fund_code == code).scalar()
    return nav_count + money_count, latest


def _nav_stale(latest: Optional[Any]) -> bool:
    if latest is None:
        return True
    return latest < (now_shanghai().date() - _stale_delta())


def _stale_delta():
    from datetime import timedelta  # noqa: PLC0415

    return timedelta(days=_NAV_STALE_DAYS)


def ensure_fund_metrics(db: Any, fund_code: str) -> bool:
    """快照缺失时触发一次后台回填；已有快照 / 负缓存中 / 已关停则零开销返回 False。

    只读判定 + 丢线程，**不在主请求里写库、不发外部请求**，视图厚度守卫与 SQLite
    单写者均不受影响。
    """
    code = (fund_code or '').strip()
    if not enabled() or not _is_valid_code(code):
        return False
    if _is_negative(code) or _has_snapshot(db, code):
        return False
    return async_backfill._dispatch_backfill(('fund_metrics', code), backfill_fund_metrics, code)


def ensure_fund_metrics_for(db: Any, codes: Iterable[Optional[str]]) -> List[str]:
    """对一组基金逐只判定；返回**本次真的派发了**后台回填的代码（前端据此局部轮询）。"""
    pending: List[str] = []
    for code in dict.fromkeys((c or '').strip() for c in codes):
        if not code:
            continue
        try:
            if ensure_fund_metrics(db, code):
                pending.append(code)
        except Exception as e:  # noqa: BLE001 - 按需回填是加分项，判定失败不影响主流程
            logger.warning(f'按需回填判定失败 {code}: {e}')
    return pending


def backfill_fund_metrics(fund_code: str, db: Any = None) -> bool:
    """worker：净值全历史入库（既有 worker，幂等）→ 风险指标快照现算落库。

    ``db`` 仅供测试注入会话；生产路径用 ``database.get_session()``（按表路由到
    market 域，与 ``_backfill_fund_nav`` 的写库路径一致）。
    """
    code = (fund_code or '').strip()
    if not enabled() or not _is_valid_code(code) or _is_negative(code):
        return False

    from app.core import database  # noqa: PLC0415
    from app.services.sync.jobs.fund_risk_metrics_job import FundRiskMetricsSyncJob  # noqa: PLC0415

    close_later = db is None
    db = db if db is not None else database.get_session()
    try:
        if _has_snapshot(db, code):
            return False
        before, _ = _nav_bounds(db, code)
        async_backfill._backfill_fund_nav(code)  # 全历史抓取+写库；失败静默，靠下方边界判定兜底
        after, latest = _nav_bounds(db, code)
        if after == 0:
            _remember_miss(code)  # 上游没有这只基金
            return False
        if after <= before and _nav_stale(latest):
            _remember_miss(code)  # 抓取零新增且存量仍陈旧：上游失败 / 已清盘
            return False
        result = FundRiskMetricsSyncJob(db).run(targets=[code])
        job_stats = result.get('stats') or {}
        if not job_stats.get('success'):
            logger.warning(f'按需回填风险指标现算未完成 {code}: {result}')
            return False  # 纯本地计算便宜，不进负缓存，下次访问自然重试
        logger.info(f'按需回填风险指标完成 {code}')
        return True
    except Exception as e:  # noqa: BLE001 - 后台线程静默降级，不拖垮任何请求
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.warning(f'按需回填风险指标失败 {code}: {e}')
        return False
    finally:
        if close_later:
            db.close()


__all__ = ['backfill_fund_metrics', 'enabled', 'ensure_fund_metrics', 'ensure_fund_metrics_for']
