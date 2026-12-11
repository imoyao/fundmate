# -*- coding: utf-8 -*-
"""温度记录的日期口径（`collected_at` 是「数据日期」，不是「采集时刻」）。

单独成模块而不是塞进 `core/time_utils.py`：后者是体量冻结文件
（`scripts/guard_service_size.py`），而这套口径只服务温度计两张表的写入；
放在 thermometer 包内，读写两侧（`service.py` / `history_store.py`）都能引用，
也不污染 core。

规则本身很短：
- ``datetime`` → 取 ``.date()``
- ``date`` → 原样
- ISO 字符串（含 ``YYYY-MM-DD HH:MM:SS.ffffff``）→ 取前 10 位解析
- ``None`` / 解析不了 → 回退业务日（``today_shanghai()``）

为什么需要它：红利温度的数据日期是上游交易日（比采集日晚 1 天），
按「今天」删同日旧行会漏删、重跑撞唯一键（``uq_single_source_name_date``）；
按**本条记录自己的日期**删则对「数据日期 ≠ 采集日」的源也成立，
既有调用方（都传 as-of 当天）行为不变。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.core.time_utils import today_shanghai


def as_date(value: Any) -> date:
    """把一条记录的 ``collected_at`` 归一到 python ``date``。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        # 库内历史脏值带时间戳；不能回退到今天，否则 7 月的数据会被算到 12 月。
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
    return today_shanghai()
