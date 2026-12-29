# -*- coding: utf-8 -*-
"""天天基金经理 ID 回填（``managers.em_manager_id``，#4197 方案 A）。

## 职责边界

- 只做**外部 ID 对齐**：把天天基金公开名录 ``(姓名, 公司简称, em_manager_id)`` 与本地
  ``managers`` 的 ``(姓名, fund_companies.name)`` 做**精确键匹配**，写 ``em_manager_id``；
- **不做身份合并**：``managers.person_id`` 仍由 ``manager_identity.bootstrap/confirm`` 决定；
- **宁缺勿错**：同键多 ID（接口自身重复，实测「陈涵 / 工银瑞信基金」2 个 ID）、本地同键多行、
  已有不同 ID（不覆盖）、ID 被别的本地行占用 —— 一律跳过并写入报告，**不模糊匹配**。

## 实测覆盖率（2026-12-29，本地 invest.db 只读对照）

名录 4431 条、本地 4452 行：精确键匹配 4314；接口重复键 1；本地有而名录无 138 行
（离职/换公司等存量），名录有而本地无 116 行 —— 差集都会在输出里显式报告。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from app.domains.funds.models import FundCompany, Manager
from app.services.adapters.manager_directory import fetch_manager_directory

SAMPLE_LIMIT = 50


def _norm_text(value: Any) -> str:
    """归一匹配键：去首尾空白并把连续空白折成单空格；None → ''。"""
    return ' '.join(str(value or '').split())


def _key(name: Any, company: Any) -> tuple:
    return (_norm_text(name), _norm_text(company))


def _record_brief(rec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'em_manager_id': rec.get('em_manager_id'),
        'name': rec.get('name'),
        'company_name': rec.get('company_name'),
    }


def _group_local(managers: List[Manager], company_names: Dict[int, str]) -> Dict[tuple, List[Manager]]:
    local_by_key: Dict[tuple, List[Manager]] = defaultdict(list)
    for mgr in managers:
        local_by_key[_key(mgr.name, company_names.get(mgr.company_id, ''))].append(mgr)
    return local_by_key


def _group_api(records: List[Dict[str, Any]]) -> Dict[tuple, List[Dict[str, Any]]]:
    api_by_key: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
    for rec in records:
        api_by_key[_key(rec.get('name'), rec.get('company_name'))].append(rec)
    return api_by_key


def _em_id_owners(managers: List[Manager]) -> Dict[str, List[str]]:
    owners: Dict[str, List[str]] = defaultdict(list)
    for mgr in managers:
        eid = _norm_text(mgr.em_manager_id)
        if eid:
            owners[eid].append(mgr.mgr_code or '')
    return owners


def _classify_single(key: tuple, rec: Dict[str, Any], mgr: Manager, em_id_owners: Dict[str, List[str]], plan):
    """已确认「名录单条 × 本地单行」后分流：已是同 ID / 已有别的 ID / ID 被占 / 可写。"""
    eid = _norm_text(rec['em_manager_id'])
    current = _norm_text(mgr.em_manager_id)
    if current == eid:
        plan['already_set'] += 1
        return
    if current:
        plan['conflict_existing'].append(
            {
                'mgr_code': mgr.mgr_code,
                'name': mgr.name,
                'company_name': key[1],
                'existing': current,
                'incoming': eid,
            }
        )
        return
    owners = [c for c in em_id_owners.get(eid, []) if c != (mgr.mgr_code or '')]
    if owners:
        plan['id_reuse_conflict'].append(
            {
                'mgr_code': mgr.mgr_code,
                'name': mgr.name,
                'company_name': key[1],
                'em_manager_id': eid,
                'owned_by': owners,
            }
        )
        return
    plan['assign'].append(
        {
            'mgr_id': int(mgr.id),
            'mgr_code': mgr.mgr_code,
            'name': mgr.name,
            'company_name': key[1],
            'em_manager_id': eid,
        }
    )
    em_id_owners[eid].append(mgr.mgr_code or '')


def build_match_plan(db: Session, records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """比对名录与本地 ``managers``，返回可写清单与所有冲突/未匹配项（纯计算，不写库）。"""
    company_names = {cid: name for cid, name in db.query(FundCompany.id, FundCompany.name).all()}
    managers = db.query(Manager).order_by(Manager.id.asc()).all()
    local_by_key = _group_local(managers, company_names)
    api_by_key = _group_api(records)
    em_id_owners = _em_id_owners(managers)

    plan: Dict[str, Any] = {
        'assign': [],
        'already_set': 0,
        'ambiguous_api': [],
        'ambiguous_local': [],
        'unmatched_api': [],
        'conflict_existing': [],
        'id_reuse_conflict': [],
        'record_total': len(records),
        'local_total': len(managers),
    }
    for key, recs in api_by_key.items():
        local_rows = local_by_key.get(key) or []
        if len(recs) > 1:
            plan['ambiguous_api'].append(
                {'name': key[0], 'company_name': key[1], 'em_manager_ids': [r['em_manager_id'] for r in recs]}
            )
        elif not local_rows:
            plan['unmatched_api'].append(_record_brief(recs[0]))
        elif len(local_rows) > 1:
            plan['ambiguous_local'].append(
                {
                    'name': key[0],
                    'company_name': key[1],
                    'mgr_codes': [m.mgr_code for m in local_rows],
                    'em_manager_id': recs[0]['em_manager_id'],
                }
            )
        else:
            _classify_single(key, recs[0], local_rows[0], em_id_owners, plan)
    plan['unmatched_local_count'] = sum(1 for k in local_by_key if k not in api_by_key)
    return plan


def _apply_assignments(db: Session, assignments: List[Dict[str, Any]]) -> int:
    ids = [a['mgr_id'] for a in assignments]
    if not ids:
        return 0
    by_id = {int(m.id): m for m in db.query(Manager).filter(Manager.id.in_(ids)).all()}
    updated = 0
    for item in assignments:
        mgr = by_id.get(item['mgr_id'])
        if mgr is not None and not _norm_text(mgr.em_manager_id):
            mgr.em_manager_id = item['em_manager_id']
            updated += 1
    return updated


def _cap(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return items[:SAMPLE_LIMIT]


def backfill_em_manager_ids(
    db: Session,
    *,
    records: Optional[List[Dict[str, Any]]] = None,
    fetch: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """抓名录（默认）→ 生成匹配计划 → 非 dry-run 时写 ``managers.em_manager_id``。

    Returns:
        stats（计数 + 各类冲突/未匹配样例，最多 ``SAMPLE_LIMIT`` 条/类）。
    """
    fetched = records
    if fetched is None:
        fetched = (fetch or fetch_manager_directory)()
    plan = build_match_plan(db, fetched)
    updated = 0 if dry_run else _apply_assignments(db, plan['assign'])
    return {
        'dry_run': bool(dry_run),
        'record_total': plan['record_total'],
        'local_total': plan['local_total'],
        'assignable': len(plan['assign']),
        'updated': updated,
        'already_set': plan['already_set'],
        'unmatched_api_count': len(plan['unmatched_api']),
        'unmatched_local_count': plan['unmatched_local_count'],
        'ambiguous_api_count': len(plan['ambiguous_api']),
        'ambiguous_local_count': len(plan['ambiguous_local']),
        'conflict_existing_count': len(plan['conflict_existing']),
        'id_reuse_conflict_count': len(plan['id_reuse_conflict']),
        'unmatched_api_samples': _cap(plan['unmatched_api']),
        'ambiguous_api_samples': _cap(plan['ambiguous_api']),
        'ambiguous_local_samples': _cap(plan['ambiguous_local']),
        'conflict_existing_samples': _cap(plan['conflict_existing']),
        'id_reuse_conflict_samples': _cap(plan['id_reuse_conflict']),
    }


__all__ = [
    'backfill_em_manager_ids',
    'build_match_plan',
]
