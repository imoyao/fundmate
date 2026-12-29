# -*- coding: utf-8 -*-
"""``manager_fund_history`` 写入器（#4197）：把 F10 表 B 幂等落库并派生公司段。

## 口径

- **幂等键 = (manager_name, source_company_name, fund_code, start_date)**：同一行
  反复抓取只落一条，``end_date`` / 排名等文本允许被新值覆盖（在任段下次可能带卸任日）；
- **经理归属不猜**：先按「页面管理人 → ``fund_companies.id``」找
  ``managers(name, company_id)``；页面公司名没解析出来时，仅当同名经理**全库唯一**
  才认它，否则跳过该段（同名歧义见 ``manager_identity``，这里绝不擅自合并）；
- **基金公司归属走** :mod:`manager_company_resolver`（``funds.company_id`` →
  名称前缀 → ``unknown`` 留 NULL）；
- 写完后对涉及的 ``managers.id`` 调 :func:`rebuild_stints` 重建公司级任职段；
- 单轮多页里同一经理的行可能重复出现（他管多只基金时每页都有表 B）→ 页内先按幂等键
  去重，只写一次，避免 ``updated`` 计数虚高。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import Manager, ManagerFundHistory
from app.services.manager.manager_company_resolver import CompanyResolver
from app.services.manager.manager_stint_builder import rebuild_stints

HistoryKey = Tuple[str, str, str, date]


def _resolve_manager(
    db: Session,
    manager_name: str,
    source_company_id: Optional[int],
    name_index: Dict[str, List[Manager]],
) -> Optional[Manager]:
    if source_company_id is not None:
        for mgr in name_index.get(manager_name, []):
            if mgr.company_id == source_company_id:
                return mgr
        return None
    candidates = name_index.get(manager_name, [])
    # 同名全库唯一才认；多个同名公司都现有此人 ⇒ 歧义，跳过不猜
    return candidates[0] if len(candidates) == 1 else None


def _name_index(db: Session) -> Dict[str, List[Manager]]:
    index: Dict[str, List[Manager]] = {}
    for mgr in db.query(Manager).all():
        index.setdefault(mgr.name or '', []).append(mgr)
    return index


def _upsert_history(
    db: Session,
    key: HistoryKey,
    values: Dict[str, Any],
    stats: Dict[str, int],
) -> None:
    manager_name, source_company_name, fund_code, start_date = key
    row = (
        db.query(ManagerFundHistory)
        .filter(
            ManagerFundHistory.manager_name == manager_name,
            ManagerFundHistory.source_company_name == source_company_name,
            ManagerFundHistory.fund_code == fund_code,
            ManagerFundHistory.start_date == start_date,
        )
        .first()
    )
    if row is None:
        db.add(ManagerFundHistory(**values))
        stats['inserted'] += 1
        return
    dirty = False
    for field in (
        'mgr_id',
        'source_company_id',
        'fund_name',
        'fund_type',
        'end_date',
        'days_text',
        'return_text',
        'peer_avg_text',
        'peer_rank_text',
        'fund_company_id',
        'fund_company_name',
        'company_source',
    ):
        if field in values and getattr(row, field) != values[field]:
            setattr(row, field, values[field])
            dirty = True
    if dirty:
        # 仅内容真变时才刷新 fetched_at：否则「同值复抓」会被记成 updated，幂等统计失真
        if 'fetched_at' in values:
            row.fetched_at = values['fetched_at']
        stats['updated'] += 1
    else:
        stats['unchanged'] += 1


def save_manager_history(db: Session, pages: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """把一次抓取的「表 B 页面」写入 ``manager_fund_history`` 并重建公司段。

    ``pages`` 形如 ``[{'fund_code': '005827', 'company_name': '易方达基金',
    'table_b': [{...}]}]``（``fetch_manager_history_page`` 的返回值）。
    """
    stats = {
        'pages': 0,
        'rows': 0,
        'inserted': 0,
        'updated': 0,
        'unchanged': 0,
        'duplicate_rows': 0,
        'skipped_unresolved_manager': 0,
    }
    resolver = CompanyResolver(db)
    name_index = _name_index(db)

    seen: Set[HistoryKey] = set()
    touched_mgr_ids: Set[int] = set()
    fetched_at = _now()

    for page in pages:
        stats['pages'] += 1
        company_name = (page.get('company_name') or '').strip()
        source_company_id: Optional[int] = resolver.by_name(company_name) if company_name else None
        for seg in page.get('table_b') or []:
            manager_name = (seg.get('manager_name') or '').strip()
            fund_code = (seg.get('fund_code') or '').strip()
            start_date = seg.get('start_date')
            if not manager_name or not fund_code or not isinstance(start_date, date):
                continue
            stats['rows'] += 1
            key: HistoryKey = (manager_name, company_name, fund_code, start_date)
            if key in seen:
                stats['duplicate_rows'] += 1
                continue
            seen.add(key)

            mgr = _resolve_manager(db, manager_name, source_company_id, name_index)
            if mgr is None:
                stats['skipped_unresolved_manager'] += 1
                continue
            fund_company = resolver.resolve(fund_code, seg.get('fund_name'))
            values: Dict[str, Any] = {
                'manager_name': manager_name,
                'mgr_id': mgr.id,
                'source_company_id': source_company_id,
                'source_company_name': company_name,
                'fund_code': fund_code,
                'fund_name': seg.get('fund_name') or None,
                'fund_type': seg.get('fund_type') or None,
                'start_date': start_date,
                'end_date': seg.get('end_date'),
                'days_text': seg.get('days_text') or None,
                'return_text': seg.get('return_text') or None,
                'peer_avg_text': seg.get('peer_avg_text') or None,
                'peer_rank_text': seg.get('peer_rank_text') or None,
                'fund_company_id': fund_company.company_id,
                'fund_company_name': fund_company.company_name,
                'company_source': fund_company.source,
                'source': 'jjjl_f10_table_b',
                'fetched_at': fetched_at,
            }
            _upsert_history(db, key, values, stats)
            touched_mgr_ids.add(mgr.id)

    db.flush()
    if touched_mgr_ids:
        stats_stint = rebuild_stints(db, touched_mgr_ids)
        stats['stints_inserted'] = stats_stint['inserted']
        stats['stints_updated'] = stats_stint['updated']
        stats['stints_deleted'] = stats_stint['deleted']
    return stats


def _now():
    from app.core.time_utils import now_shanghai  # noqa: PLC0415

    return now_shanghai()


__all__ = ['save_manager_history']
