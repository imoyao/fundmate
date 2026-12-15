# -*- coding: utf-8 -*-
"""MCP 流水导入的期初建仓防叠加守卫（零迁移，写 transactions.extra 标记）。

期初建仓（``MODE_OPENING``）把上游当前持仓一次性写成 ``deposit``；同一账本随后
再导历史流水时，建仓日及以前的成交已经包含在持仓份额与成本里，再回放一遍会把
份额/成本叠加一倍（2026-12-15 真库账本 34 实测：30 只持仓数量翻倍、市值 69.6 万
vs 上游 34.1 万）。本模块负责留标记、识别期初建仓账本，并在预览/落库两端按
「只能导入建仓日之后的成交」拦截。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.services.importer.flow_errors import FlowPreviewError

__all__ = [
    'MODE_HISTORY',
    'MODE_OPENING',
    'filter_rows_after_opening',
    'guard_history_commit',
    'guard_history_preview',
    'ledger_opening_date',
    'mark_opening_rows',
]

#: 两种模式：历史流水 / 期初建仓（真源；mcp_flow 从这里导入再导出）
MODE_HISTORY = 'history'
MODE_OPENING = 'opening'


def _normalize_day(value: Optional[str], fallback: str) -> str:
    """``yyyy-MM-dd`` / ``yyyyMMdd`` → ``yyyy-MM-dd``；非法回退 fallback。"""
    if not value:
        return fallback
    text = str(value).strip()
    for fmt in ('%Y-%m-%d', '%Y%m%d'):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return fallback


def mark_opening_rows(rows: List[Dict[str, Any]], ledger_ids: set) -> None:
    """在期初建仓流水上落 ``extra.flow_mode='opening'`` 标记（零迁移）。

    仅靠「账本是否为空」拦不住「期初建仓之后又导历史流水」：建仓后账本非空，
    策略只会给历史流水，必须能认出这是期初建仓账本。
    """
    opening_hashes = {
        str(row['import_hash'])
        for row in rows
        if row.get('flow_mode') == MODE_OPENING and row.get('import_hash') and not row.get('error')
    }
    if not opening_hashes:
        return
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415
    from app.services.importer.orchestrator_commit import KEEP_HASH_SUFFIX  # noqa: PLC0415

    targets = list(opening_hashes) + [h + KEEP_HASH_SUFFIX for h in opening_hashes]
    with user_session() as db:
        txns = (
            db.query(Transaction)
            .filter(Transaction.ledger_id.in_(ledger_ids), Transaction.import_hash.in_(targets))
            .all()
        )
        for txn in txns:
            payload: Dict[str, Any] = {}
            if txn.extra:
                try:
                    parsed = json.loads(txn.extra)
                    if isinstance(parsed, dict):
                        payload = parsed
                except (TypeError, ValueError):
                    payload = {}
            payload['flow_mode'] = MODE_OPENING
            txn.extra = json.dumps(payload, ensure_ascii=False)
        db.commit()


def ledger_opening_date(ledger_id: int) -> Optional[str]:
    """账本若由期初建仓写入，返回建仓日（``YYYY-MM-DD``）；否则 None。"""
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415

    with user_session() as db:
        rows = (
            db.query(Transaction.trade_date, Transaction.confirm_date, Transaction.extra)
            .filter(Transaction.ledger_id == ledger_id, Transaction.extra.isnot(None))
            .all()
        )
    days: List[str] = []
    for trade_date, confirm_date, extra in rows:
        try:
            payload = json.loads(extra or '')
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict) or payload.get('flow_mode') != MODE_OPENING:
            continue
        day = trade_date or confirm_date
        if day is not None:
            days.append(day.strftime('%Y-%m-%d') if hasattr(day, 'strftime') else str(day)[:10])
    return max(days) if days else None


def _row_effective_day(row: Dict[str, Any]) -> str:
    """预览行的归属日（历史流水：股票在 trade_date、基金在 confirm_date）。"""
    raw = str(row.get('confirm_date') or row.get('trade_date') or '').strip()
    return raw[:10]


def guard_history_preview(
    ledger_id: int, *, mode: str, start: Optional[str], end: Optional[str], as_of: str
) -> Optional[str]:
    """期初建仓账本的历史流水只能取建仓日之后的成交；返回建仓日供行级过滤。"""
    if mode != MODE_HISTORY:
        return None
    opening_date = ledger_opening_date(ledger_id)
    if not opening_date:
        return None
    end_day = _normalize_day(end, as_of)
    start_day = _normalize_day(start, f'{int(end_day[:4]) - 1}{end_day[4:]}')
    if start_day <= opening_date:
        raise FlowPreviewError(
            f'该账本已于 {opening_date} 按期初建仓导入；再导建仓日及以前的历史流水会把持仓与成本叠加一倍，'
            f'请把开始日期改到 {opening_date} 之后，或换一个空账本按历史流水导入'
        )
    return opening_date


def filter_rows_after_opening(rows: List[Dict[str, Any]], opening_date: Optional[str]) -> List[Dict[str, Any]]:
    """基金按月拉取会带出建仓日及以前的行：按归属日过滤，只留之后的成交。"""
    if not opening_date:
        return rows
    return [row for row in rows if not _row_effective_day(row) or _row_effective_day(row) > opening_date]


def guard_history_commit(rows: List[Dict[str, Any]], ledger_ids: set) -> None:
    """落库侧硬闸：客户端可绕过预览回传旧行，建仓日及以前的历史流水一律拒绝。"""
    opening_by_ledger = {
        ledger_id: opening_date for ledger_id in ledger_ids if (opening_date := ledger_opening_date(ledger_id))
    }
    if not opening_by_ledger:
        return
    for row in rows:
        ledger_id = int(row.get('ledger_id') or 0)
        opening_date = opening_by_ledger.get(ledger_id)
        if not opening_date or row.get('flow_mode') == MODE_OPENING:
            continue
        day = _row_effective_day(row)
        if not day or day <= opening_date:
            raise FlowPreviewError(
                f'该账本已于 {opening_date} 按期初建仓导入，不能再导入建仓日及以前的成交（会把持仓与成本叠加一倍）'
            )
