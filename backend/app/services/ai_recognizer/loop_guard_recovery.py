# -*- coding: utf-8 -*-
"""防打转护栏拦截后的幽灵轮次收拾（2026-12-19）。

为什么单独一个模块
------------------
``agent_loop.py`` 被体量守卫冻结（964 行只减不增），且这段语义与取消收尾同源：
都是「把本轮在 checkpoint 已提交的占位写回原值」；护栏专属的差异只有一条——
**连击计数不能跟着还原一起丢**（否则每拦一次就清零，同一问法还能再空转三轮）。
事实链（真机 session=316dc51c…，2026-12-19）
------------------------------------------
1. ``_run_agent_impl`` 在首个写点 append `{user, assistant: ''}` 并 checkpoint 提交；
2. 第三轮同指纹澄清被 ``loop_guard.enforce`` 抛 SBException；
3. 旧的异常路径不做还原，工作线程 close() 前的回滚撤不掉已提交的占位，
   于是会话里永久留下一条空回复轮次——用户看到的是「问了，但机器人没答」。
"""

from contextlib import contextmanager

from app.core.exceptions import SBException
from app.services.ai_recognizer import cancellation, loop_action


@contextmanager
def ghost_turn_guard(ctx):
    """包住决策/工具段：SBException 时还原幽灵轮次再抛，调用方无需 try/except。

    异常还原属于本模块职责（见下），放这里让冻结的 ``agent_loop.py`` 只留一层
    ``with``，不因 ruff format 展开长调用而撞体量基线。
    """
    try:
        yield
    except SBException as exc:
        restore_ghost_turn(ctx)
        loop_action.record_block(ctx, exc)  # 拦截留痕（不写这行线上看不见「被拦过」）
        raise


def restore_ghost_turn(ctx) -> None:
    """护栏拦截：还原本轮快照，但保留 ``state['loop']`` 连击计数。

    计数必须留住：否则每拦一次就清零，同一问法还能再空转三轮才再次被拦。
    其余字段（turn_count / messages / key_facts / summary）逐个回到本轮前，
    与取消语义一致——「该轮从未发生」，不留下空 assistant 回合。
    """
    session, state = ctx.session, ctx.state
    loop_state = state.get('loop')
    cancellation.restore_session(session, ctx.snap)
    if loop_state is not None:
        session.state = {**(session.state or {}), 'loop': loop_state}


__all__ = ['ghost_turn_guard', 'restore_ghost_turn']
