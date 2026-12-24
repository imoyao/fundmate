# -*- coding: utf-8 -*-
"""会话消息契约（#3760 P2 重新生成）：稳定消息 id + 历史回答分支（variants）.

`agent_session.messages` 的每一条（一轮 user + assistant）从纯文本升级为**可寻址**的结构：

    {'id': '<hex32>', 'user': '...', 'assistant': '...', 'variants': ['旧答', ...]}

- ``id``：服务端生成的稳定消息 id（重新生成寻址；后续反馈 / 消息级操作复用它）。#3760 之前的
  存量行没有该键，由启动期迁移 ``core.migrations_agent.migrate_agent_session_message_ids`` 补齐；
  写入路径（``agent_loop``）每新建一条就带 id，读路径原样透传、**不猜 id**
  （读路径补 id 会让「同一条消息两次打开得到两个 id」，比缺 id 更糟）；
- ``variants``：被「重新生成」替换掉的**旧回答**（最旧在前，当前回答恒为 ``assistant``）。
  没有该键 = 从未重新生成过；有上限 ``MAX_VARIANTS``，超出丢最旧（单行体积有界）；
- **投影**（``for_prompt``）：进 prompt 的各层（最近原文 / 压缩摘要 / 叙事上文）只吃
  ``{user, assistant}``。id 是随机串（进 prompt 纯烧 token）、variants 是已废弃的回答
  （喂进去模型会把两版答案混起来）——两者都不该出现在模型上下文里。

不改表结构：契约在 JSON 列内演进，零新增表 / 列（数据域登记表无需变更）。
"""

import uuid
from typing import List, Optional

from app.core.exceptions import ErrorCode, SBException

#: 单条消息最多保留几条历史回答（丢最旧）：重生成是低频动作，但 JSON 列体积必须有界
MAX_VARIANTS = 5


def new_id() -> str:
    """新消息 id（32 位 hex，无连字符；随机且会话内唯一）。"""
    return uuid.uuid4().hex


def for_prompt(messages) -> List[dict]:
    """投影成模型可见的两段原文（去掉 id / variants），保持原顺序."""
    out: List[dict] = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        out.append({'user': m.get('user', ''), 'assistant': m.get('assistant', '')})
    return out


def ensure_ids(messages) -> tuple:
    """给缺 id 的条目补 id；返回 ``(新列表, 补齐条数)``（不原地改入参）."""
    out: List[dict] = []
    filled = 0
    for m in messages or []:
        if isinstance(m, dict) and not m.get('id'):
            m = {**m, 'id': new_id()}
            filled += 1
        out.append(m)
    return out, filled


def new_turn(user: str, assistant: str = '') -> dict:
    """新建一条带稳定 id 的轮次记录（assistant 先占位，收尾回填）."""
    return {'id': new_id(), 'user': user, 'assistant': assistant}


def clip(text, cap: int) -> str:
    """硬截断（超长截到 cap 并带省略号）：user / assistant 两侧共用的落库口径."""
    if not isinstance(text, str):
        text = str(text)
    return text if len(text) <= cap else text[: cap - 1] + '…'


def append_turn(messages, user, assistant: str = '', cap: Optional[int] = None) -> list:
    """在原文层末尾追加一条轮次（带稳定 id）；给了 cap 就两侧截断（落库口径）."""
    if cap:
        user, assistant = clip(user, cap), clip(assistant, cap)
    return list(messages or []) + [new_turn(user, assistant)]


def last_id(messages) -> Optional[str]:
    """最后一条带 id 的消息 id（turn 信封 ``message_id`` 的来源）；无则 None."""
    for m in reversed(list(messages or [])):
        if isinstance(m, dict) and m.get('id'):
            return str(m['id'])
    return None


def regenerate_index(messages, message_id) -> int:
    """校验「重新生成」目标并返回其下标；不合法抛 400（SBException）。

    只允许**最后一条**（#3760 最小版）：``messages`` 是线性轮次（每条 user+assistant，
    没有 parent 指针），重生成中间某条会让后续轮次变成语义悬空的分支。
    目标不存在与「不是最后一条」刻意给**不同**文案：前者要用户刷新（会话被裁剪过），
    后者是用法限制。
    """
    msgs = list(messages or [])
    target = (message_id or '').strip()
    if not target:
        raise SBException(ErrorCode.INVALID_PARAMS.code, '缺少要重新生成的消息，请刷新会话后重试', 400)
    for i, m in enumerate(msgs):
        if isinstance(m, dict) and str(m.get('id') or '') == target:
            if i != len(msgs) - 1:
                raise SBException(ErrorCode.INVALID_PARAMS.code, '只能重新生成最后一条回答', 400)
            return i
    raise SBException(ErrorCode.INVALID_PARAMS.code, '这条回答已不在会话里，请刷新会话后重试', 400)


def attach_message_id(session, out):
    """给一轮信封挂上本轮消息 id（`message_id`，前端重新生成 / 反馈共用寻址）.

    取 ``session.messages`` 末条的 ``id``。取消轮**不挂**：那轮语义是「从未发生」，
    末条是上一轮的（挂上去会让前端把重生成打到上一条回答上）。
    """
    if not isinstance(out, dict) or out.get('type') == 'cancelled':
        return out
    if 'message_id' not in out:
        mid = last_id(getattr(session, 'messages', None))
        if mid:
            out['message_id'] = mid
    return out


__all__ = [
    'MAX_VARIANTS',
    'append_turn',
    'attach_message_id',
    'ensure_ids',
    'for_prompt',
    'last_id',
    'new_id',
    'new_turn',
    'regenerate_index',
]
