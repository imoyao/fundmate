# -*- coding: utf-8 -*-
"""经理事实层 P0 维度⑥：季报/公告原文证据锚点（#4165）。

## 回答什么问题

LM 判断层要能引用「经理在季报原文里说了什么」，且每段引用可被 Fact Check：
报告期 + 原文摘录 + 引句定位（`quote_matched` / `quote_offset`）+ 来源标识。
此前只有「说与做一致性」页面单独消费 `manager_say_do_cache`，事实包里没有。

## 数据源与边界

- 来源：`manager_say_do_cache`（seefundgo 季报原文对账快照，按经理一条）；
- 锚点只取**有原文引句**的节点（`quote` 非空），优先 `statement_verbatim` 为真的；
  上限 `MAX_ANCHORS` 条，避免把整份快照塞进事实包；
- **公告标题 / 公告日期上游快照未提供**，如实给 `announcement_title=null` + `title_note`，
  不按「2026年三季度报告」模板臆造标题；
- 快照缺失 / 不可用 ⇒ `coverage=unavailable` + `reason`，不填空字符串冒充。

原文摘录是外部文本，随事实包下发供 LM 引用；本模块不判断内容真伪。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy.orm import Session

#: 一次最多给的原文锚点数
MAX_ANCHORS = 10

BASIS_NOTE = (
    '摘录自季报原文的可定位引句（seefundgo 示意快照，经 quote_matched/quote_offset 定位）；'
    '来源标识含报告期与报告类型，公告标题上游未提供'
)


def _unavailable(reason: str, **extra: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        'coverage': 'unavailable',
        'available': False,
        'basis_note': BASIS_NOTE,
        'source': None,
        'anchors': [],
        'reason': reason,
    }
    payload.update(extra)
    return payload


def _anchors(nodes: Sequence[Any]) -> List[Dict[str, Any]]:
    """从快照 nodes 里捞出可引用的原文锚点。"""
    out: List[Dict[str, Any]] = []
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        quote = (node.get('quote') or '').strip()
        if not quote:
            continue
        out.append(
            {
                'industry': node.get('industry'),
                'node_type': node.get('node_type'),
                'statement': node.get('statement'),
                'quote': quote,
                'quote_matched': node.get('quote_matched'),
                'quote_offset': node.get('quote_offset'),
                'quote_verbatim': node.get('statement_verbatim'),
                'action_tag': node.get('action_tag'),
                'label': node.get('label'),
            }
        )
        if len(out) >= MAX_ANCHORS:
            break
    return out


def _source(row, payload: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        'report_date': payload.get('report_date'),
        'report_type': payload.get('report_type'),
        'announcement_title': None,
        'title_note': '上游快照只提供报告期与报告类型，未提供公告标题与公告发布日期',
        'fund_code': payload.get('fund_code'),
        'fund_name': payload.get('fund_name'),
        'data_source': row.source,
        'fetched_at': row.fetched_at.isoformat() if row.fetched_at else None,
        'label': payload.get('label'),
        'summary': payload.get('summary'),
    }


def build_evidence_anchors(db: Session, mgr_code: Optional[str]) -> Dict[str, Any]:
    """组装 `evidence_anchors` 块（维度⑥）。"""
    from app.domains.funds.models import ManagerSayDoCache  # noqa: PLC0415

    if not mgr_code:
        return _unavailable('缺少经理代码')
    row = db.query(ManagerSayDoCache).filter(ManagerSayDoCache.mgr_code == mgr_code).first()
    if row is None:
        return _unavailable('该经理无季报原文对账快照（manager_say_do_cache 未采集）')
    payload = row.payload_json if isinstance(row.payload_json, dict) else {}
    if not payload.get('available'):
        return _unavailable(payload.get('reason') or '季报原文对账快照不可用')

    anchors = _anchors(payload.get('nodes') or [])
    source = _source(row, payload)
    if not anchors:
        return {
            'coverage': 'partial',
            'available': True,
            'basis_note': BASIS_NOTE,
            'source': source,
            'anchors': [],
            'reason': '快照可用但无可定位的原文引句',
        }
    return {
        'coverage': 'available',
        'available': True,
        'basis_note': BASIS_NOTE,
        'source': source,
        'anchors': anchors,
        'reason': None,
    }


__all__ = ['BASIS_NOTE', 'MAX_ANCHORS', 'build_evidence_anchors']
