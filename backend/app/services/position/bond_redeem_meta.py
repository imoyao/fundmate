# -*- coding: utf-8 -*-
"""债券兑付子类型（到期/强赎/回售）的值域与标注（M29/P2）。"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

#: 与 core.asset_operations 的 bond_redeem 声明同源
REDEEM_KINDS = frozenset({'maturity', 'force_redeem', 'put'})


def resolve_redeem_kind(raw: Any) -> Optional[str]:
    """归一兑付子类型；空值返回 None（旧导入兼容），非法值抛 ValueError。"""
    kind = str(raw).strip() if raw not in (None, '') else None
    if kind is not None and kind not in REDEEM_KINDS:
        raise ValueError(f'非法兑付子类型 redeem_kind={kind!r}，必须是 {sorted(REDEEM_KINDS)}')
    return kind


def redeem_annotation_kwargs(kind: Optional[str]) -> Dict[str, Any]:
    """写流水时附带的 extra + 操作标注；未指定子类型时均为 None（不编造）。"""
    if not kind:
        return {'extra': None, 'operation_rule': None, 'operation_evidence': None}
    evidence = json.dumps({'redeem_kind': kind}, ensure_ascii=False)
    return {'extra': evidence, 'operation_rule': 'bond_redeem.kind_v1', 'operation_evidence': evidence}


__all__ = ['REDEEM_KINDS', 'redeem_annotation_kwargs', 'resolve_redeem_kind']
