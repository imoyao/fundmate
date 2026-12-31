# -*- coding: utf-8 -*-
"""基金经理季报/年报原文标注：输入打标、QC 跳过标注区、渲染去标（D211）。

硬编码结构 ``<<VERBATIM>>...<</VERBATIM>>`` 是「这是经理定期报告原文」的唯一机器口径：
事实包下发前只给 ``evidence_anchors.anchors[*].quote`` 打标；模型引用原文须原样保留
标注且内容为该原文引句的连续片段；QC 用等长空白遮蔽合规标注区后再跑禁用词/数字检查，
标注区外与自拟措辞仍逐字严格拦截；渲染层去掉标注符号，用户看到干净引文。
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, Tuple

VERBATIM_OPEN = '<<VERBATIM>>'
VERBATIM_CLOSE = '<</VERBATIM>>'
_VERBATIM_RE = re.compile(re.escape(VERBATIM_OPEN) + r'(.*?)' + re.escape(VERBATIM_CLOSE), re.DOTALL)

VERBATIM_RULE = (
    '6. 季报/年报原文引述：事实包中 `evidence_anchors.anchors[*].quote` 由 `<<VERBATIM>>...<</VERBATIM>>` '
    '硬编码标注为基金经理定期报告原文。引用原文时只摘其**连续片段**，原样用这两个标注包住该片段；'
    '标注区内的禁用词与数字按原文豁免（机器会核对片段确属原文锚点），标注区外仍严格执行第 1、2、3 条。'
    '禁止把自拟措辞或操作指令塞进标注区，禁止漏闭合标注。'
)


def _original_quotes(fact_bundle: Any) -> list[str]:
    anchors = ((fact_bundle or {}).get('evidence_anchors') or {}).get('anchors') or []
    return [
        anchor['quote']
        for anchor in anchors
        if isinstance(anchor, dict) and isinstance(anchor.get('quote'), str) and anchor['quote'].strip()
    ]


def mark_fact_bundle(fact_bundle: Dict[str, Any]) -> Dict[str, Any]:
    """深拷贝事实包并给季报/年报原文引句打标，绝不改动事实层与 QC 输入。"""
    marked = copy.deepcopy(fact_bundle)
    for anchor in (marked.get('evidence_anchors') or {}).get('anchors') or []:
        if isinstance(anchor, dict) and isinstance(anchor.get('quote'), str) and anchor['quote'].strip():
            anchor['quote'] = f'{VERBATIM_OPEN}{anchor["quote"]}{VERBATIM_CLOSE}'
    return marked


def prepare_text_for_qc(text: str, fact_bundle: Any) -> Tuple[str, bool]:
    """合规标注区遮成等长空白（位置不漂移），并返回是否存在未闭合/非法标注。"""
    quotes = _original_quotes(fact_bundle)
    chars = list(text)
    illegal = False
    cursor = 0
    for match in _VERBATIM_RE.finditer(text):
        inner = match.group(1)
        if any(inner in quote for quote in quotes):
            for idx in range(match.start(), match.end()):
                chars[idx] = ' '
        else:
            illegal = True
        cursor = match.end()
    tail = text[cursor:]
    illegal = illegal or VERBATIM_OPEN in tail or VERBATIM_CLOSE in tail
    return ''.join(chars), illegal


def strip_markers(node: Any) -> Any:
    """递归去掉渲染层的标注符号，保留原文内容本身。"""
    if isinstance(node, str):
        return node.replace(VERBATIM_OPEN, '').replace(VERBATIM_CLOSE, '')
    if isinstance(node, dict):
        return {key: strip_markers(value) for key, value in node.items()}
    if isinstance(node, list):
        return [strip_markers(item) for item in node]
    return node


__all__ = [
    'VERBATIM_OPEN',
    'VERBATIM_CLOSE',
    'VERBATIM_RULE',
    'mark_fact_bundle',
    'prepare_text_for_qc',
    'strip_markers',
]
