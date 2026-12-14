# -*- coding: utf-8 -*-
"""思考流（#3518）：reasoning 经 sink 外发、按句过护栏、超长截断。

四条判据，任何一条被改回去都必须转红：

1. **无 sink 不外发**：决策轮 / 非流式路径仍按原口径丢弃思考（否则决策轮的 JSON
   推理会漏到用户面前）；
2. **外发即计入 emitted**：已发出思考、正文没来就断流时**不许重试**——重试会让
   同一段思考吐两遍；
3. **逐句过护栏**：思考里出现「保证收益」这类句子必须被替换成免责声明，不能因为
   「它只是思考」就绕过正文那套规则；
4. **超长截断**：开思考的模型能吐几万 token，超上限后停止外发（不让 DOM 爆掉）。
"""

import json

from app.services.ai_recognizer import llm_stream, thinking_stream


class _FakeResp:
    """最小 SSE 响应：只要 iter_lines / raise_for_status / close。"""

    def __init__(self, lines):
        self._lines = lines

    def iter_lines(self, decode_unicode=False):
        assert decode_unicode is False, '必须自己按 UTF-8 解码，见 _decode_line'
        return iter(self._lines)

    def raise_for_status(self):
        return None

    def close(self):
        return None


def _frame(**obj):
    return f'data: {json.dumps(obj)}'.encode('utf-8')


def _reasoning(piece):
    return _frame(choices=[{'delta': {'reasoning_content': piece}}])


def _consume(lines):
    resp = _FakeResp([*lines, b'data: [DONE]'])
    return llm_stream._consume(resp, on_delta=None, should_abort=None, usage_sink=None)


# ── sink 口径 ───────────────────────────────────────────────────────────────
def test_reasoning_dropped_without_sink():
    """没有 sink（决策轮 / 非流式）→ 思考丢弃，且**不算**吐过字（仍可重试）。"""
    text, emitted = _consume([_reasoning('先想一下')])
    assert text == ''
    assert emitted is False


def test_reasoning_forwarded_in_order_via_sink():
    seen = []
    with llm_stream.reasoning_sink(seen.append):
        text, emitted = _consume(
            [_reasoning('先看'), _reasoning('持仓'), _frame(choices=[{'delta': {'content': '答案'}}])]
        )
    assert seen == ['先看', '持仓'], '思考必须按到达顺序全量外发'
    assert text == '答案' and emitted is True


def test_reasoning_shown_blocks_retry_even_without_content():
    """思考已外发、正文未到 → emitted=True（不重试，否则思考吐两遍）。"""
    with llm_stream.reasoning_sink(lambda _t: None):
        _text, emitted = _consume([_reasoning('只想不说')])
    assert emitted is True


def test_sink_scope_restored_after_with_block():
    """sink 是 with 作用域：退出后回到丢弃（不能泄漏到下一轮）。"""
    seen = []
    with llm_stream.reasoning_sink(seen.append):
        _consume([_reasoning('块内')])
    _consume([_reasoning('块外')])
    assert seen == ['块内']


# ── 句级切分与护栏 ──────────────────────────────────────────────────────────
def test_thinking_stream_splits_by_sentence():
    seen = []
    stream = thinking_stream.ThinkingStream(seen.append)
    stream.feed('第一句。第')
    assert seen == ['第一句。'], '凑齐一句就推，不等整节'
    stream.feed('二句没有句号')
    assert seen == ['第一句。'], '半句留在缓冲里'
    stream.flush()
    assert seen == ['第一句。', '第二句没有句号'], '末句由 flush 补推'


def test_thinking_stream_sanitizes_rule_hits():
    """思考与正文同一套护栏：「保证收益」必须被替换，不能从思考通道漏出去。"""
    seen = []
    stream = thinking_stream.ThinkingStream(seen.append)
    stream.feed('这只基金保证收益20%。')
    assert len(seen) == 1
    assert '保证收益' not in seen[0], f'违规句未替换：{seen[0]}'
    assert seen[0].strip(), '替换后不能是空串（前端会渲染出一个空白行）'


def test_thinking_stream_truncates_over_limit():
    seen = []
    stream = thinking_stream.ThinkingStream(seen.append, max_chars=5)
    stream.feed('一二三。四五六。七八九。')
    assert seen == ['一二三。'], f'超过上限后必须停止外发：{seen}'
