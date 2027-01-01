# -*- coding: utf-8 -*-
"""经理「代表作」的公开出参装配（#1864 · owner 2026-12-21 拍板的四条口径）。

## 口径在哪儿

**挑选规则不在本模块**——只在 :func:`app.services.manager.representative_fund.select_representative`
一份；**候选取数**在 :mod:`app.services.manager.manager_representative_candidates`
（批量 CTE + 一次 IN，消除单只经理逐候选 2 条点查的 N+1）。本模块只负责把候选交给
选择函数，并把选中行转成 ``manager-profile`` / ``manager-holdings`` / 自选展示的公开出参。

## 为什么任期年化「现算」而不是加一张定时表

owner 问过「按任期切片会不会计算量比较大、要不要定时存进经理表」。实测成本：

- 只在**经理详情页被打开时**算一位经理，不是全库 4309 位批量算；
- 每位经理候选 ≤ 42 只（实测极大值），只有「在任且满 365 天」的才去取净值；
- 每只候选只取**两个点**（任期起点后首个净值、任期终点/今日末个净值）——批量 CTE
  里每行仍是 `daily_worth(fund_code, date)` 唯一索引点查，不是把整条序列读出来
  再切片（与 `fund_tenure_returns` 的全序列读取刻意不同，那份要喂图）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.manager.manager_representative_candidates import (
    _annualized,  # noqa: F401 - 单只年化，保留内部导入点
    _candidates,  # noqa: F401 - manager_evidence_deep / product_evidence 直接 import
    _candidates_multi,
    is_equity_type,  # noqa: F401 - 对外公共出口，保留原导入路径
)
from app.services.manager.representative_fund import select_representative


def select_representative_candidate(db: Session, mgr_id: int, as_of: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """选中的候选行（含内部 ``fund_id``）；无合格在任段返回 ``None``。

    ``fund_id`` 是给 ``manager-holdings`` 用的内部键（它要按 id 取重仓），
    不出现在 ``manager-profile`` 的公开出参里（见 :func:`build_manager_representative`）。
    """
    base = as_of or date.today()
    return select_representative(_candidates(db, mgr_id, base))


def _representative_payload(picked: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """选中行 → `manager-profile` / 自选展示的公开出参（不含内部 `fund_id`）。"""
    if picked is None:
        return None
    return {
        'fund_code': picked['fund_code'],
        'fund_name': picked['fund_name'],
        'fund_type': picked.get('fund_type'),
        'start_date': picked.get('start_date'),
        'tenure_days': int(picked.get('days_in_office') or 0),
        'annualized_return': picked.get('annualized_return'),
        'is_co_managed': bool(picked.get('is_co_managed')),
        'is_classic': bool(picked.get('is_classic')),
        # 口径原文随值下发：前端只放进问号悬停提示，不铺在页面上（owner 2026-12-21）
        'basis': picked['basis'],
    }


def build_manager_representative(db: Session, mgr_id: int, as_of: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """一位经理的代表作（``None`` = 没有任何合格在任段，诚实空缺、不硬凑）。"""
    return _representative_payload(select_representative_candidate(db, mgr_id, as_of=as_of))


def _representative_picks(db: Session, mgr_ids: List[int], as_of: Optional[date] = None) -> Dict[int, Dict[str, Any]]:
    """`{mgr_id: 选中行}`（带 ``fund_code`` / ``basis``）；无合格候选不出键。

    多位经理一次批量取候选（`_candidates_multi`），不逐个 `select_representative_candidate`。
    """
    ids = sorted(set(mgr_ids))
    if not ids:
        return {}
    base = as_of or date.today()
    candidates = _candidates_multi(db, ids, base)
    picks: Dict[int, Dict[str, Any]] = {}
    for mgr_id in ids:
        picked = select_representative(candidates.get(mgr_id, []))
        if picked and picked.get('fund_code'):
            picks[mgr_id] = picked
    return picks


def batch_manager_representatives(
    db: Session, mgr_ids: List[int], as_of: Optional[date] = None
) -> Dict[int, Dict[str, Any]]:
    """多位经理的代表作公开出参 `{mgr_id: payload}`（自选 / 列表批量场景用）。

    与逐位 `build_manager_representative` 同口径同结构；无合格候选的经理不出键。
    """
    return {
        mgr_id: payload
        for mgr_id, picked in _representative_picks(db, mgr_ids, as_of=as_of).items()
        if (payload := _representative_payload(picked)) is not None
    }


def representative_fund_codes(db: Session, mgr_ids: List[int], as_of: Optional[date] = None) -> Dict[int, str]:
    """`{mgr_id: 代表作基金码}`（基金详情页用：判断「这一只是不是该经理的代表作」）。

    逐位经理现算——一只基金的在任经理通常 1~3 位，比给全库建快照便宜得多。
    某位经理无合格候选（缺任期 / 全是新任期）就不出键，调用方按 False 处理。
    """
    return {mgr_id: picked['fund_code'] for mgr_id, picked in _representative_picks(db, mgr_ids, as_of=as_of).items()}


def mark_representatives(
    db: Session, managers: List[Dict[str, Any]], as_of: Optional[date] = None
) -> List[Dict[str, Any]]:
    """给基金详情页的经理条目补 ``is_representative`` 与 ``representative_basis``。

    判据仍用同一份 :func:`select_representative_candidate`（在任满 1 年 + 权益优先 +
    任期年化），**不在基金页另立一套「最简单的那条」**——否则同一经理在两张页面上
    会指向两只不同的代表作。``mgr_code`` → ``managers.id`` 的查表只此一次。

    ``representative_basis`` 是**该经理**的代表作口径原文（有代表作才给，否则 None）：
    基金页那枚「代表作」小标的悬停文案读它，**不在前端另抄一份口径**——口径原文只在
    ``BASIS`` 一处，否则后端改口径时经理页会变、基金页不变（PR #1869 评审 P3）。
    """
    from app.domains.funds.models import Manager

    codes = [m.get('mgr_code') for m in managers if m.get('mgr_code')]
    if not codes:
        return managers
    id_by_code = dict(db.query(Manager.mgr_code, Manager.id).filter(Manager.mgr_code.in_(codes)).all())
    picks = _representative_picks(db, list(id_by_code.values()), as_of=as_of)
    for item in managers:
        mgr_id = id_by_code.get(item.get('mgr_code'))
        picked = picks.get(mgr_id) if mgr_id else None
        # 该经理无合格候选时 picks 里没有键 ⇒ 一律 False（不猜）
        item['is_representative'] = bool(picked and picked.get('fund_code') == item.get('fund_code'))
        # 口径文案归**经理**不归这一只基金：该经理有代表作就带出来（本页是不是那只看
        # `is_representative`），没有代表作给 None
        item['representative_basis'] = picked['basis'] if picked else None
    return managers


__all__ = [
    'batch_manager_representatives',
    'build_manager_representative',
    'is_equity_type',
    'mark_representatives',
    'representative_fund_codes',
    'select_representative_candidate',
]
