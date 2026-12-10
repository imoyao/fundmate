# -*- coding: utf-8 -*-
"""叙事轮的数据投影：行数组 → 聚合计数 + 首尾摘录（#3430）。

## 为什么要有这一层

叙事轮的 prompt 约 99% 是工具数据（family=1 真库实测：``list_position_pnl`` 256 行 /
56,713 字符，占 prompt 99.1%；``get_return_attribution`` 389 行 / 56,168 字符）。
而用户问的是「哪只赚最多、哪只亏最多」——模型却要先把 256 行读完才能回答。
context 越长，首字延迟越高、模型自己数错的概率越大（数值该由代码算好，不该让
模型当聚合器，与 D19 同一原则）。

投影只压 **prompt**，不动工具出参：前端表格 / trace / 评估集看到的仍是全量，
少一类「答案说 16 条、表格有 50 条」的对不上。

## 三条硬约束

1. **摘录 ≠ 缺失**：必须带显式说明。上一轮实测模型会把「我省略了」读成
   「数据里没有」（与 #3424 同族），于是回答第一句变成「数据中未包含未列出的 236 条」；
2. **不许求和**：摘录行求和得到的是「两端之和」而不是合计；合计口径只在组合汇总
   工具一处，故这里只给**计数**，不给金额合计；
3. **确定性**：只按工具返回顺序取首尾，不重排、不猜语义——排序口径写在工具自己的
   description 里，投影层不再引入第二套。
"""

import json
from typing import Any, List, Optional

from loguru import logger

#: 首尾各留几条：够「赚最多 / 亏最多」各说三五句，也不至于让模型误以为拿到了全量。
HEAD_ROWS = 8
TAIL_ROWS = 8

#: 少于这个行数不投影：摘录 16 行省不下多少，却要多一段说明（说明本身也要 token）。
MIN_ROWS_TO_PROJECT = 24

#: 工具专属的追问话术：投影把中间行拿掉了，得告诉模型「用户追问时怎么接」。
_FOLLOWUP_HINTS = {
    'list_position_pnl': '用户问起没列出的那只时，请他给出标的名称或代码，下一轮能按代码精确查这一只。',
    'list_transactions': '逐笔流水只摘录了首尾；用户问起中间某笔时，请他给出标的或日期，下一轮按 symbol / 区间精确查。总笔数读 total，不要数 items。',
}


def _steps_of(data: Any) -> Optional[list]:
    """plan 结果（``{'steps': [{'tool', 'data'}]}``）的步骤数组；非 plan 返回 None。"""
    if isinstance(data, dict) and isinstance(data.get('steps'), list):
        return data['steps']
    return None


def _rows_key(data: Any) -> Optional[str]:
    """行数组所在的键（当前契约只有 ``items``）；不是行数组返回 None。"""
    if isinstance(data, dict) and isinstance(data.get('items'), list):
        return 'items'
    return None


def _sign_counts(rows: List[Any]) -> Optional[dict]:
    """浮盈 / 浮亏 / 持平条数；有一行缺数值 ``pnl`` 就整体不给（不拿部分样本冒充全量）。"""
    values = [r.get('pnl') if isinstance(r, dict) else None for r in rows]
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return None
    return {
        'profit': sum(1 for v in values if v > 0),
        'loss': sum(1 for v in values if v < 0),
        'flat': sum(1 for v in values if v == 0),
    }


def _note(total: int, shown: int, omitted: int, signs: Optional[dict], tool_name: str) -> str:
    """摘录说明：把「这不是缺失」写死，并给出追问路径（否则模型只会说「数据里没有」）。"""
    counts = ''
    if signs:
        counts = f'（盈利 {signs["profit"]} 条、亏损 {signs["loss"]} 条、持平 {signs["flat"]} 条）'
    hint = _FOLLOWUP_HINTS.get(tool_name, '')
    return (
        f'共 {total} 条{counts}；此处只摘录按工具返回顺序的首 {HEAD_ROWS} 条与末 {TAIL_ROWS} 条'
        f'（合计 {shown} 条），中间 {omitted} 条未逐条列出。'
        '这是为控制篇幅做的摘录，不是数据缺失：不要说「数据里没有」「未提供完整列表」'
        '或「缺少明细」。摘录行只够举例，不要对它们求和或据此推算合计——'
        '组合级合计请用组合汇总类工具。' + hint
    )


def _project_rows(data: dict, key: str, tool_name: str) -> dict:
    rows = data[key]
    if len(rows) <= MIN_ROWS_TO_PROJECT:
        return data
    head, tail = rows[:HEAD_ROWS], rows[-TAIL_ROWS:]
    shown = len(head) + len(tail)
    signs = _sign_counts(rows)
    projected = {
        **data,
        key: head + tail,
        'count': len(rows),
        'projection': {
            'total': len(rows),
            'shown': shown,
            'omitted': len(rows) - shown,
            'note': _note(len(rows), shown, len(rows) - shown, signs, tool_name),
        },
    }
    logger.info(
        '[agent.projection] tool={} rows={} kept={} chars={}->{}',
        tool_name or '-',
        len(rows),
        shown,
        len(json.dumps(data, ensure_ascii=False)),
        len(json.dumps(projected, ensure_ascii=False)),
    )
    return projected


def _project_steps(data: dict, steps: list) -> dict:
    """逐步投影；任一步真的变了才换新对象（全没变时返回原对象，调用方可按 is 判断）。"""
    projected = []
    changed = False
    for step in steps:
        if not isinstance(step, dict) or 'data' not in step:
            projected.append(step)
            continue
        sub = project(step['data'], str(step.get('tool') or ''))
        if sub is not step['data']:
            step = {**step, 'data': sub}
            changed = True
        projected.append(step)
    return {**data, 'steps': projected} if changed else data


def project(data: Any, tool_name: str = '') -> Any:
    """投影工具数据；不触发（无行数组 / 行数不够）时**原对象原样返回**。

    幂等：投影后的数据行数已降到 16 条，再次调用直接返回原对象。
    """
    steps = _steps_of(data)
    if steps is not None:
        return _project_steps(data, steps)
    key = _rows_key(data)
    if key is None:
        return data
    return _project_rows(data, key, tool_name)


__all__ = ['HEAD_ROWS', 'MIN_ROWS_TO_PROJECT', 'TAIL_ROWS', 'project']
