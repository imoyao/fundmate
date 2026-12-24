# -*- coding: utf-8 -*-
"""``manager_tenures`` 写入器（#3733）：把 F10 抓到的**全部**任期分段幂等落库。

## 为什么从 ``manager_tenure_job`` 拆出来

原 ``_save_data`` 对每个 (基金, 经理) 只调 ``find_tenure`` 取「仍在任 / 最后一段」，
adapter 已解析出的历史段被直接丢弃（实测张坤在 005827 两段只落一段）。改为遍历
该经理的全部段后，「取段 + 幂等 upsert + current 唯一 + 统计」集中在一个函数里会
顶破 ``scripts/guard_service_size.py`` 的冻结基线，故把写入语义下沉到本模块，
job 只保留编排壳（调用 → flush/commit → 记 stats）。

## 写入口径（改动前请读完）

1. **幂等键 = (fund_id, mgr_id, start_date)**（``uq_manager_tenures_fund_mgr_start``）：
   同一段反复抓取只落一行，已有则改、没有则插；
2. **``end_date`` 允许变**：在任段下次抓到时若已带卸任日，必须更新 ——
   「任职起止」这个字段的全部价值就在这条；``start_date`` 变了则视为**另一段**；
3. **``current`` 唯一**：同 (基金, 经理) 下只有「最新一个 ``end_date`` 为空的段」为
   True；本轮没有任何在任段时，库里遗留的 current=True 行一律让位（否则读侧按
   current 筛代表作会选错人）；
4. **不造关系**：只处理 ``fund_managers`` 里已有的 (基金, 经理) 组合；
5. **同值不写**：三个字段都没变时跳过（``unchanged`` 计数，``n_changed`` 是真实变更数）；
6. **重复段去重**：上游同一 ``start_date`` 出现多条时只取一条（优先在任段），
   避免撞唯一键。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.domains.funds.models import Fund, FundManager, Manager, ManagerTenure


def _dedupe_by_start(mine: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """同一 ``start_date`` 多条时保留一条：优先 ``end_date is None``（在任段）。"""
    chosen: Dict[date, Dict[str, Any]] = {}
    for seg in mine:
        start = seg.get('start_date')
        if start is None:
            continue
        prev = chosen.get(start)
        if prev is None or (prev.get('end_date') is not None and seg.get('end_date') is None):
            chosen[start] = seg
    return [chosen[d] for d in sorted(chosen)]


def tenures_of(rows: Iterable[Dict[str, Any]], manager_name: str) -> List[Dict[str, Any]]:
    """某经理在该基金的全部任期分段（按起始日升序，按 ``start_date`` 去重）。

    与 ``adapters.manager_tenure.find_tenure``（只取当前/末段）相对：全量落库必须
    看到**全部**段，否则历史任期永远补不进 ``manager_tenures``。
    """
    name = (manager_name or '').strip()
    if not name:
        return []
    mine = [r for r in rows if r.get('manager_name') == name and r.get('start_date') is not None]
    return _dedupe_by_start(mine)


def _upsert_segment(
    db: Session,
    fund_id: int,
    mgr_id: int,
    seg: Dict[str, Any],
    is_current: bool,
    stats: Dict[str, int],
) -> None:
    """按 ``(fund_id, mgr_id, start_date)`` 幂等写一段；同值不写。"""
    row = (
        db.query(ManagerTenure)
        .filter(
            ManagerTenure.fund_id == fund_id,
            ManagerTenure.mgr_id == mgr_id,
            ManagerTenure.start_date == seg['start_date'],
        )
        .first()
    )
    if row is None:
        db.add(
            ManagerTenure(
                fund_id=fund_id,
                mgr_id=mgr_id,
                start_date=seg['start_date'],
                end_date=seg.get('end_date'),
                current=is_current,
                source='jjjl_f10',
            )
        )
        stats['inserted'] += 1
        return
    dirty = False
    if row.end_date != seg.get('end_date'):
        row.end_date = seg.get('end_date')
        dirty = True
    if row.current != is_current:
        row.current = is_current
        dirty = True
    if dirty:
        stats['updated'] += 1
    else:
        stats['unchanged'] += 1


def _enforce_unique_current(db: Session, fund_id: int, mgr_id: int, active_start: Optional[date]) -> None:
    """同 (基金, 经理) 只允许 ``active_start`` 那一段 ``current=True``，其余一律让位。"""
    rows = (
        db.query(ManagerTenure)
        .filter(
            ManagerTenure.fund_id == fund_id,
            ManagerTenure.mgr_id == mgr_id,
            ManagerTenure.current.is_(True),
        )
        .all()
    )
    for row in rows:
        if active_start is None or row.start_date != active_start:
            row.current = False


def _save_manager(
    db: Session,
    fund_id: int,
    mgr_id: int,
    segs: List[Dict[str, Any]],
    stats: Dict[str, int],
) -> None:
    """写某经理的全部任期段并维护 ``current`` 唯一。"""
    active = [s for s in segs if s.get('end_date') is None]
    active_start = max((s['start_date'] for s in active), default=None)
    for seg in segs:
        stats['matched'] += 1
        is_current = seg.get('end_date') is None and seg['start_date'] == active_start
        _upsert_segment(db, fund_id, mgr_id, seg, is_current, stats)
    _enforce_unique_current(db, fund_id, mgr_id, active_start)


def save_tenure_segments(db: Session, new_data: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """把 F10 抓到的任期分段写进 ``manager_tenures``，返回统计。

    ``new_data`` 形如 ``[{'fund_code': '005827', 'segments': [...]}, ...]``。
    对库里没有关联的 (基金, 经理) 组合**直接跳过** —— 关系只由经理全量表决定，
    不凭任期数据反向造关系。
    """
    stats = {
        'scanned': 0,
        'matched': 0,
        'unchanged': 0,
        'inserted': 0,
        'updated': 0,
        'no_rel': 0,
    }

    for item in new_data:
        fund = db.query(Fund).filter(Fund.fund_code == item['fund_code']).first()
        if fund is None:
            stats['no_rel'] += 1
            continue
        stats['scanned'] += 1

        rels = (
            db.query(Manager.id, Manager.name)
            .join(FundManager, FundManager.mgr_id == Manager.id)
            .filter(FundManager.fund_id == fund.id)
            .all()
        )
        if not rels:
            stats['no_rel'] += 1
            continue

        segments = item.get('segments') or []
        for mgr_id, mgr_name in rels:
            segs = tenures_of(segments, mgr_name)
            if not segs:
                continue
            _save_manager(db, fund.id, mgr_id, segs, stats)

    return stats
