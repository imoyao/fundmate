# -*- coding: utf-8 -*-
"""Pro 单档继承判据（源 CNB #1941，D196）。

**为什么单独一个文件**：判据要同时服务门禁（``check_entitlement``）与状态位
（``get_pro_status``），而 ``entitlement_check.py`` 已顶在体量基线（109 行 / cc 7）。
把「谁算 Pro」这一件事收在这里，两处都只调它——**不复制第二份判据**（状态位说
未开通、端点却放行，比两边都拦更坏）。

## 判据

| 情况 | 结果 |
|---|---|
| 请求的 feature **有行** | 以该行为准：granted 且未过期 → 放行；否则 `not_granted` / `expired` |
| feature 没有行，但家庭有任一有效 Pro 行 | **继承放行**（Pro 单档，不按模块卖） |
| 一条有效行都没有 | `not_granted` |

有行时以行为准，是为了让「显式撤销 / 过期」仍然生效；没有行时继承，是为了不让
**每新增一个权益位都给存量 Pro 家庭加一道墙**（#1941：D194 加 ``pro-diagnosis``
后，只有旧 4 位的 Pro 家庭点开基金体检被 403 + 1007 拦下）。
"""

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.domains.entitlements.models import Entitlement

#: 判据用到的权益键集合由调用方传入（``entitlement_check.PRO_FEATURES``）——
#: 本模块不反向 import 它，避免循环依赖。


def _is_active(row: Entitlement, now: datetime) -> bool:
    """这一行此刻是否有效（granted 且未过期）。"""
    return bool(row.granted) and (row.expires_at is None or row.expires_at >= now)


def _result_of(row: Entitlement, now: datetime) -> tuple[bool, Optional[str], str]:
    """把一行权益翻译成 ``(granted, expires_at, reason)``（放行 / 撤销 / 过期三态）。"""
    expires = row.expires_at.isoformat() if row.expires_at else None
    if not row.granted:
        return False, None, 'not_granted'
    if row.expires_at is not None and row.expires_at < now:
        return False, expires, 'expired'
    return True, expires, 'ok'


def _family_rows(db: Session, family_id: int, features: frozenset[str]) -> list[Entitlement]:
    """本家庭在白名单内的全部权益行（继承判据与逐位判定共用一次查询）。"""
    return db.query(Entitlement).filter(Entitlement.family_id == family_id, Entitlement.feature.in_(features)).all()


def resolve(db: Session, family_id: int, feature: str, features: frozenset[str]) -> tuple[bool, Optional[str], str]:
    """单个 feature 的放行判定（含 Pro 单档继承）。"""
    now = datetime.utcnow()
    rows = _family_rows(db, family_id, features)
    own = next((r for r in rows if r.feature == feature), None)
    row = own or next((r for r in rows if _is_active(r, now)), None)
    if row is None:
        return False, None, 'not_granted'
    return _result_of(row, now)


def status_map(db: Session, family_id: int, features: frozenset[str]) -> dict:
    """全部 feature 的状态位（与 :func:`resolve` 同一判据，不另立口径）。"""
    now = datetime.utcnow()
    rows = _family_rows(db, family_id, features)
    by_feature = {r.feature: r for r in rows}
    active = next((r for r in rows if _is_active(r, now)), None)

    result = {}
    for f in features:
        row = by_feature.get(f) or active
        result[f] = {
            'granted': bool(row and _is_active(row, now)),
            'expires_at': row.expires_at.isoformat() if row and row.expires_at else None,
        }
    return result
