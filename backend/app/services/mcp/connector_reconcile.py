# -*- coding: utf-8 -*-
"""连接器对账编排（``run_reconcile`` 的连接器分支）。

对账引擎（逐条比对 / 置信度 / 审计）与 MCP 共用 ``sync_flow`` 的同一套；
这里只负责把连接器能力快照喂进同一个 ``reconcile_rows``：

- 连接器上游只有市值/收益（无份额/成本）⇒ ``mode='market_value'`` 按市值比对；
- 与 MCP 一样只读：``wrote=False``，不写账本；审计行照写原始快照 + 声明摘要。
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.core.coerce import to_float_or_none as _to_float
from app.core.time_utils import now_shanghai
from app.services.connectors.accounts import CONNECTOR_ACCOUNT_GROUP
from app.services.connectors.actions import HOLDING_CAPABILITY, HoldingSnapshot, capability_available, run_action
from app.services.connectors.errors import ConnectorError
from app.services.mcp.account_link import BindError, bind, ensure_bindable
from app.services.mcp.sync_flow import (
    LEDGER_EMPTY,
    LEDGER_OK,
    QUANTITY_TOLERANCE,
    ROW_ONLY_LOCAL,
    ROW_ONLY_UPSTREAM,
    SyncSelectionError,
    _ledger_name,
    _local_positions,
    _write_audit,
    _write_reconcile_audit,
    assess_reconcile,
    ledger_is_empty,
    reconcile_rows,
)

CONNECTOR_RECONCILE_TOOL = HOLDING_CAPABILITY


def validate_connector_sync(
    provider: str,
    user_id: int,
    accounts: List[Dict[str, Any]],
    ledger_id: int,
) -> str:
    """连接器对账前置校验（不触上游、不写库），返回能力 key 作为 tool。"""
    if not accounts:
        raise SyncSelectionError('请先选择要同步的账户')
    if len(accounts) != 1:
        raise SyncSelectionError('一次只能同步一个账户，请分开同步')
    group = str(accounts[0].get('group') or '')
    if group != CONNECTOR_ACCOUNT_GROUP:
        raise SyncSelectionError(f'未知的账户类型（{group}），请重新拉取账户清单')
    if not capability_available(provider, HOLDING_CAPABILITY):
        raise SyncSelectionError('该服务暂不支持持仓对账')
    try:
        ensure_bindable(user_id, group, ledger_id)
    except BindError as exc:
        raise SyncSelectionError(str(exc)) from None
    return CONNECTOR_RECONCILE_TOOL


def _append_low_reasons(
    reasons: List[str],
    counts: Dict[str, int],
    ledger_state: str,
    confidence: str,
) -> None:
    """低置信时的补充提示（与 MCP 分支同口径）。"""
    if confidence != 'low':
        return
    if ledger_state == LEDGER_EMPTY:
        reasons.append('本地账本还没有持仓：本次结果可作为期初建仓的参照（不会自动写入）')
    elif counts[ROW_ONLY_UPSTREAM] + counts[ROW_ONLY_LOCAL]:
        reasons.append(
            f'上游与本地账本差异较大（{counts[ROW_ONLY_UPSTREAM]} 笔仅上游有、'
            f'{counts[ROW_ONLY_LOCAL]} 笔仅本地有），可能绑错了账本'
        )


def run_connector_reconcile(
    provider: str,
    user_id: int,
    accounts: List[Dict[str, Any]],
    ledger_id: int,
) -> Dict[str, Any]:
    """执行一次连接器对账：绑定落点 → 取持仓快照 → 与账本逐条比对 → 审计。"""
    if not accounts:
        raise SyncSelectionError('请先选择要同步的账户')
    tool = validate_connector_sync(provider, user_id, accounts, ledger_id)
    acc = accounts[0]
    try:
        bind(user_id, provider, str(acc.get('group') or ''), str(acc.get('id') or ''), ledger_id)
    except BindError as exc:
        raise SyncSelectionError(str(exc)) from None

    try:
        snapshot = run_action(provider, tool, user_id)
    except ConnectorError as exc:
        _write_audit(user_id, provider, tool, accounts, 'error', [exc.user_message], False, None, ledger_id)
        raise
    if not isinstance(snapshot, HoldingSnapshot):
        raise ConnectorError('持仓快照返回格式异常', provider=provider)

    local_positions = _local_positions(user_id, ledger_id)
    ledger_state = LEDGER_EMPTY if ledger_is_empty(ledger_id) else LEDGER_OK
    held_local = {code: p for code, p in local_positions.items() if p['quantity'] > QUANTITY_TOLERANCE}
    reasons = list(snapshot.reasons)
    rows, counts = reconcile_rows(snapshot.items, local_positions, mode='market_value')
    confidence = assess_reconcile(reasons=reasons, counts=counts, ledger_state=ledger_state)
    _append_low_reasons(reasons, counts, ledger_state, confidence)

    local_market_value = round(sum(position['marketValue'] for position in held_local.values()), 2)
    upstream = snapshot.summary
    upstream_market_value = _to_float(upstream.get('totalMarketValue'))
    result = {
        'mode': 'reconcile',
        'wrote': False,
        'tool': tool,
        'provider': provider,
        'compare_dimension': snapshot.compare_dimension,
        'account': {'group': str(acc.get('group') or ''), 'id': str(acc.get('id') or '')},
        'ledger': {'id': ledger_id, 'name': _ledger_name(ledger_id)},
        'as_of': now_shanghai().isoformat(),
        'confidence': confidence,
        'ledger_state': ledger_state,
        'reasons': reasons,
        'account_summary': {
            'upstream': {
                'availableFunds': _to_float(upstream.get('availableFunds')),
                'totalMarketValue': upstream_market_value,
                'totalAsset': _to_float(upstream.get('totalAsset')),
                'totalLiability': _to_float(upstream.get('totalLiability')),
            },
            'local': {
                'positionCount': len(held_local),
                'marketValue': local_market_value,
                'dormantCount': counts['dormant_local'],
            },
            'diff': {
                'marketValue': None
                if upstream_market_value is None
                else round(upstream_market_value - local_market_value, 2),
            },
        },
        'counts': counts,
        'rows': rows,
    }
    _write_reconcile_audit(
        user_id,
        provider,
        tool,
        accounts,
        confidence,
        reasons,
        snapshot.payload,
        ledger_id,
        result,
        snapshot.family,
    )
    return result
