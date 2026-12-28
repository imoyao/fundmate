# -*- coding: utf-8 -*-
"""经理深度分析事实缓存的**旧行刷新**（P5-1 #4180）。

## 为什么需要单独入口

`build_manager_deep_analysis(refresh=True)` 只更新「当前指纹」那一行：算法版本从 v3 升到
v4 后，旧指纹永远不会再命中，却一直留在 `manager_analysis_cache` 里。真库 2026-12-28
实测 70 行中 49 行为 v1/v2/v3 旧行，P0 #4165 的六维度全缺失；P4 #4177 打开这些经理
报告时证据页全部显示「无数据」，不是数据不存在，而是缓存没按新指纹重算。

本模块做两件事，且**只认重算结果、不伪造 payload**：
1. 对目标经理调用 `build_manager_deep_analysis(db, mgr_code, refresh=True)` 生成当前版本行；
2. 仅在该经理确实产出当前版本行后，删除其名下其余旧行（按 id 分批，避免 SQL 变量上限）。

热集不可用绝不误删：删除范围严格限定在「本次重算成功的经理」内，逐个经理提交，
某位经理失败只记录原因并继续，不中断整批，也不动其他经理的旧行。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from sqlalchemy.orm import Session

from app.domains.funds.models import ManagerAnalysisCache
from app.services.manager.manager_deep_analysis import ALGO_VERSION, build_manager_deep_analysis

#: P0 #4165 的六个事实维度：必须全部带 coverage 才算当前版本行
FACT_DIMENSIONS = (
    'holdings_detail',
    'scale_capacity',
    'holder_structure',
    'profit_fees',
    'peer_quantiles',
    'evidence_anchors',
)
#: 单次删除的分批大小（与 manager_cache_prune 同口径）
DELETE_CHUNK = 200
RebuildFn = Callable[..., Optional[Dict[str, Any]]]


def is_current_payload(payload: Any, algo_version: Optional[str] = None) -> bool:
    """当前版本 payload：算法版本一致且六维度都显式给出 `coverage`。"""
    if not isinstance(payload, dict):
        return False
    if algo_version is not None and algo_version != ALGO_VERSION:
        return False
    return all(isinstance(payload.get(dim), dict) and 'coverage' in payload[dim] for dim in FACT_DIMENSIONS)


def is_current_row(row: ManagerAnalysisCache) -> bool:
    """当前版本缓存行判据。"""
    return row.algo_version == ALGO_VERSION and is_current_payload(row.payload_json)


def collect_stale_rows(db: Session) -> List[ManagerAnalysisCache]:
    """列出所有旧版本行（`algo_version` 落后或六维度缺 coverage）。"""
    return [row for row in db.query(ManagerAnalysisCache).all() if not is_current_row(row)]


def stale_summary(db: Session) -> Dict[str, Any]:
    """只读体检：旧行总数、涉及经理与各算法版本分布。"""
    rows = collect_stale_rows(db)
    by_algo: Dict[str, int] = {}
    for row in rows:
        by_algo[row.algo_version or 'unknown'] = by_algo.get(row.algo_version or 'unknown', 0) + 1
    return {
        'algo_version': ALGO_VERSION,
        'total_rows': db.query(ManagerAnalysisCache).count(),
        'stale_rows': len(rows),
        'stale_managers': sorted({row.mgr_code for row in rows}),
        'stale_by_algo': by_algo,
    }


def _delete_rows(db: Session, rows: Sequence[ManagerAnalysisCache]) -> int:
    """按 id 分批删除旧行。"""
    ids = [row.id for row in rows]
    for start in range(0, len(ids), DELETE_CHUNK):
        chunk = ids[start : start + DELETE_CHUNK]
        db.query(ManagerAnalysisCache).filter(ManagerAnalysisCache.id.in_(chunk)).delete(synchronize_session=False)
    return len(ids)


def refresh_manager(
    db: Session,
    mgr_code: str,
    *,
    rebuild: Optional[RebuildFn] = None,
) -> Dict[str, Any]:
    """重算单经理并清理其旧行；失败只返回原因，不抛出、不删旧行。"""
    fn = rebuild or build_manager_deep_analysis
    result: Dict[str, Any] = {'mgr_code': mgr_code, 'ok': False, 'deleted': 0, 'error': None}
    try:
        payload = fn(db, mgr_code, refresh=True)
    except Exception as exc:  # noqa: BLE001 - 单经理失败不能中断整批，也不能误删其旧行
        result['error'] = f'{type(exc).__name__}: {exc}'
        return result
    if not isinstance(payload, dict) or not is_current_payload(payload):
        result['error'] = '重算未产出当前版本六维度事实包，保留旧行'
        return result

    rows = db.query(ManagerAnalysisCache).filter(ManagerAnalysisCache.mgr_code == mgr_code).all()
    current = [row for row in rows if is_current_row(row)]
    if not current:
        result['error'] = '未找到当前版本缓存行，保留旧行'
        return result
    stale = [row for row in rows if not is_current_row(row)]
    deleted = _delete_rows(db, stale)
    if deleted:
        db.commit()
    result['ok'] = True
    result['deleted'] = deleted
    return result


def refresh_all(
    db: Session,
    mgr_codes: Optional[Iterable[str]] = None,
    *,
    rebuild: Optional[RebuildFn] = None,
) -> Dict[str, Any]:
    """按经理批量刷新旧行；`mgr_codes` 缺省取全部旧行涉及的经理。"""
    before = stale_summary(db)
    codes = sorted(set(mgr_codes)) if mgr_codes is not None else before['stale_managers']
    results = [refresh_manager(db, code, rebuild=rebuild) for code in codes]
    after = stale_summary(db)
    return {
        'algo_version': ALGO_VERSION,
        'before': before,
        'after': after,
        'attempted': len(results),
        'refreshed': sum(1 for item in results if item['ok']),
        'failed': [item for item in results if not item['ok']],
        'deleted': sum(item['deleted'] for item in results),
        'results': results,
    }


__all__ = [
    'ALGO_VERSION',
    'FACT_DIMENSIONS',
    'collect_stale_rows',
    'is_current_payload',
    'is_current_row',
    'refresh_all',
    'refresh_manager',
    'stale_summary',
]
