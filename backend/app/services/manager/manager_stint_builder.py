# -*- coding: utf-8 -*-
"""由历任基金明细派生**公司级任职段**（``manager_stints``，#4197）。

## 一段怎么来

对某个 ``managers``（姓名 × 公司）行：

- 取它名下 ``manager_fund_history`` 的全部行（F10 表 B），按**解析后的基金公司**分组；
- 每组 = 一段：起始 = 组内最早 ``start_date``，结束 = 组内最晚 ``end_date``
  （任一行为「至今」则为 NULL 且在任）；
- 该经理 ``managers.company_id`` 对应公司必有一行（即使表 B 没覆盖到它）——
  在任状态以经理本人所属公司为准（``managers`` 表只存现任经理）；
- 解析不到公司的历史行**不生成段**（不猜，见 ``manager_company_resolver``）。

幂等键 ``mgr:{mgr_id}|{company}|{start}`` 稳定，重复跑同值不写；被派生的旧段
若本轮已不在派生集合里会被清掉（``source='derived_fund_history'``），人工段
（``source='manual'`` / ``resume_text``）永不被派生清理。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import FundCompany, Manager, ManagerFundHistory, ManagerStint

DERIVED_SOURCE = 'derived_fund_history'


def _group_key(row: ManagerFundHistory) -> Optional[Tuple[Optional[int], str]]:
    if row.fund_company_id:
        return (int(row.fund_company_id), row.fund_company_name or '')
    if row.fund_company_name:
        return (None, row.fund_company_name)
    return None


def _stint_key(mgr_id: int, company_id: Optional[int], company_name: str, start: Optional[date]) -> str:
    anchor = str(company_id) if company_id else company_name
    day = start.isoformat() if start else 'unknown'
    return f'mgr:{mgr_id}|{anchor}|{day}'


def _upsert_stint(db: Session, values: Dict[str, Any], stats: Dict[str, int]) -> None:
    row = db.query(ManagerStint).filter(ManagerStint.stint_key == values['stint_key']).first()
    if row is None:
        db.add(ManagerStint(**values))
        stats['inserted'] += 1
        return
    dirty = False
    for field in (
        'person_id',
        'mgr_id',
        'company_id',
        'company_name',
        'org_type',
        'start_date',
        'end_date',
        'is_current',
    ):
        if getattr(row, field) != values.get(field):
            setattr(row, field, values.get(field))
            dirty = True
    if dirty:
        stats['updated'] += 1
    else:
        stats['unchanged'] += 1


def _collect_groups(
    history_rows: List[ManagerFundHistory],
    company_names: Dict[int, str],
    stats: Dict[str, int],
) -> Dict[Tuple[Optional[int], str], List[ManagerFundHistory]]:
    groups: Dict[Tuple[Optional[int], str], List[ManagerFundHistory]] = {}
    for row in history_rows:
        key = _group_key(row)
        if key is None:
            stats['unresolved_company'] += 1
            continue
        if key[0] and not key[1]:
            key = (key[0], company_names.get(key[0], ''))
        groups.setdefault(key, []).append(row)
    return groups


def _stint_window(rows: List[ManagerFundHistory], is_current: bool) -> Tuple[Optional[date], Optional[date]]:
    starts = [r.start_date for r in rows if r.start_date is not None]
    start = min(starts) if starts else None
    end = None if is_current else max((r.end_date for r in rows if r.end_date is not None), default=None)
    return start, end


def derive_stints_for_manager(
    db: Session,
    mgr: Manager,
    history_rows: List[ManagerFundHistory],
    company_names: Dict[int, str],
    stats: Dict[str, int],
) -> None:
    """按该经理的历任基金明细重建派生段（保留人工段）。"""
    groups = _collect_groups(history_rows, company_names, stats)

    own_company = None
    if mgr.company_id and mgr.company_id in company_names:
        own_company = (int(mgr.company_id), company_names[mgr.company_id])
        groups.setdefault(own_company, [])

    kept_keys: List[str] = []
    for key, rows in groups.items():
        company_id, company_name = key
        is_current = bool(own_company and key == own_company) or any(r.end_date is None for r in rows)
        start, end = _stint_window(rows, is_current)
        stint_key = _stint_key(mgr.id, company_id, company_name, start)
        kept_keys.append(stint_key)
        _upsert_stint(
            db,
            {
                'stint_key': stint_key,
                'person_id': mgr.person_id,
                'mgr_id': mgr.id,
                'company_id': company_id,
                'company_name': company_name or '未知机构',
                'org_type': 'public_fund',
                'role': 'fund_manager',
                'start_date': start,
                'end_date': end,
                'is_current': is_current,
                'source': DERIVED_SOURCE,
                'confidence': 0.8 if company_id else 0.5,
            },
            stats,
        )

    # 清理已不在派生集合里的旧派生段（人工段不动）
    stale = (
        db.query(ManagerStint)
        .filter(
            ManagerStint.mgr_id == mgr.id,
            ManagerStint.source == DERIVED_SOURCE,
            ~ManagerStint.stint_key.in_(kept_keys) if kept_keys else True,
        )
        .all()
    )
    for row in stale:
        db.delete(row)
        stats['deleted'] += 1


def rebuild_stints(db: Session, mgr_ids: Iterable[int]) -> Dict[str, int]:
    """对给定 ``managers.id`` 集合重算派生任职段并返回统计。"""
    stats = {'managers': 0, 'inserted': 0, 'updated': 0, 'unchanged': 0, 'deleted': 0, 'unresolved_company': 0}
    ids = sorted({int(i) for i in mgr_ids if i is not None})
    if not ids:
        return stats
    company_names = {cid: (name or '') for cid, name in db.query(FundCompany.id, FundCompany.name).all()}
    managers = db.query(Manager).filter(Manager.id.in_(ids)).all()
    by_mgr: Dict[int, List[ManagerFundHistory]] = {m.id: [] for m in managers}
    for row in db.query(ManagerFundHistory).filter(ManagerFundHistory.mgr_id.in_(ids)).all():
        by_mgr.setdefault(row.mgr_id, []).append(row)
    for mgr in managers:
        stats['managers'] += 1
        derive_stints_for_manager(db, mgr, by_mgr.get(mgr.id, []), company_names, stats)
    db.flush()
    return stats


__all__ = ['DERIVED_SOURCE', 'derive_stints_for_manager', 'rebuild_stints']
