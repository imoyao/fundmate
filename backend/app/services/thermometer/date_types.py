# -*- coding: utf-8 -*-
"""温度表「数据日期」列的宽容 Date 类型。

背景（2026-12-11 用户日志）：`market_single_values` / `market_composites` 里
各有若干 2026-07 的历史行，`collected_at` 存成了 `YYYY-MM-DD HH:MM:SS.ffffff`
字符串。SQLite 的 Date 列不强制类型，SQLAlchemy 原生 Date 结果处理器直接
`date.fromisoformat(value)`，撞上这种值就抛 ValueError，整个
`/api/temperature/history` 变 500。

`composite_history._normalize_day` 虽已处理过字符串，但它在 ORM 物化**之后**
才跑，救不了场。故把兼容下沉到列类型：所有读这条列的查询统一拿到 `date`，
所有经 ORM 写这条列的值统一归一为 `date`。DDL 仍是 DATE，无需迁移。

复用 `record_date.as_date` 这一份口径，别再抄第三份日期解析。
"""

from datetime import date, datetime

from sqlalchemy import Date
from sqlalchemy.types import TypeDecorator

from app.services.thermometer.record_date import as_date


class TolerantDate(TypeDecorator):
    """能读历史 timestamp 字符串的 Date 列（写入仍归一为 date）。"""

    impl = Date
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return as_date(value)

    def result_processor(self, dialect, coltype):
        # 必须整个替换 impl 的处理器：TypeDecorator 默认会先让 Date 的
        # str_to_date 跑一遍，那正是抛 ValueError 的地方。
        def process(value):
            if value is None or isinstance(value, date):
                return value
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, str):
                return as_date(value)
            return value

        return process
