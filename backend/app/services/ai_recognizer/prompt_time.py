# -*- coding: utf-8 -*-
"""prompt 里的「今天」：决策轮与叙事轮共用的日期片段（#3424）。

为什么单源的是**取值口径**而不是拼装函数
--------------------------------------
两处的位置成本完全不同，拼装结果必须不一样：
- 决策轮：必须拼在 system prompt **最末尾**。前缀缓存从第一个字向后连续匹配，
  日期每天变一次；放中段会让其后的一切（工具清单 / Plan 指令）在跨天首个请求
  全部 miss，放末尾只损失日期自己那约 20 个字符（当量差约 160 倍：3288 vs 20 token）。
- 叙事轮：user message 每轮都变（提问 + 工具数据），前缀本来不命中，位置无所谓。

单源的是「今天是哪天」——一律取 ``today_shanghai()``（业务日）。用 ``date.today()``
会在 UTC 16:00-24:00 差一天，区间倒推整整错一天（仓库铁律，见 README）。

为什么精度到天
------------
区间类提问（「近 3 个月」→ ``start_date``）只需要知道今天是哪天；秒级既无用途，
又让同一会话的每轮都 miss。
"""

from typing import Optional

from app.core.time_utils import today_shanghai


def today_line(day: Optional[str] = None) -> str:
    """决策轮用：**带前导换行**，供直接拼在 prompt 末尾。``day`` 仅供测试注入。"""
    return '\n今天是 %s。' % (day or today_shanghai())


def today_clause(day: Optional[str] = None) -> str:
    """叙事轮用：**带尾随换行**，供拼在「用户本轮提问」之前。"""
    return '今天是 %s。\n' % (day or today_shanghai())


__all__ = ['today_clause', 'today_line']
