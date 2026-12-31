# -*- coding: utf-8 -*-
"""AI 持仓候选 → `StandardHoldingRecord` 的转换。

从 `domains/ocr/views.py` 下沉（`check_view_thickness.py` 判据：视图只做 HTTP
编排，字段映射属于业务规则）。交易侧走 `txn_candidates_to_records`，持仓侧原本
把映射写在视图里，于是「按名称反查命中的 `type` 要并到 `asset_type`」「告警要随
记录回前端」这类规则只能藏在视图的行构建里，改一次就顶破视图基线。
"""

from datetime import date
from typing import Dict, List, Optional

from app.core.constants import PositionSource
from app.services.common.import_records import StandardHoldingRecord


def _parse_snapshot_date(raw) -> Optional[date]:
    """快照日 ISO 解析；非法/缺失返回 None（与交易侧宽松口径一致，不编造日期）。"""
    text = str(raw or '').strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def records_from_candidates(items: List[Dict], ledger_id: Optional[int] = None) -> List[StandardHoldingRecord]:
    """候选行 → 持仓记录。

    候选行字段（`HoldingRecognizer` 输出，已 enrich）：
    ``code / symbol / asset_type / type / name / shares / avg_cost /
    market_value / snapshot_date / warnings``。
    """
    records = []
    for it in items:
        records.append(
            StandardHoldingRecord(
                symbol=it.get('symbol') or it.get('code', ''),
                name=it.get('name') or '',
                # 名称-only 行由 enrich 回填的是通用键 `type`（交易/持仓共用那段反查），
                # 持仓侧字段叫 asset_type；不并过来会让「按名称反查命中」的行丢了类型
                asset_type=it.get('asset_type') or it.get('type') or '',
                shares=it.get('shares') or 0,
                nav=it.get('avg_cost') or 0,
                market_value=it.get('market_value') or 0,
                snapshot_date=_parse_snapshot_date(it.get('snapshot_date')),
                currency='CNY',
                source=PositionSource.AI_HOLDING.value,
                ledger_id=ledger_id,
                account_name='',
                import_hash='',
            )
        )
    return records


def apply_candidate_display_fields(rows: List[Dict], items: List[Dict]) -> List[Dict]:
    """在持仓预览行上回填识别告警（与交易侧 ``apply_row_display_fields`` 同构）。

    告警属于「候选行 → 预览行」的展示层信息，不进 ``StandardHoldingRecord``：
    文件解析通道没有这个概念，塞进领域记录等于让两条通道都背一个恒空字段
    （也会顶破 ``guard_service_size`` 的冻结基线）。缺代码的行保住之后，
    还得让用户知道「这行为什么没有代码、要补什么」。
    """
    warnings_by_code = {}
    for it in items:
        msgs = it.get('warnings') or []
        for key in (it.get('code') or it.get('symbol'), it.get('name')):
            if key:
                warnings_by_code[key] = msgs
    for row in rows:
        row['warnings'] = warnings_by_code.get(row.get('symbol') or row.get('name') or '', [])
    return rows
