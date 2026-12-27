# -*- coding: utf-8 -*-
"""系统 Key 的每日调用配额台账（华泰 500 次/日，整把 Key 共享）。

## 为什么需要它

华泰柏瑞 ETF Skill 的 500 次/日配额是**整把 Key 共享**的：批量预取、`etf_pcf_daily` /
`etf_index_valuation` / `index_earning_forecast` 等日常 job 都经 ``invoke_etf(user_id=None)``
走同一把系统 Key。以前没有任何调用计数，只能靠「各 job 自己限量」约定；
批量预取要按「每日 ≤300 次」渐进填库，就必须有一本**所有调用都能记账**的账。

## 口径

- **只记系统 Key**（``user_id is None``）：用户自己的 Key 调用占用户的额度，不占这把 Key；
- 记账发生在 ``invoke_etf`` 解析 token 之后、调 connector 之前（尝试即可能消耗配额，
  失败也记），异常只告警不阻断上游调用（账本故障不得拖垮业务）；
- ``usage_date`` 按**东八区自然日**（``today_shanghai()``）切分；
- 并发安全：原子 ``ON CONFLICT ... DO UPDATE count = count + 1``（SQLite 3.24+ / PG 通用），
  不用「先查再写」的读改写（那张表会丢计数）。
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from loguru import logger

#: 已知每日硬上限的 provider（各 SKILL.md 口径；只对这些 provider 记账/限额）
DAILY_LIMITS = {'htbr': 500}
#: 给交互刷新 / 其它华泰 job 预留的日额度（批量预取不得吃掉这一部分）
INTERACTIVE_RESERVE = 100


def _to_date(on: Optional[date]) -> date:
    if on is not None:
        return on
    from app.core.time_utils import today_shanghai

    return today_shanghai()


def calls_today(db, provider: str, *, on: Optional[date] = None) -> int:
    """当日该 provider 系统 Key 已调用次数（读失败显性抛出——拿不到配额就不许继续烧）。"""
    from app.domains.funds.models import ProviderDailyUsage

    day = _to_date(on)
    row = db.query(ProviderDailyUsage.count).filter_by(provider=provider, usage_date=day).first()
    return int(row[0]) if row is not None and row[0] is not None else 0


def record_system_call(provider: str, *, on: Optional[date] = None) -> None:
    """记一次系统 Key 调用（独立会话原子 UPSERT；失败只告警，不阻断业务调用）。"""
    if provider not in DAILY_LIMITS:
        return
    day = _to_date(on)
    from sqlalchemy import text

    from app.core.database import get_session

    db = None
    try:
        db = get_session()
        db.execute(
            text(
                'INSERT INTO provider_daily_usage (provider, usage_date, count) '
                'VALUES (:provider, :day, 1) '
                'ON CONFLICT (provider, usage_date) '
                'DO UPDATE SET count = provider_daily_usage.count + 1'
            ),
            {'provider': provider, 'day': day},
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 账本故障不得拖垮上游调用
        logger.warning(f'配额台账记账失败 {provider}/{day}: {type(exc).__name__} {exc}')
        if db is not None:
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
    finally:
        if db is not None:
            db.close()


def metered(provider: str) -> bool:
    """该 provider 是否受每日配额台账约束。"""
    return provider in DAILY_LIMITS


def remaining_budget(
    db,
    provider: str,
    *,
    daily_cap: int,
    reserve: int = INTERACTIVE_RESERVE,
    on: Optional[date] = None,
    extra_used: int = 0,
) -> int:
    """当前还允许批量预取花掉多少次调用。

    = ``min(daily_cap, DAILY_LIMITS[provider] − calls_today − reserve)``，下限 0。
    provider 不在 ``DAILY_LIMITS`` 时只受 ``daily_cap`` 约束（无硬上限可扣）。
    """
    limit = DAILY_LIMITS.get(provider)
    if limit is None:
        return max(0, int(daily_cap))
    used = calls_today(db, provider, on=on) + int(extra_used)
    return max(0, min(int(daily_cap), limit - used - int(reserve)))


__all__ = [
    'DAILY_LIMITS',
    'INTERACTIVE_RESERVE',
    'calls_today',
    'record_system_call',
    'metered',
    'remaining_budget',
]
