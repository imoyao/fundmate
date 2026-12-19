# -*- coding: utf-8 -*-
"""提醒条数配额（源 CNB #1684 二轮：免费 10 条、付费不限）。

## 口径（用户原话）
「默认设置 10 个，付费用户设置不限制」——指的是**提醒规则的条数**：
一条规则 = 一个标的一个类型（`watchlist_alerts` 的一行）。

## 付费判据不新造枚举
全仓已有权益表 `entitlements`（`services/entitlement_check.py`，白名单 `PRO_FEATURES`）。
但「提醒扩容」不是 Pro 模块（Pro 是 pro-insight / pro-risk / pro-allocation / pro-status
四个内容模块），故**不往 PRO_FEATURES 里塞**（那会让 4 个模块的语义被污染，
且 `guard_pro_endpoint_registry` 的判据是「Pro 端点必须挂权益校验」）。

改为读一条**通用**事实：本家庭在 `entitlements` 里**存在任一 granted=True 且未过期的
权益** ⇒ 视为付费用户（与 `product_pro_status.paywall_required` 的判据同源，
`paywall_required=False` 的那种家庭）。这样不新增表、不新增枚举、不新增迁移。

## 边界
- 超限时**不静默丢弃**：抛 `AlertQuotaExceeded`（视图转 429 + 专用 error_code），
  前端才能渲染「已到 10 条上限，去开通」而不是「保存失败」。
- 家庭默认（`watchlist_alert_settings`）不计条数——它不是「一条规则」，
  而是「没有单独设过提醒的标的用的口径」，全户共享一份。
- 停用（`is_active=False`）的规则**仍计条数**：它占着一行，且可被重新启用
  （否则「关掉再新增」能绕过上限）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import SBException
from app.domains.entitlements.models import Entitlement
from app.domains.watchlist.models import WatchlistAlert, WatchlistItem

#: 免费家庭的提醒规则条数上限（用户 2026-12-19 给定：默认 10 个）。
FREE_ALERT_LIMIT = 10

#: 超限专用错误码：与通用 400/429 区分，前端据它渲染「去开通」而非「保存失败」。
#: 未登记进 `ErrorCode` 枚举 —— 那会动 `core/exceptions.py` 的行数基线（冻结，只减不增），
#: 而本码只被「提醒配额」一个语义使用，`SBException(code=...)` 接受任意整数。
ALERT_QUOTA_EXCEEDED_CODE = 3006


@dataclass(frozen=True)
class AlertQuota:
    """本家庭的提醒配额（`limit=None` 表示不限）。"""

    used: int
    limit: Optional[int]
    is_paid: bool

    @property
    def remaining(self) -> Optional[int]:
        if self.limit is None:
            return None
        return max(0, self.limit - self.used)

    @property
    def exceeded(self) -> bool:
        return self.limit is not None and self.used >= self.limit

    def to_dict(self) -> dict:
        return {
            'used': self.used,
            'limit': self.limit,
            'remaining': self.remaining,
            'is_paid': self.is_paid,
        }


def is_paid_family(db: Session, family_id: int) -> bool:
    """付费判据：`entitlements` 中存在任一 **granted 且未过期** 的权益。

    与 `product_pro_status` 的 `paywall_required` 同源（那边判「一条都没开通」），
    故「Pro 面板不挂付费墙的家庭」= 「提醒条数不限的家庭」，两个口径不会分叉。
    """
    now = datetime.utcnow()
    rows = db.query(Entitlement).filter(Entitlement.family_id == family_id, Entitlement.granted.is_(True)).all()
    return any(r.expires_at is None or r.expires_at > now for r in rows)


def count_rules(db: Session, family_id: int) -> int:
    """本家庭当前的**规则条数**（含停用行，见模块 docstring 的边界说明）。"""
    items = db.query(WatchlistItem.id).filter(WatchlistItem.family_id == family_id).all()
    item_ids = [i.id for i in items]
    if not item_ids:
        return 0
    return db.query(WatchlistAlert).filter(WatchlistAlert.item_id.in_(item_ids)).count()


def get_quota(db: Session, family_id: int) -> AlertQuota:
    paid = is_paid_family(db, family_id)
    return AlertQuota(used=count_rules(db, family_id), limit=None if paid else FREE_ALERT_LIMIT, is_paid=paid)


def quota_payload(db: Session, family_id: int) -> dict:
    """端点下发用：`{used, limit, remaining, is_paid}`（`limit=null` 即不限）。"""
    return get_quota(db, family_id).to_dict()


def ensure_can_add(db: Session, family_id: int, *, adding: int = 1) -> None:
    """新增 `adding` 条规则前校验配额；超限抛 `SBException(429 / 3006)`。"""
    quota = get_quota(db, family_id)
    if quota.limit is None:
        return
    if quota.used + adding <= quota.limit:
        return
    raise SBException(
        code=ALERT_QUOTA_EXCEEDED_CODE,
        message=f'免费版最多 {FREE_ALERT_LIMIT} 条提醒，当前已用 {quota.used} 条',
        status_code=429,
        detail={
            'used': quota.used,
            'limit': quota.limit,
            'feature': 'watchlist-alert-quota',
        },
    )
