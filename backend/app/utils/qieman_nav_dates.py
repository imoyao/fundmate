# -*- coding: utf-8 -*-
"""且慢净值序列日期归一化（V2 返回毫秒时间戳，旧版返回日期字符串）。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def normalize_portfolio_nav_date(raw: Any) -> str:
    """毫秒 / 秒时间戳或 ``YYYY-MM-DD`` 字符串 → ``YYYY-MM-DD``；不可解析返回空串。"""
    if raw is None or isinstance(raw, bool):
        return ''
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        text = str(raw).strip()
        if not text:
            return ''
        if text.isdigit() and len(text) in (10, 13):
            value = float(int(text))
        else:
            return text
    seconds = value / 1000 if abs(value) >= 1e11 else value
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return ''
