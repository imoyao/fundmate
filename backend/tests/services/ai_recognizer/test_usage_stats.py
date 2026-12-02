# -*- coding: utf-8 -*-
"""``usage_stats.cached_tokens`` 回归网。

判据只有一条：**上游给了命中数就要读出来，没给就必须是 0**。
写成 0 会让成本模型高估（以为全额计费），读错字段会让它低估——
两个方向都会让「预筛赚不赚」这个问题失去答案。
"""

import pytest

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
