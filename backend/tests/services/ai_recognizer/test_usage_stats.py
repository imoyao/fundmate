# -*- coding: utf-8 -*-
"""``usage_stats`` 回归网：缓存字段归一化 + 共用记账入口。

判据是**上游给了命中数就要读出来，没给就必须是 0**。
写成 0 会让成本模型高估（以为全额计费），读错字段会让它低估——
两个方向都会让「预筛赚不赚」这个问题失去答案。
``record`` 另钉一条：流式与非流式共用它，sink 必须累加（覆盖会让成本只记最后一次）。
"""

import pytest

from app.services.ai_recognizer import usage_stats
from app.services.ai_recognizer.usage_stats import cached_tokens


def test_reads_openai_compatible_field():
    """方舟 / OpenAI 兼容端点：prompt_tokens_details.cached_tokens。"""
    assert cached_tokens({'prompt_tokens_details': {'cached_tokens': 4480}}) == 4480


def test_reads_deepseek_native_field():
    """DeepSeek 原生：prompt_cache_hit_tokens（无 prompt_tokens_details 时）。"""
    assert cached_tokens({'prompt_cache_hit_tokens': 2048, 'prompt_cache_miss_tokens': 193}) == 2048


def test_prefers_detail_field_when_both_present():
    """DeepSeek 同时返回两种字段，取到任一个即可——不能相加（会翻倍）。"""
    usage = {'prompt_tokens_details': {'cached_tokens': 768}, 'prompt_cache_hit_tokens': 768}

    assert cached_tokens(usage) == 768


@pytest.mark.parametrize(
    'usage',
    [
        {},
        {'prompt_tokens': 100, 'total_tokens': 120},
        {'prompt_tokens_details': {'cached_tokens': 0}},
        {'prompt_cache_hit_tokens': 0},
        {'prompt_tokens_details': None},
        {'prompt_tokens_details': {'cached_tokens': 'abc'}},
        {'prompt_cache_hit_tokens': None},
        None,
        'not-a-dict',
    ],
)
def test_missing_or_invalid_means_zero(usage):
    """缺失 / 零 / 类型错误一律归 0：宁可少报收益，不可虚报。"""
    assert cached_tokens(usage) == 0


def test_record_returns_total_and_cached(monkeypatch):
    """``record`` 是流式 / 非流式**共用**的记账入口：返回值与 sink 必须一致。"""
    recorded = []
    monkeypatch.setattr(usage_stats, '_record_tokens', recorded.append)

    sink = {}
    total, cached = usage_stats.record(
        {'total_tokens': 1200, 'prompt_tokens_details': {'cached_tokens': 1024}}, sink
    )

    assert (total, cached) == (1200, 1024)
    assert recorded == [1200], '日额度计数必须收到 total_tokens'
    assert sink == {'tokens': 1200, 'cached': 1024}


def test_record_accumulates_into_shared_sink(monkeypatch):
    """一轮多调用共用一个 sink：必须累加，不能覆盖（否则成本只记最后一次）。"""
    monkeypatch.setattr(usage_stats, '_record_tokens', lambda tokens: None)

    sink = {'tokens': 500, 'cached': 400}
    usage_stats.record({'total_tokens': 200, 'prompt_cache_hit_tokens': 128}, sink)

    assert sink == {'tokens': 700, 'cached': 528}


def test_record_tolerates_missing_usage(monkeypatch):
    """上游没给 usage（如部分网关）：记 0，不能让整轮调用抛错。"""
    monkeypatch.setattr(usage_stats, '_record_tokens', lambda tokens: None)

    sink = {}
    assert usage_stats.record({}, sink) == (0, 0)
    assert sink == {'tokens': 0, 'cached': 0}
