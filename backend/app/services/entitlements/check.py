# -*- coding: utf-8 -*-
"""权益核心校验逻辑（纯函数，零框架耦合，可迁移到 FastAPI 复用）。

设计原则：
- 白名单制：未显式登记的 feature 默认拒绝（fail-closed）
- 纯业务逻辑：无 Flask/FastAPI 依赖，仅依赖 SQLAlchemy Session
- 单一事实源：Entitlement 表是唯一权威
- **Pro 是单档**（pricing-tier.md 只有 free / Pro，不按模块卖）：家庭在
  ``PRO_FEATURES`` 里任一有效权益 ⇒ 这户就是 Pro ⇒ 全部 Pro 模块放行。
  逐模块行是运营记录 / 显式控制：请求的 feature 有行以行为准（撤销、过期照旧拦），
  没有行则继承 Pro 档。判据本体在 ``pro_entitlement_tier``（D196，源 CNB #1941）。
"""

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ErrorCode, SBException
from app.services.pro import pro_entitlement_tier as tier

# 白名单：显式登记才放行；新增 Pro 模块必须在此注册，否则默认拒绝。登记的是「运营可记的权益键」，不是可单独售卖的分档。
PRO_FEATURES = frozenset(
    {
        'pro-insight',
        'pro-risk',
        'pro-allocation',
        'pro-diagnosis',
        'pro-status',
        # 经理深度分析（2026-12-23，S3）：本地零边际成本，但属定价分层里的「独特价值」
        # （`pricing-tier.md` 准则 2）。按用户要求**从第一天就锁成付费**，不做先免费后收费
        # ——准则 3「免费 → 付费禁止」。
        'manager-deep-analysis',
        'pro-watchlist-capacity',  # 自选容量：免费 500 / Pro 不限（键名用「容量」，改值时不动语义）
    }
)


@dataclass(frozen=True)
class EntitlementResult:
    """校验结果载体。"""

    granted: bool
    expires_at: Optional[str] = None  # ISO8601 or None
    reason: Optional[str] = None  # 'ok' | 'not_granted' | 'expired'


def check_entitlement(db: Session, family_id: int, feature: str) -> EntitlementResult:
    """核心校验：纯业务逻辑，零框架耦合。

    Args:
        db: SQLAlchemy Session（已按数据域路由到 user 域）
        family_id: 家庭 ID
        feature: 功能键，必须在 PRO_FEATURES 白名单中

    Returns:
        EntitlementResult: granted=True 表示放行；False 附带 reason 供前端渲染付费墙

    Raises:
        SBException: feature 不在白名单中（400 INVALID_PARAMS）
    """
    if feature not in PRO_FEATURES:
        raise SBException(
            code=ErrorCode.INVALID_PARAMS.code,
            message=f'未知的 Pro 功能：{feature}',
            status_code=400,
        )

    granted, expires_at, reason = tier.resolve(db, family_id, feature, PRO_FEATURES)
    return EntitlementResult(granted=granted, expires_at=expires_at, reason=reason)


def get_pro_status(db: Session, family_id: int) -> dict:
    """一次性返回所有 Pro 功能的状态位（供 /pro/ 端点）。

    与 ``check_entitlement`` 同一判据（含 Pro 单档继承）：有行以行为准，没有行继承
    本家庭任一有效权益——否则状态位会与门禁说两套话（说未开通、端点却放行）。
    """
    return tier.status_map(db, family_id, PRO_FEATURES)
