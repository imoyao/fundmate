# -*- coding: utf-8 -*-
"""经理深度分析的月度配额（#4038，复用 `user_usage` 通用用量表）。

## 口径（2026-12-27 起：对 Pro 放开，默认不设月上限）

1. **默认不限制，保留限次能力**：`DEFAULT_MONTHLY_QUOTA = 0` 表示不设上限（当前对 Pro
   用户放开）；后续要对 Pro 限数量时只配 env `MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA=N`
   （正整数 = 每家庭每月最多首次分析 N 位经理），**不改代码**。`0` / 非法值回退为 0。
2. **不设上限仍记用量**：`period_date` 取当月 1 日（自然月起日），`count` 记本月已发生的
   「首次分析」次数（新经理 / 新输入指纹各算一次）——放开期间只累计不拦截，
   后续恢复上限时能直接看到历史用量。
3. **按 `family_id` 家庭共享**：`user_id` 列存 `family_id`（与 `entitlements.family_id`
   同一口径），故同一家庭所有成员共用一份月度配额；与 OCR 按真实 `user_id` 计数
   靠 `feature` 区分，唯一键不冲突。
4. **记「首次分析」而非「打开页面」**：扣额动作由 `manager_deep_analysis` 在确认
   `(mgr_code, fingerprint)` 缓存行不存在（即真正要新算）之前触发——命中缓存 0 扣额，
   `refresh` 覆盖已有行也不重复扣额，超限在开算前即以 `USAGE_LIMIT_EXCEEDED` 中止。
5. **判定取「当前生效配额」而非行内旧值**：每次读写把行内 `quota` 对齐到
   `monthly_quota()`。否则放开前按 20/月 写下、已用满的 2026-12 行在放开后仍会被卡死。

## 为什么复用 `user_usage` 而不是新建配额表

`pricing-tier.md` §5 定稿「拒绝每功能建表，统一用量表」：`user_usage` 的唯一键
`(user_id, feature, period_date)` 已承载 OCR / 免费模型等按周期计量的功能。
本功能只是再注册一个 `feature` 枚举，不新建表、不改家庭共享口径。

## 并发

条件更新 `count = count + 1 WHERE count < quota` 保证不会超发；单实例首行创建竞态
由进程内锁兜（单实例是本仓硬约束，见 #1294）。
"""

import os
import threading
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ErrorCode, SBException
from app.core.time_utils import today_shanghai
from app.domains.usage.models import UserUsage
from app.services.manager.manager_cap_tier_override import get_override as get_cap_tier_override
from app.services.manager.manager_deep_analysis import build_manager_deep_analysis

#: `user_usage.feature` 枚举：与权益键 `manager-deep-analysis` 区分（下划线风格同 `ocr_import`）
QUOTA_FEATURE = 'manager_deep_analysis'

#: 默认「N 个经理/月」；**0 = 不设上限**（2026-12-27：当前对 Pro 放开，后续要限数量时
#: 用 env `MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA=N` 恢复，不改代码）
DEFAULT_MONTHLY_QUOTA = 0
_QUOTA_LOCK = threading.Lock()


def monthly_quota() -> int:
    """本月每家庭可首次分析的经理数上限；0 = 不限制。"""
    raw = os.getenv('MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA')
    if raw is None or not raw.strip():
        return DEFAULT_MONTHLY_QUOTA
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_MONTHLY_QUOTA


def month_period(today: Optional[date] = None) -> date:
    """自然月周期标识：当月 1 日（`user_usage.period_date` 是 Date 列）。"""
    d = today or today_shanghai()
    return date(d.year, d.month, 1)


def _find_row(db: Session, family_id: int, period: date) -> Optional[UserUsage]:
    return (
        db.query(UserUsage)
        .filter(
            UserUsage.user_id == family_id,
            UserUsage.feature == QUOTA_FEATURE,
            UserUsage.period_date == period,
        )
        .first()
    )


def _get_or_create_row(db: Session, family_id: int, period: date) -> UserUsage:
    row = _find_row(db, family_id, period)
    if row is None:
        row = UserUsage(
            user_id=family_id,
            feature=QUOTA_FEATURE,
            period_date=period,
            count=0,
            quota=monthly_quota(),
        )
        db.add(row)
        db.flush()
    return row


def _sync_quota(row: UserUsage, effective: int) -> None:
    """把行内 `quota` 对齐到当前生效配额（放开 / 改额度后无需迁移历史行）。"""
    if row.quota != effective:
        row.quota = effective


def _status(row: UserUsage, effective: int, period: date) -> dict:
    unlimited = effective <= 0
    return {
        'used': row.count,
        'quota': effective,
        'remaining': None if unlimited else max(0, effective - row.count),
        'unlimited': unlimited,
        'period_date': period.isoformat(),
    }


def quota_status(db: Session, family_id: int, period: Optional[date] = None) -> dict:
    """查询本家庭本月配额状态，返回 `{used, quota, remaining, unlimited, period_date}`。"""
    p = period or month_period()
    effective = monthly_quota()
    row = _get_or_create_row(db, family_id, p)
    _sync_quota(row, effective)
    db.commit()
    return _status(row, effective, p)


def consume_first_analysis(db: Session, family_id: int, period: Optional[date] = None) -> dict:
    """原子消费一次「首次分析」配额；配置了上限且超限时抛 `SBException(3004 / 429)`。

    在 `build_manager_deep_analysis` 确认要新算（缓存行不存在）之后、开算之前调用，
    因此超限不会浪费一次本地计算，也不会写缓存。不设上限时只累计 `count`、不拦截。
    """
    p = period or month_period()
    effective = monthly_quota()
    with _QUOTA_LOCK:
        row = _get_or_create_row(db, family_id, p)
        _sync_quota(row, effective)
        filters = (
            UserUsage.user_id == family_id,
            UserUsage.feature == QUOTA_FEATURE,
            UserUsage.period_date == p,
        )
        if effective <= 0:
            db.query(UserUsage).filter(*filters).update(
                {UserUsage.count: UserUsage.count + 1}, synchronize_session=False
            )
        else:
            changed = (
                db.query(UserUsage)
                .filter(*filters, UserUsage.count < effective)
                .update({UserUsage.count: UserUsage.count + 1}, synchronize_session=False)
            )
            if not changed:
                db.rollback()
                raise SBException(
                    code=ErrorCode.USAGE_LIMIT_EXCEEDED.code,
                    message=f'本月经理深度分析额度已用完（{effective} 个经理/月），下月自动恢复',
                    status_code=ErrorCode.USAGE_LIMIT_EXCEEDED.http_status,
                    detail={
                        'feature': QUOTA_FEATURE,
                        'used': row.count,
                        'quota': effective,
                        'period_date': p.isoformat(),
                    },
                )
        db.commit()
        db.refresh(row)
        return _status(row, effective, p)


def build_with_quota(
    user_db: Session,
    market_db: Session,
    family_id: int,
    mgr_code: str,
    refresh: bool = False,
    legs: Optional[str] = None,
) -> Optional[dict]:
    """跨域编排：读市值档认定（user 域）+ 按家庭配额（user 域）+ 算分析（market 域）。

    会话生命周期与「不 join」由视图层掌管，本函数只接收两个已开的 session，
    不自己开会话、不做跨域查询——把编排收进 service 是为了让视图保持 HTTP 编排
    厚度（`check_view_thickness.py` 基线冻结），不是把业务规则塞回视图。
    """
    override = get_cap_tier_override(user_db, family_id, mgr_code)
    data = build_manager_deep_analysis(
        market_db,
        mgr_code,
        refresh=refresh,
        tier_override=override,
        on_first_analysis=lambda: consume_first_analysis(user_db, family_id),
        # 因子腿预设（#4042）原样透传：解析与校验在 `manager_legs`，本层不掺口径
        legs=legs,
    )
    # 账户层面 XIRR 属 user 域私有数据，只在返回前注入，不写 market 域共享缓存（#4195）
    from app.services.manager.manager_evidence_account import attach_account_return  # noqa: PLC0415

    return attach_account_return(user_db, family_id, data)


__all__ = [
    'QUOTA_FEATURE',
    'DEFAULT_MONTHLY_QUOTA',
    'monthly_quota',
    'month_period',
    'quota_status',
    'consume_first_analysis',
    'build_with_quota',
]
