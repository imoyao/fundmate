# -*- coding: utf-8 -*-
"""基金经理行的展示字段 enrich（源 CNB #1864）。

## 为什么需要它

自选列表的经理行此前只有 `manager_company`（所属公司），而头部已展示过公司名——
抽屉里再重复一次，信息量为零。用户要的是**有决策价值**的信息：代表作、从业年限、
任职年化（#1864）。

数据全在库里（`managers` / `fund_managers` / `manager_tenures` / `funds`，**同属
market 域**），无需外部接口、无需进主请求的额外往返：一次 IN 查询按 symbol 批量取齐。

## 口径（与详情页 `manager-profile` 同源，不另立一套）

- 从业年限：`managers.appointment_date` → `services.tenure_display.build_tenure_display`
  （`basis='em_days_derived'`，与详情页逐字同口径）；
- 最佳回报：`managers.best_return` → `build_return_display`（带符号的展示文本）；
- 代表作：`fund_managers.is_classic=True` 的基金名（最多 5 只）；没有经典标记时回退
  「当前在任」（`manager_tenures.current=True`）的基金名。**都没有就返回空列表**——
  不硬凑一只（同 `services/manager/representative_fund.py` 的诚实降级纪律）。

缺失一律不出值 / 留空（前端不渲染该条目），绝不写 0 或编造。
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.domains.funds.models import Fund, FundManager, Manager, ManagerTenure
from app.services.manager.tenure_display import build_return_display, build_tenure_display

#: 代表作最多给几只（抽屉信息密度：再多就成「在管基金列表」了）
MAX_REPRESENTATIVE_FUNDS = 5


def _representative_funds(db: Session, mgr_ids: list[int]) -> dict[int, list[str]]:
    """经理 → 代表作基金名（经典标记优先，缺则回退当前在任段）。"""
    if not mgr_ids:
        return {}
    out: dict[int, list[str]] = {}
    classic_rows = (
        db.query(FundManager.mgr_id, Fund.name)
        .join(Fund, Fund.id == FundManager.fund_id)
        .filter(FundManager.mgr_id.in_(mgr_ids), FundManager.is_classic.is_(True))
        .order_by(FundManager.mgr_id, Fund.id)
        .all()
    )
    for mgr_id, name in classic_rows:
        if name:
            out.setdefault(mgr_id, []).append(name)

    missing = [m for m in mgr_ids if m not in out]
    if missing:
        current_rows = (
            db.query(ManagerTenure.mgr_id, Fund.name)
            .join(Fund, Fund.id == ManagerTenure.fund_id)
            .filter(ManagerTenure.mgr_id.in_(missing), ManagerTenure.current.is_(True))
            .order_by(ManagerTenure.mgr_id, ManagerTenure.start_date.desc())
            .all()
        )
        for mgr_id, name in current_rows:
            if name:
                out.setdefault(mgr_id, []).append(name)
    return {mgr_id: names[:MAX_REPRESENTATIVE_FUNDS] for mgr_id, names in out.items()}


def build_manager_display(mgr: Optional[Manager], reps: list[str]) -> dict:
    """单个经理 → 展示字段 dict（缺失留 None / 空列表）。"""
    if mgr is None:
        return {
            'manager_tenure_display': None,
            'manager_best_return_display': None,
            'manager_representative_funds': [],
        }
    tenure = build_tenure_display(mgr.appointment_date, 'em_days_derived')
    best = build_return_display(
        float(mgr.best_return) if mgr.best_return is not None else None,
    )
    return {
        'manager_tenure_display': tenure['text'] if tenure else None,
        'manager_best_return_display': best['text'] if best else None,
        'manager_representative_funds': list(reps or []),
    }


def lookup_manager_display(db: Session, symbol_or_code: str) -> dict:
    """单条路径（无批量 ctx 时）：按 symbol 查经理并组装展示字段。"""
    from app.services.watchlist.watchlist_service import lookup_manager

    mgr = lookup_manager(symbol_or_code, db)
    if mgr is None:
        return build_manager_display(None, [])
    reps = _representative_funds(db, [mgr.id]).get(mgr.id, [])
    return build_manager_display(mgr, reps)


def batch_representative_funds(db: Session, mgr_by_symbol: dict) -> dict[str, list[str]]:
    """批量取经理代表作：`{symbol: [基金名, …]}`（一次 IN 查询）。"""
    mgr_ids = sorted({m.id for m in mgr_by_symbol.values() if getattr(m, 'id', None)})
    reps = _representative_funds(db, mgr_ids)
    return {symbol: reps.get(mgr.id, []) for symbol, mgr in mgr_by_symbol.items()}


def batch_manager_display(db: Session, mgr_by_symbol: dict) -> dict[str, dict]:
    """批量路径：`{symbol: display dict}`（一次 IN 查询取代表作）。"""
    mgr_ids = sorted({m.id for m in mgr_by_symbol.values() if getattr(m, 'id', None)})
    reps = _representative_funds(db, mgr_ids)
    return {symbol: build_manager_display(mgr, reps.get(mgr.id, [])) for symbol, mgr in mgr_by_symbol.items()}


__all__ = [
    'MAX_REPRESENTATIVE_FUNDS',
    'batch_manager_display',
    'batch_representative_funds',
    'build_manager_display',
    'lookup_manager_display',
]
