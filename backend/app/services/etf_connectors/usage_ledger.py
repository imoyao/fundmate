# -*- coding: utf-8 -*-
"""系统 Key 的每日调用台账（只记账，当前无任何 provider 有已知日硬上限）。

## 为什么需要它

华泰柏瑞 ETF Skill 的调用计数曾是「500 次/日配额」的台账依据（整把 Key 共享）。
**2026-12-30 用户确认上游已无每日配额限制**：批量预取、`etf_pcf_daily` /
`etf_index_valuation` / `index_earning_forecast` 等日常 job 仍经
``invoke_etf(user_id=None)`` 走同一把系统 Key，台账保留为**观测计数**（看每天用多少），
不再用于限额——``DAILY_LIMITS`` 目前为空，将来某家若确认有硬上限再登记。

## 口径

- **只记系统 Key**（``user_id is None``）：用户自己的 Key 调用不占这把 Key；
- 记账发生在 ``invoke_etf`` 解析 token 之后、调 connector 之前（尝试即可能消耗配额，
  失败也记），异常只告警不阻断上游调用（账本故障不得拖垮业务）；
- ``usage_date`` 按**东八区自然日**（``today_shanghai()``）切分；
- 并发安全：原子 ``ON CONFLICT ... DO UPDATE count = count + 1``（SQLite 3.24+ / PG 通用），
  不用「先查再写」的读改写（那张表会丢计数）。
"""

from __future__ import annotations

from datetime import date
from typing import Dict, Optional

from loguru import logger

#: 仍记账（调用计数 +1）的 provider；与「有日硬上限」解耦（2026-12-30 起华泰只记账不限额）
METERED_PROVIDERS = frozenset({'htbr'})
#: 已知每日硬上限的 provider（目前没有任何 provider 有已知日硬上限；结构保留供将来）
DAILY_LIMITS: Dict[str, int] = {}


def _to_date(on: Optional[date]) -> date:
    if on is not None:
        return on
    from app.core.time_utils import today_shanghai

    return today_shanghai()


def calls_today(db, provider: str, *, on: Optional[date] = None) -> int:
    """当日该 provider 系统 Key 已调用次数（观测计数）。"""
    from app.domains.funds.models import ProviderDailyUsage

    day = _to_date(on)
    row = db.query(ProviderDailyUsage.count).filter_by(provider=provider, usage_date=day).first()
    return int(row[0]) if row is not None and row[0] is not None else 0


def record_system_call(provider: str, *, on: Optional[date] = None) -> None:
    """记一次系统 Key 调用（独立会话原子 UPSERT；失败只告警，不阻断业务调用）。"""
    if provider not in METERED_PROVIDERS:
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
        logger.warning(f'调用台账记账失败 {provider}/{day}: {type(exc).__name__} {exc}')
        if db is not None:
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
    finally:
        if db is not None:
            db.close()


def metered(provider: str) -> bool:
    """该 provider 的系统 Key 调用是否记账。"""
    return provider in METERED_PROVIDERS


def remaining_budget(
    db,
    provider: str,
    *,
    daily_cap: Optional[int] = None,
    on: Optional[date] = None,
    extra_used: int = 0,
) -> Optional[int]:
    """当前还允许批量预取花掉多少次调用；``None`` = 无限额。

    - provider 在 ``DAILY_LIMITS`` 有硬上限时：``max(0, min(daily_cap, limit − used))``
      （``daily_cap`` 为 ``None`` 时只受 ``limit`` 约束）；
    - 无硬上限时：``daily_cap`` 是 int 就返回它、是 ``None`` 就返回 ``None``（无限额）。
    """
    limit = DAILY_LIMITS.get(provider)
    if limit is not None:
        used = calls_today(db, provider, on=on) + int(extra_used)
        remaining = max(0, limit - used)
        return remaining if daily_cap is None else max(0, min(int(daily_cap), remaining))
    if daily_cap is None:
        return None
    return max(0, int(daily_cap))


__all__ = [
    'METERED_PROVIDERS',
    'DAILY_LIMITS',
    'calls_today',
    'record_system_call',
    'metered',
    'remaining_budget',
]
