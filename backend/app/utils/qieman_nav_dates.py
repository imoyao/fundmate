# -*- coding: utf-8 -*-
"""且慢净值序列日期归一化（V2 返回毫秒时间戳，旧版返回日期字符串）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

#: 且慢是境内平台，V2 的 epoch 是**交易日北京午夜**（实证 2026-12-10：ZH013136 首行
#: 1484841600000 = 2017-01-20 00:00 CST，与旧字符串接口首行 2017-01-20 / nav=1 精确对齐；
#: 尾部 11-16 / 11-17 净值逐位一致）。按 UTC 转换会把每个日期倒退一天。
_CST = timezone(timedelta(hours=8))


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
        return datetime.fromtimestamp(seconds, tz=_CST).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return ''
