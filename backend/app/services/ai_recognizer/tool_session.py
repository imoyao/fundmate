# -*- coding: utf-8 -*-
"""工具面统一只读会话（从 ``tools.py`` 拆出，供所有 tools*.py 复用）。

为什么独立成模块
----------------
``tools.py`` 被冻结在 699 行，且 ``test_tool_readonly_session`` 钉死
「tools*.py 裸 ``database.get_session()`` 至多 1 处且只能 advisor」。
新增域工具（逐笔流水等）若各自写 `with database.get_session()`，就会
第 2 次踩进同一个坑：会话退出即 close，未提交的写结果留不下，但 flush
已走过 `BEGIN IMMEDIATE`——工具执行期间写锁真实存在，会与发起本轮对话的
请求互锁（2026-12-09 真机：两次各等 33s 报 database is locked）。

把上下文管理器下沉到这里，tools.py 与 tools_transactions.py 都 import 它，
裸会话只此一处；advisor 的豁免仍保留（它只查名录、零 pnl 依赖）。
"""

from contextlib import contextmanager

from app.core import database  # 模块级引用，禁止 from-import（#1608 晚绑定守卫）
from app.services.pnl import pnl_snapshot_store


@contextmanager
def tool_session():
    """只读语义：会话上关掉收益日历快照物化，不写、不抢锁。

    读路径不受影响（已物化的行照常命中），数值口径也不变，只是每次现算。
    """
    with database.get_session() as db:
        pnl_snapshot_store.disable_materialize(db)
        yield db


__all__ = ['tool_session']
