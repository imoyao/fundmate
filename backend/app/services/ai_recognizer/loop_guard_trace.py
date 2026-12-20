# -*- coding: utf-8 -*-
"""防打转护栏拦截留痕（2026-12-20，源 https://github.com/imoyao/fundmate/issues/3823）。

WHY
---
拦截点原先在 ``_write_trace`` 之前，线上只剩 ``state.loop`` 里的哈希可反推，
本次排障成本全在这里。拦一次就落一行 ``agent_trace(status='blocked', blocked=True,
guard_hits=['loop_guard'])``，与会话行同生命周期（不 commit）。

``agent_loop`` 局部导入：它 import 本包，顶部导入即循环引用；trace 写入本身是旁路
（``_write_trace`` 内部自带 try/except，绝不打断对话）。
"""

GUARD_HIT = 'loop_guard'


def write_blocked(session) -> None:
    """拦一次记一行：status=blocked / blocked=True / guard_hits=['loop_guard']。"""
    if session is None:  # 离线直调（单测不带会话行）时无 trace 可落
        return
    from app.services.ai_recognizer import agent_loop

    agent_loop._write_trace(session, intent='blocked', status='blocked', blocked=True, guard_hits=[GUARD_HIT])


__all__ = ['GUARD_HIT', 'write_blocked']
