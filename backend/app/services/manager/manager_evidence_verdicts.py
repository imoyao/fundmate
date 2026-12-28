# -*- coding: utf-8 -*-
"""P6-2 言行一致性判定表（#4195）：逐条季报原文锚点 → 四档可回溯判定。

## 判据（确定性规则，不经模型）

| 判定 | 触发条件 | 含义 |
|---|---|---|
| `已验证` | 引句可定位 + 上游标签「一致」+ 对应行业有披露占净值比 | 说法与当期仓位数值对得上 |
| `部分成立` | 引句可定位 + 上游标签「有温差」 | 说法在原文可查，但与仓位变动存在温差 |
| `报告有数字正文未解释` | 引句可定位 + 引句含数字 + 无可核对仓位数值 | 原文有数字，本地事实无法解释 |
| `未验证` | 引句未定位 / 上游标签「信息不足」/ 其余 | 不臆造结论 |

上游标签来自 `manager_say_do_cache.nodes[].label`（`一致` / `有温差` / `信息不足`），
本模块仅做等价映射与可回溯证据拼装，**不引入 LLM**，同一份快照两次输出完全一致。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

VERDICT_VERIFIED = '已验证'
VERDICT_PARTIAL = '部分成立'
VERDICT_UNEXPLAINED = '报告有数字正文未解释'
VERDICT_UNVERIFIED = '未验证'

_DIGIT_RE = re.compile(r'\d')

_BASIS = (
    '逐条映射季报原文对账快照（manager_say_do_cache）的上游标签与行业仓位数值，'
    '四档枚举为确定性规则，不经模型；引句、行业占比与动作标签随行下发供回溯。'
)


def _verdict(node: Dict[str, Any], anchor: Dict[str, Any]) -> tuple[str, str]:
    quote = anchor.get('quote') or ''
    matched = anchor.get('quote_matched')
    label = node.get('label') or anchor.get('label')
    industries = node.get('industries') or []
    has_ratio = any(isinstance(i, dict) and i.get('ratio_in_nv') is not None for i in industries)
    if not matched:
        return VERDICT_UNVERIFIED, '引句未能在季报原文中定位，不给判定'
    if label == '信息不足':
        return VERDICT_UNVERIFIED, '上游对账快照标注信息不足'
    if label == '有温差':
        return VERDICT_PARTIAL, '原文可定位，但上游标注「有温差」：说法与仓位变动存在温差'
    if label == '一致' and has_ratio:
        return VERDICT_VERIFIED, '原文可定位，上游标注「一致」且对应行业有披露占净值比'
    if _DIGIT_RE.search(quote):
        return VERDICT_UNEXPLAINED, '引句含数字，但本地无可核对的对应行业仓位数值'
    return VERDICT_UNVERIFIED, '缺少上游一致性标签或可核对数值'


def _row(node: Dict[str, Any], anchor: Dict[str, Any]) -> Dict[str, Any]:
    verdict, reason = _verdict(node, anchor)
    return {
        'verdict': verdict,
        'reason': reason,
        'industry': anchor.get('industry'),
        'node_type': anchor.get('node_type'),
        'quote': anchor.get('quote'),
        'quote_matched': anchor.get('quote_matched'),
        'quote_offset': anchor.get('quote_offset'),
        'statement': node.get('statement') or anchor.get('statement'),
        'action_tag': node.get('action_tag') or anchor.get('action_tag'),
        'upstream_label': node.get('label') or anchor.get('label'),
        'industries': [
            {
                'name': i.get('name'),
                'ratio_in_nv': i.get('ratio_in_nv'),
                'change_label': i.get('change_label'),
                'ratio_change': i.get('ratio_change'),
            }
            for i in (node.get('industries') or [])
            if isinstance(i, dict)
        ],
    }


def build_say_do_verdicts(db: Session, mgr_code: Optional[str], anchors_block: Dict[str, Any]) -> Dict[str, Any]:
    """组装 `say_do_verdicts` 块；无快照时如实 `unavailable`。"""
    from app.domains.funds.models import ManagerSayDoCache  # noqa: PLC0415

    anchors = (anchors_block or {}).get('anchors') or []
    base: Dict[str, Any] = {
        'coverage': 'unavailable',
        'available': False,
        'basis': _BASIS,
        'rows': [],
        'reason': '该经理无季报原文对账快照，不臆造言行判定',
    }
    if not mgr_code or not anchors:
        return base
    row = db.query(ManagerSayDoCache).filter(ManagerSayDoCache.mgr_code == mgr_code).first()
    if row is None or not isinstance(row.payload_json, dict):
        return base
    by_quote = {
        (n.get('quote') or '').strip(): n
        for n in (row.payload_json.get('nodes') or [])
        if isinstance(n, dict) and n.get('quote')
    }
    rows = [_row(by_quote.get((a.get('quote') or '').strip(), {}), a) for a in anchors]
    if not rows:
        return base
    return {
        **base,
        'coverage': 'available',
        'available': True,
        'rows': rows,
        'reason': None,
    }


__all__ = [
    'VERDICT_PARTIAL',
    'VERDICT_UNEXPLAINED',
    'VERDICT_UNVERIFIED',
    'VERDICT_VERIFIED',
    'build_say_do_verdicts',
]
