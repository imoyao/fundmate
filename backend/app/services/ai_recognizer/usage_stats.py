# -*- coding: utf-8 -*-
"""上游 usage 归一化：把各家「缓存命中」字段收成一个口径。

为什么需要
----------
同一个「前缀缓存命中」概念，在不同厂商/端点下的字段名不同，且**不会同时出现**：

- 火山方舟 / OpenAI 兼容：``usage.prompt_tokens_details.cached_tokens``
- DeepSeek 原生：``usage.prompt_cache_hit_tokens``（并额外兼容上面那个字段）

不做归一化，换模型后成本就不可观测——本项目此前只取 ``total_tokens``，
把缓存字段整个丢掉了，导致「预筛是省钱还是烧钱」整整一个季度无法回归
（依据见 docs/design/agent-tool-context-budget.md §4）。

归一化后的用途：``cached_tokens > 0`` 是「前缀缓存真的命中」的唯一判据；
为 0 即说明本轮全额计费，成本模型应回退到全价。
"""

from typing import Any, Dict, Optional

from app.services.ai_recognizer.token_budget import record_tokens as _record_tokens

#: 已知的「缓存命中 token」字段路径，按优先级排列。
#: 顺序无关正确性（取值互斥），但把兼容字段放前面更稳。
_CACHED_FIELDS = ('prompt_cache_hit_tokens',)
_CACHED_DETAIL_FIELDS = ('cached_tokens',)


def cached_tokens(usage: Dict[str, Any]) -> int:
    """返回缓存命中的输入 token 数；上游未提供该字段时返回 0。

    只接受正整数：``0`` 与「字段缺失」在成本口径上等价（都是全额计费）。
    """
    if not isinstance(usage, dict):
        return 0
    details = usage.get('prompt_tokens_details') or {}
    for key in _CACHED_DETAIL_FIELDS:
        value = details.get(key) if isinstance(details, dict) else None
        if isinstance(value, int) and value > 0:
            return value
    for key in _CACHED_FIELDS:
        value = usage.get(key)
        if isinstance(value, int) and value > 0:
            return value
    return 0


def record(usage: Dict[str, Any], sink: Optional[Dict[str, int]] = None, *, charge: str = 'system') -> tuple:
    """归一化一条 usage，并同步「日额度计数」与调用方汇总；返回 ``(total, cached)``。

    收在一处是为了让**两条调用路径不会漂移**：非流式（``llm``）与流式（``llm_stream``）
    原先各自写一遍取 token / 记额度 / 累加 sink，任何一处漏改，成本口径就悄悄错一半。
    记账与归一化同为「用量统计」职责，故也放本模块。
    """
    total = int((usage or {}).get('total_tokens') or 0)
    cached = cached_tokens(usage)
    if charge == 'system':
        _record_tokens(total)
    if sink is not None:
        sink['tokens'] = sink.get('tokens', 0) + total
        sink['cached'] = sink.get('cached', 0) + cached
    return total, cached


__all__ = ['cached_tokens', 'record']
