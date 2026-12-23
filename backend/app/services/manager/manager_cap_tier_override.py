# -*- coding: utf-8 -*-
"""经理市值档的**用户认定**（读写 `manager_cap_tier_overrides`，user 域）。

## 边界：本模块只碰 user 域

`manager_analysis_cache` 在 market 域、本表在 user 域，两者**不 join**、也**不共用会话**
（`check_cross_domain_query.py` 会拦）。视图层先读本表拿到认定、再喂给 market 域的分析
服务——编排留在视图，两个服务各自单域。

## 为什么改档位必须回写 `updated_at`

档位进分析缓存的指纹。若 `updated_at` 不刷新，同一个 `(tier, updated_at)` 会命中旧指纹，
用户改完档位打开页面还是旧结论——就是 `refresh` 兜底成「返旧值」的同一个坑。
故 `set_override` 一定改 `tier` 与 `updated_at`（即便 tier 值没变，也要动 `updated_at`：
用户「重新确认」这个动作本身会更新 `suggested_tier` 留痕）。
"""

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.users.models import CAP_TIER_CHOICES, ManagerCapTierOverride
from app.services.manager.manager_code import bare_manager_code


def get_override(db: Session, family_id: int, mgr_code: str) -> Optional[Dict[str, Any]]:
    """读用户认定；无则 `None`（不是错误，绝大多数经理都没有）。"""
    row = (
        db.query(ManagerCapTierOverride)
        .filter(
            ManagerCapTierOverride.family_id == family_id,
            ManagerCapTierOverride.mgr_code == bare_manager_code(mgr_code),
        )
        .first()
    )
    if row is None:
        return None
    return {
        'tier': row.tier,
        'note': row.note,
        'suggested_tier': row.suggested_tier,
        'updated_at': row.updated_at.isoformat() if row.updated_at else None,
    }


def set_override(
    db: Session,
    family_id: int,
    mgr_code: str,
    tier: str,
    note: Optional[str] = None,
    suggested_tier: Optional[str] = None,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """写入/更新认定（幂等 upsert）。`tier` 不在白名单时抛 `ValueError`。

    `suggested_tier` 是**保存当时**算法的建议档，只做留痕：事后能回答
    「他当时是推翻了我们，还是确认了我们」——这条对后续标定阈值很有用。
    """
    code = bare_manager_code(mgr_code)
    if not code:
        raise ValueError('mgr_code 不能为空')
    if tier not in CAP_TIER_CHOICES:
        raise ValueError(f'市值档取值非法：{tier}（可选：{"、".join(CAP_TIER_CHOICES)}）')

    row = (
        db.query(ManagerCapTierOverride)
        .filter(ManagerCapTierOverride.family_id == family_id, ManagerCapTierOverride.mgr_code == code)
        .first()
    )
    if row is None:
        row = ManagerCapTierOverride(family_id=family_id, mgr_code=code, tier=tier)
        db.add(row)
    row.tier = tier
    row.note = note
    row.suggested_tier = suggested_tier
    row.updated_at = now_shanghai()
    if user_id is not None:
        row.created_by = user_id
    db.commit()
    return get_override(db, family_id, code) or {}


def clear_override(db: Session, family_id: int, mgr_code: str) -> bool:
    """撤销认定（回到纯数据推定）。返回是否真的删掉了一行。"""
    deleted = (
        db.query(ManagerCapTierOverride)
        .filter(
            ManagerCapTierOverride.family_id == family_id,
            ManagerCapTierOverride.mgr_code == bare_manager_code(mgr_code),
        )
        .delete()
    )
    db.commit()
    return bool(deleted)


__all__ = ['get_override', 'set_override', 'clear_override', 'CAP_TIER_CHOICES']
