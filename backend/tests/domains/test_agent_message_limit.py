# -*- coding: utf-8 -*-
"""单轮提问长度上限（``_MESSAGE_MAX_LEN``）的契约测试.

为什么单开一张票：``AgentChatRequest.message`` 在 2026-12-22 之前**零约束**
（实测前端填 3000 字，发送按钮照常可点、后端照单全收），而这一段文本会连同
账本上下文一起进上游模型——长度就是钱。用例钉三件事：

1. 上限值 = 2000（与前端 ``composerLimit.ts`` 的 ``COMPOSER_MAX_CHARS`` 同值，
   前端那张票也断言了 2000；两边改一边就会各红一边）；
2. 边界：恰好 2000 通过、2001 被拒（写反了「>=」「>」这里立刻红）；
3. 计数口径是**码点**而不是 UTF-16 unit：2000 个 emoji 在 JS 里是 4000 个
   code unit，若按 unit 计就会误拒——前端 ``textLength`` 同样按码点（D73）。
"""

import pytest
from pydantic import ValidationError

from app.domains.agent.schemas import _MESSAGE_MAX_LEN, AgentChatRequest


def test_limit_value_is_shared_with_frontend():
    """改上限必须同步改前端 COMPOSER_MAX_CHARS（那张票也钉了同一个数）."""
    assert _MESSAGE_MAX_LEN == 2000


def test_message_at_limit_passes():
    req = AgentChatRequest(message='字' * _MESSAGE_MAX_LEN)
    assert len(req.message) == _MESSAGE_MAX_LEN


def test_message_over_limit_is_rejected():
    with pytest.raises(ValidationError):
        AgentChatRequest(message='字' * (_MESSAGE_MAX_LEN + 1))


def test_limit_counts_code_points_not_utf16_units():
    """增补平面字符按 1 个码点算——与 Python len() / 前端 textLength 同口径."""
    text = '😀' * _MESSAGE_MAX_LEN
    assert len(text.encode('utf-16-le')) // 2 == _MESSAGE_MAX_LEN * 2
    req = AgentChatRequest(message=text)
    assert len(req.message) == _MESSAGE_MAX_LEN


def test_regenerate_may_omit_message():
    """重新生成（#3760）允许 message 留空，长度上限不能把它拦掉."""
    req = AgentChatRequest(message='', session_id='sess-x', regenerate_id='turn-x')
    assert req.message == ''
