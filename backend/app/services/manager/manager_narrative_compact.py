# -*- coding: utf-8 -*-
"""判断层事实包结构裁剪：按字段收紧图表用逐日时序，而非按字符硬切字符串。

WHY：事实层 ``career_timeline.segments[*].points`` 是给前端画净值曲线的逐日序列
（实测单经理 1869 点、72691 字符，占完整事实包 98874 字符的 73.5%），判断层
叙事只需 ``metrics`` 里的年化/回撤/风格摘要。旧实现在 ``MAX_FACT_CHARS=40000``
处做字符串前缀硬截断，恰好切在 ``points`` 中途，把排在后面的 ``conclusion`` /
``review_conditions`` / ``cross_company`` 整段吞掉，并且不生成 ``fact_ref_path_hint``；
而 QC 仍以完整事实包判分，于是模型被要求引用自己根本没收到的事实字段。

裁剪只保留首尾两个真实点位，所有路径结构与数值仍来自原事实包，QC 口径不放宽。
"""

import copy
from typing import Any, Dict

PRESERVED_POINTS = 2


def compact_for_prompt(fact_bundle: Dict[str, Any]) -> Dict[str, Any]:
    """深拷贝并收紧逐日净值点，避免图表时序挤掉结论与改判字段。"""
    slim = copy.deepcopy(fact_bundle)
    timeline = slim.get('career_timeline')
    if not isinstance(timeline, dict):
        return slim
    for segment in timeline.get('segments') or []:
        if not isinstance(segment, dict):
            continue
        points = segment.get('points')
        if isinstance(points, list) and len(points) > PRESERVED_POINTS:
            segment['points'] = [points[0], points[-1]]
    return slim


__all__ = ['PRESERVED_POINTS', 'compact_for_prompt']
