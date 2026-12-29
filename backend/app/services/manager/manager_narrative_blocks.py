# -*- coding: utf-8 -*-
"""经理研究报告 LM 判断层的 ``_Block`` 形状无损归一（#4208）。

模型偶发把契约里的 ``_Block`` 对象写成 JSON 字符串（如 ``"why_include": "{...}"``）。
本模块只在**不损失任何证据**的前提下还原形态：

- 字符串内容是完整 block JSON 对象（含 ``text`` 与 ``fact_refs``）⇒ 还原为对象，仍走完整 QC；
- 纯字符串（缺 ``fact_refs``）⇒ 原样保留，交给 schema 按契约拒绝，不编造证据锚点、不放宽 QC。
"""

from __future__ import annotations

import json
from typing import Any, List

#: 契约 v2 里所有 ``_Block`` 槽位的字段名（唯一，不会与其它字段重名）
_BLOCK_KEYS = frozenset(
    {
        'thesis',
        'manager_ability',
        'entry_timing',
        'overall',
        'primary_direction',
        'rhythm',
        'return_range',
        'risk_range',
        'why_include',
        'why_limit',
        'when_adjust',
    }
)


def _decode_block_str(value: str, path: str, notes: List[str]) -> Any:
    stripped = value.strip()
    if not (stripped.startswith('{') and stripped.endswith('}')):
        return value
    try:
        decoded = json.loads(stripped)
    except (TypeError, ValueError):
        return value
    if (
        isinstance(decoded, dict)
        and isinstance(decoded.get('text'), str)
        and isinstance(decoded.get('fact_refs'), list)
    ):
        notes.append(f'block 形状归一（{path}）: JSON 字符串 -> 对象')
        return decoded
    return value


def normalize_payload_blocks(node: Any, notes: List[str], path: str = '') -> Any:
    """递归遍历 payload，仅对 ``_Block`` 槽位的 JSON 字符串形态做无损还原；返回归一后的副本。"""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            child = f'{path}.{key}' if path else str(key)
            if key in _BLOCK_KEYS and isinstance(value, str):
                out[key] = _decode_block_str(value, child, notes)
            else:
                out[key] = normalize_payload_blocks(value, notes, child)
        return out
    if isinstance(node, list):
        return [normalize_payload_blocks(value, notes, f'{path}.{i}') for i, value in enumerate(node)]
    return node
