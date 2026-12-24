# -*- coding: utf-8 -*-
"""天天基金持仓快照归一化（``ACCOUNT_HOLDING`` → 对账引擎输入）。

真机口径（2026-12-15 抽样）：
- ``holding_total``：``total/fund/tg/hqb/gdlc/pension/gold``（字符串金额，元），
  ``total`` 是总资产（不含积存金）；无可用资金/总负债字段 ⇒ 保持 None，不补 0；
- ``holding_list``：``fundName/fundCode/assetValue/holdProfit/holdProfitRate/
  constantProfit/constantProfitRate/dailyProfit/ptype``，**没有份额/成本/净值**
  ⇒ 对账只能按市值比对（``compare_dimension='market_value'``），空/不可解析项带原因，
  不静默丢弃。
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.core.coerce import to_float_or_none

_TOTAL_FIELDS = ('fund', 'hqb', 'tg', 'gdlc', 'pension', 'gold')


def _text(value: Any) -> str:
    return str(value or '').strip()


def _holding_item(entry: Dict[str, Any]) -> Dict[str, Any] | None:
    code = _text(entry.get('fundCode'))
    if not code:
        return None
    return {
        'code': code,
        'name': _text(entry.get('fundName')),
        'quantity': None,
        'costPrice': None,
        'currentPrice': None,
        'marketValue': to_float_or_none(entry.get('assetValue')),
        'profit': to_float_or_none(entry.get('holdProfit')),
        'holdDays': None,
        'assetType': _text(entry.get('ptype')).lower(),
    }


def build_holding_snapshot(total_block: Dict[str, Any], list_block: List[Any]) -> Dict[str, Any]:
    """原始两段响应 → 规范化 summary/items/payload/reasons（纯函数，便于单测）。"""
    reasons: List[str] = []
    total_value = to_float_or_none(total_block.get('total'))
    if total_value is None:
        reasons.append('上游持仓总览缺少总资产（total）')

    items: List[Dict[str, Any]] = []
    bad = 0
    for entry in list_block if isinstance(list_block, list) else []:
        if not isinstance(entry, dict):
            bad += 1
            continue
        item = _holding_item(entry)
        if item is None:
            bad += 1
            continue
        items.append(item)
    if bad:
        reasons.append(f'持仓明细里有 {bad} 条无法解析的条目')
    if not items:
        reasons.append('上游持仓明细为空（该账户可能没有持仓）')

    summary = {
        'availableFunds': None,
        'totalMarketValue': total_value,
        'totalAsset': total_value,
        'totalLiability': None,
        'count': len(items),
        'breakdown': {key: to_float_or_none(total_block.get(key)) for key in _TOTAL_FIELDS},
    }
    return {
        'summary': summary,
        'items': items,
        'reasons': reasons,
        'payload': {'holding_total_result': total_block, 'holding_list_result': list_block},
    }
