# -*- coding: utf-8 -*-
"""事实层「经理在管 / 曾管基金」清单（#4157，代表作在线核对输入）。

## 为什么单独建这一块

`manager-deep-analysis` 原本只暴露相关性分析用的 ``fund_codes``（在管 + 曾管的
混合集合），判断层的 ``representative_products`` 没有可机器核对的归属真相源，
LM 可能写出「看起来合理」但不属于该经理的基金代码。本模块把 ``manager_funds``
作为确定性事实块并入 fact bundle（并进 ``fact_fingerprint``），供 QC 逐只校验。

## 在任判据（只用 F10 任期，不用东财全量关联表）

- ``fund_managers`` 是无粒度的历史关联，实测仍把已卸任的基金列为现任（张坤 005827）；
- ``manager_tenures`` 的 ``current`` / ``end_date IS NULL`` 才是在任判据；
- **任期从未回填 → 未知，不当在任**（fail-closed，宁可收紧 QC 也不放行未核实代码）。

数据域：只查 market 域 ``Fund / FundManager / ManagerTenure``，不碰 user 域。
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from sqlalchemy.orm import Session

from app.domains.funds.models import Fund, FundManager, Manager, ManagerTenure
from app.services.manager.manager_profile import pick_effective_tenure


def fund_names_for_codes(db: Session, codes: Sequence[str]) -> Dict[str, str]:
    """基金代码 → 名称（报告页展示「名称 + 编码」与内链用，缺失的代码不塞占位）。"""
    clean = sorted({c for c in codes if c})
    if not clean:
        return {}
    rows = db.query(Fund.fund_code, Fund.name).filter(Fund.fund_code.in_(clean)).all()
    return {code: name for code, name in rows if code and name}


def payload_fund_codes(payload: Dict[str, Any]) -> List[str]:
    """聚合结果里出现过的基金代码：代表作 + 经理在管/曾管清单（代表产品推荐必在其中）。"""
    codes: List[str] = []
    subject = (payload.get('subject') or {}).get('fund_code')
    if subject:
        codes.append(subject)
    funds = payload.get('manager_funds') or {}
    for key in ('active_codes', 'known_codes', 'classic_codes'):
        codes.extend(funds.get(key) or [])
    return codes


def attach_fund_names(db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    """给响应补 `fund_names`；名称是展示信息，随读随取，不进指纹也不因此重算。"""
    payload['fund_names'] = fund_names_for_codes(db, payload_fund_codes(payload))
    return payload


def build_manager_funds_fact(db: Session, manager: Manager) -> Dict[str, Any]:
    """返回 ``{'active_codes': [...], 'known_codes': [...], 'classic_codes': [...]}``（升序去重）。"""
    rows = (
        db.query(
            Fund.fund_code,
            FundManager.fund_id,
            FundManager.is_classic,
        )
        .join(FundManager, FundManager.fund_id == Fund.id)
        .filter(FundManager.mgr_id == manager.id)
        .order_by(Fund.fund_code)
        .all()
    )
    by_fund: Dict[int, List[ManagerTenure]] = {}
    fund_ids = {row[1] for row in rows}
    if fund_ids:
        for tenure in (
            db.query(ManagerTenure)
            .filter(ManagerTenure.mgr_id == manager.id, ManagerTenure.fund_id.in_(fund_ids))
            .all()
        ):
            by_fund.setdefault(tenure.fund_id, []).append(tenure)

    active: set = set()
    classic: set = set()
    known: set = set()
    for fund_code, fund_id, is_classic in rows:
        if not fund_code:
            continue
        known.add(fund_code)
        if is_classic:
            classic.add(fund_code)
        tenure = pick_effective_tenure(by_fund.get(fund_id, []))
        # 任期缺行 = 未知，不视作在任；current 与 end_date 短暂分叉时以 current 为准
        if tenure is not None and (tenure.current or tenure.end_date is None):
            active.add(fund_code)
    return {
        'active_codes': sorted(active),
        'known_codes': sorted(known),
        'classic_codes': sorted(classic),
    }


__all__ = ['attach_fund_names', 'build_manager_funds_fact', 'fund_names_for_codes', 'payload_fund_codes']
