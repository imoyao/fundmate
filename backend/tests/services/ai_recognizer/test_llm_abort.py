# -*- coding: utf-8 -*-
"""call_llm 的取消感知（#1714 P1：重试窗口也是取消窗口）.

为什么单独一个文件：这两条判据盯的是**钱**——取消之后若还发一次请求，那一次
是真金白银的；而它们不碰 agent_loop 的任何编排逻辑，单独成文件更好读。

覆盖：
1. 取消信号在**发起请求前**已置位 → 一次请求都不发（不该烧任何 token）；
2. 可重试失败后的**退避等待中**收到取消 → 不睡满、不发第二次请求。
"""

import time

import pytest
import requests

from app.services.ai_recognizer import llm as llm_module


def _content() -> list:
    return [{'type': 'text', 'text': '占位'}]


def test_call_llm_aborts_before_sending(monkeypatch):
    """取消已置位：请求一次都不该发出去。"""

    def boom(*args, **kwargs):
        raise AssertionError('取消后不得再发请求')

    monkeypatch.setattr(llm_module.requests, 'post', boom)
    monkeypatch.setattr(llm_module, 'ARK_API_KEY', 'test-key')
    with pytest.raises(llm_module.LLMAborted):
        llm_module.call_llm(
            content=_content(),
            system_prompt='占位',
            should_abort=lambda: True,
        )


def test_call_llm_abort_during_backoff_skips_retry(monkeypatch):
    """可重试失败后的退避期间收到取消：不再发第二次请求（那一次是白烧的钱）。"""
    calls: list = []

    def fake_post(*args, **kwargs):
        calls.append(1)
        raise requests.Timeout('上游超时')

    monkeypatch.setattr(llm_module.requests, 'post', fake_post)
    monkeypatch.setattr(llm_module, 'ARK_API_KEY', 'test-key')
    monkeypatch.setattr(llm_module, 'ARK_RETRIES', 1)
    # 退避拉到 30s：若等待不可中断，这条用例要跑 30s 才会返回（跑得慢就是没生效）
    monkeypatch.setattr(llm_module.retry_policy, 'backoff_seconds', lambda attempt, resp=None: 30.0)

    checks = {'n': 0}

    def should_abort() -> bool:
        checks['n'] += 1
        return checks['n'] > 1  # 第一次（发请求前）放行，退避中的那次拦下

    started = time.monotonic()
    with pytest.raises(llm_module.LLMAborted):
        llm_module.call_llm(
            content=_content(),
            system_prompt='占位',
            should_abort=should_abort,
        )
    elapsed = time.monotonic() - started
    assert len(calls) == 1  # 只发了第一次；第二次被取消拦在发请求之前
    # 关键判据：**不必等满退避**。退避是 30s，若等待不可中断（time.sleep(delay)），
    # 这条要跑满 30s 才返回——用户点了停止还得干等半分钟，取消等于没生效。
    assert elapsed < 5.0, f'退避未被打断，耗时 {elapsed:.1f}s'


def test_call_llm_without_should_abort_keeps_old_behaviour(monkeypatch):
    """没传取消谓词时行为不变（OCR / 识别链路不受影响）。"""
    calls: list = []

    class FakeResp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {'usage': {'total_tokens': 7}, 'choices': [{'message': {'content': '好'}}]}

    def fake_post(*args, **kwargs):
        calls.append(1)
        return FakeResp()

    monkeypatch.setattr(llm_module.requests, 'post', fake_post)
    monkeypatch.setattr(llm_module, 'ARK_API_KEY', 'test-key')
    out = llm_module.call_llm(content=_content(), system_prompt='占位')
    assert out == '好'
    assert len(calls) == 1
