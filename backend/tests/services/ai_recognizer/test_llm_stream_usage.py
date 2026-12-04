# -*- coding: utf-8 -*-
"""流式调用的 token 埋点（#3430：`[llm.stream] ok` 此前不打 tokens/cached）。

为什么单独钉这一条：非流式 `[llm.call] ok` 一直带 `tokens/cached`，流式没有——
于是「叙事轮的缓存命中率」只能用「本轮总 token − 其他调用」反推，而叙事轮之后的
每次调用都会把差值污染。补上这一行，才能把「压数据能省多少」从估算变成实测。

判据两条：
1. `_consume` 把**本次尝试**的 usage 归一后写进调用方给的槽（不与 sink 混用）；
2. `stream_text` 的 ok 日志真的把这两个数打出来（改回旧格式必须转红）。
"""

import json

from app.services.ai_recognizer import llm_stream


class _FakeResp:
    """最小 SSE 响应：只要 iter_lines / raise_for_status / close。"""

    def __init__(self, lines):
        self._lines = lines
        self.closed = False

    def iter_lines(self, decode_unicode=False):
        assert decode_unicode is False, '必须自己按 UTF-8 解码，见 _decode_line'
        return iter(self._lines)

    def raise_for_status(self):
        return None

    def close(self):
        self.closed = True


class _FakeLogger:
    def __init__(self):
        self.infos = []
        self.warnings = []

    def info(self, fmt, *args):
        self.infos.append((fmt, args))

    def warning(self, fmt, *args):
        self.warnings.append((fmt, args))


def _sse(lines):
    return [json.dumps(line).encode('utf-8') if not isinstance(line, (bytes, str)) else line for line in lines]


def _frame(**obj):
    return f'data: {json.dumps(obj)}'.encode('utf-8')


def test_consume_collects_this_call_usage_separately_from_sink():
    """槽与 sink 分工：sink 是本轮累计（给 trace），槽是这一次（给日志）。"""
    resp = _FakeResp(
        [
            _frame(choices=[{'delta': {'content': '你'}}]),
            _frame(
                choices=[{'delta': {'content': '好'}}],
                usage={'total_tokens': 120, 'prompt_tokens_details': {'cached_tokens': 64}},
            ),
            b'data: [DONE]',
        ]
    )
    sink = {'tokens': 999, 'cached': 1}
    usage_out = {}

    text, emitted = llm_stream._consume(
        resp,
        on_delta=None,
        should_abort=None,
        usage_sink=sink,
        usage_out=usage_out,
    )

    assert text == '你好' and emitted is True
    assert usage_out == {'tokens': 120, 'cached': 64}, '本次用量不能靠 sink 反推'
    assert sink == {'tokens': 1119, 'cached': 65}, 'sink 仍按本轮累计，两者互不覆盖'


def test_consume_accumulates_multi_frame_usage():
    """个别厂商每帧都带累计 usage：累加口径与 record 一致，不取最后一帧。"""
    resp = _FakeResp(
        [
            _frame(choices=[{'delta': {'content': 'a'}}], usage={'total_tokens': 10}),
            _frame(choices=[{'delta': {'content': 'b'}}], usage={'total_tokens': 5}),
            b'data: [DONE]',
        ]
    )
    usage_out = {}
    llm_stream._consume(resp, on_delta=None, should_abort=None, usage_sink=None, usage_out=usage_out)
    assert usage_out == {'tokens': 15, 'cached': 0}


def test_stream_text_logs_tokens_and_cached(monkeypatch):
    fake_logger = _FakeLogger()
    monkeypatch.setattr(llm_stream, 'logger', fake_logger)
    monkeypatch.setattr(llm_stream.llm, 'ARK_API_KEY', 'test-key')

    resp = _FakeResp(
        [
            _frame(choices=[{'delta': {'content': '答'}}]),
            _frame(choices=[], usage={'total_tokens': 4321, 'prompt_cache_hit_tokens': 4000}),
            b'data: [DONE]',
        ]
    )
    monkeypatch.setattr(llm_stream.requests, 'post', lambda *a, **kw: resp)

    text = llm_stream.stream_text({'model': 'm', 'messages': []}, usage_sink={})

    assert text == '答'
    assert resp.closed is True
    ok_lines = [(fmt, args) for fmt, args in fake_logger.infos if fmt.startswith('[llm.stream] ok')]
    assert ok_lines, '成功必须打一行 [llm.stream] ok'
    fmt, args = ok_lines[0]
    assert 'tokens={} cached={}' in fmt, f'日志格式缺 token 明细：{fmt}'
    # args 顺序：attempt, model, tokens, cached, elapsed
    assert args[2] == 4321 and args[3] == 4000, f'token 明细打错位置：{args}'
