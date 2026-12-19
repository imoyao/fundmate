# -*- coding: utf-8 -*-
"""消息契约（#3760）：稳定 id + 历史分支（variants）+ prompt 投影."""

import pytest

from app.core.exceptions import SBException
from app.services.ai_recognizer import turn_messages


def test_new_turn_carries_stable_id():
    """新建轮次就带 id（32 位 hex）；两条互不相同."""
    a, b = turn_messages.new_turn('问题一'), turn_messages.new_turn('问题二')
    assert len(a['id']) == 32 and a['id'] != b['id']
    assert a['user'] == '问题一' and a['assistant'] == ''


def test_for_prompt_projects_only_user_and_assistant():
    """prompt 投影剥掉 id / variants——随机串与已废弃回答都不该进模型上下文."""
    msgs = [
        {'id': 'x' * 32, 'user': '一', 'assistant': '答一', 'variants': ['旧答']},
        {'id': 'y' * 32, 'user': '二', 'assistant': '答二'},
    ]
    assert turn_messages.for_prompt(msgs) == [
        {'user': '一', 'assistant': '答一'},
        {'user': '二', 'assistant': '答二'},
    ]


def test_last_id_returns_tail_id_and_none_when_absent():
    assert turn_messages.last_id([{'user': 'a'}, {'id': 'm1', 'user': 'b'}]) == 'm1'
    assert turn_messages.last_id([]) is None
    assert turn_messages.last_id([{'user': '无 id'}]) is None


def test_regenerate_index_only_accepts_last_message():
    """最小版只允许最后一条：中间那条重生成会让后续轮次成为悬空分支."""
    msgs = [{'id': 'm1'}, {'id': 'm2'}]
    assert turn_messages.regenerate_index(msgs, 'm2') == 1
    with pytest.raises(SBException) as exc:
        turn_messages.regenerate_index(msgs, 'm1')
    assert exc.value.status_code == 400
    assert '最后一条' in exc.value.message


def test_regenerate_index_unknown_or_blank_id_rejected():
    with pytest.raises(SBException) as exc:
        turn_messages.regenerate_index([{'id': 'm1'}], 'nope')
    assert '刷新' in exc.value.message
    with pytest.raises(SBException):
        turn_messages.regenerate_index([{'id': 'm1'}], '')


def test_ensure_ids_fills_missing_and_counts():
    """存量补齐：只补缺的、不动已有的、返回补齐条数（迁移用它计数）."""
    filled, count = turn_messages.ensure_ids([{'user': 'a', 'assistant': 'b'}, {'id': 'keep', 'user': 'c'}])
    assert count == 1
    assert filled[0]['id'] and len(filled[0]['id']) == 32
    assert filled[1]['id'] == 'keep'

    _, again = turn_messages.ensure_ids(filled)
    assert again == 0  # 幂等


def test_attach_message_id_skips_cancelled():
    """取消轮不挂 message_id：那轮从未发生，挂上去会把重生成打到上一条回答上."""
    session = type('S', (), {'messages': [{'id': 'm1', 'user': 'q', 'assistant': 'a'}]})()
    assert turn_messages.attach_message_id(session, {'type': 'result'})['message_id'] == 'm1'
    assert 'message_id' not in turn_messages.attach_message_id(session, {'type': 'cancelled'})
