# -*- coding: utf-8 -*-
"""Agent 叙事**正文**里的内部标识 → 人话（单一真源，纯函数）。

与 ``agent_display_labels`` 的分工
---------------------------------
那边管「表格表头 / 枚举值」（``pnl`` 列表头、``asset_type=stock`` 值翻译）；
这边管**散文里漏出来的字段名与方法名**——两者都在面向用户，但出口不同
（表格由后端成表，散文由模型写）。混进同一个模块会让「改散文口径」牵连表格渲染。

为什么需要确定性兜底，而不是只靠 prompt
--------------------------------------
``narrative_prompt.LANGUAGE_CONTRACT`` 已要求「英文字段名 / 英文取值不要原样写」，
但它当时只举了 ``level: info/caution`` 这一类。2026-12-20 真机（会话 58d779f5）：
模型写「全期年化收益率（采用 XIRR 计算）为 13.31%」，并把工具出参逐字段念了一遍。
字段随工具增长、prompt 只能举例，**举例必然追不上新增**；而字段名是**有限且已知**的
（工具出参 key 是机器契约，不能改名），所以这里按「标识符 → 人话」做一次确定性替换，
prompt 负责「别念字段清单」，本模块负责「就算念了也不露出英文字段名」。

边界
----
- 只替换**独立标识符**（前后不能是 ``[A-Za-z0-9_]``）：``pnl_rate`` 不能被 ``pnl``
  截成「盈亏_rate」，故长键必须排在短键之前；
- 只删「说了等于没说」的括注（``（采用 XIRR 计算）`` / ``（按市值口径）`` 这类）：
  替换后它只剩同义重复，留着读起来像机器翻译；带实质内容的括注（``（资金加权）``）
  不动；
- 幂等：``humanize(humanize(x)) == humanize(x)``；非字符串原样返回。
"""

import re
from typing import Tuple

#: 内部标识 → 人话。**长键在前**（``xirr_reason`` 先于 ``xirr``、``pnl_rate`` 先于 ``pnl``），
#: 顺序即正确性：反过来会把 ``pnl_rate`` 截成「盈亏_rate」。
#: 取值只覆盖**当前工具出参里真会出现**的 key；新增工具出参时在这里补一行，
#: 不要改工具出参（那是评估集与前端表格的机器契约）。
PROSE_TERMS: Tuple[Tuple[str, str], ...] = (
    ('xirr_reason', '不可计算原因'),
    ('cashflow_basis', '现金流口径'),
    ('cashflow_count', '现金流笔数'),
    ('total_invested', '累计买入'),
    ('total_withdrawn', '累计卖出'),
    ('net_invested', '净投入本金'),
    ('current_value', '当前市值'),
    ('total_return', '累计收益'),
    ('contribution_pct', '贡献占比'),
    ('market_value', '市值'),
    ('pnl_rate', '盈亏率'),
    ('avg_price', '成本价'),
    ('fees', '手续费'),
    ('xirr', '年化收益率'),
    ('pnl', '盈亏'),
)

#: 标识符边界：与代码里的命名一致（字母/数字/下划线算同一个词），
#: 大小写不敏感（``XIRR`` 与 ``xirr`` 是同一个东西；用户不该看到任何一种写法）。
_BOUNDARY = r'(?<![A-Za-z0-9_]){}(?![A-Za-z0-9_])'
_COMPILED = tuple((re.compile(_BOUNDARY.format(re.escape(term)), re.IGNORECASE), label) for term, label in PROSE_TERMS)

#: 同义重复的括注：替换后只剩「采用 年化收益率 计算」这类废话。
#: 必须带方法词（计算/口径/方式）才删——``（资金加权）`` 这类有实质信息的保留。
_REDUNDANT_PAREN = re.compile(
    r'[（(]\s*(?:采用|使用|依据|按)?\s*'
    r'(?:年化收益率|资金加权|净投入本金|累计买入|累计卖出|当前市值|累计收益|手续费|现金流笔数|'
    r'盈亏率|盈亏|贡献占比|市值|成本价)'
    r'\s*(?:计算|口径|方式)\s*[）)]'
)


def humanize(text):
    """把散文里的内部标识替换成人话；非字符串 / 空串原样返回（幂等）。"""
    if not isinstance(text, str) or not text:
        return text
    out = text
    for pattern, label in _COMPILED:
        out = pattern.sub(label, out)
    return _REDUNDANT_PAREN.sub('', out)


__all__ = ['PROSE_TERMS', 'humanize']
