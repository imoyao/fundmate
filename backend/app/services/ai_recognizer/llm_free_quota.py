# -*- coding: utf-8 -*-
"""免费模型（OpenRouter）每用户每日对话配额（公开门面，#3949 原子化下沉到 store）。

沿用 ``user_usage``（feature=``agent_free_model``）按 ``user_id + 日期`` 全局计数；
每日上限由 ``AGENT_FREE_DAILY_LIMIT`` 控制（默认 20 次/天），切换会话不会绕过。
"""

from app.services.ai_recognizer.llm_free_quota_store import (
    DEFAULT_FREE_DAILY_LIMIT,
    FREE_USAGE_FEATURE,
    consume_free_quota,
    daily_limit,
    free_quota_status,
    refund_free_quota,
)

__all__ = [
    'DEFAULT_FREE_DAILY_LIMIT',
    'FREE_USAGE_FEATURE',
    'consume_free_quota',
    'daily_limit',
    'free_quota_status',
    'refund_free_quota',
]
