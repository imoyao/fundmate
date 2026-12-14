# -*- coding: utf-8 -*-
"""全库 Date 列的统一写入口约束（一处注册，所有表/所有写入路径生效）。

背景（2026-12-11）：温度表的 `collected_at` 出现 `YYYY-MM-DD HH:MM:SS.ffffff`
脏值，SQLite 的 Date 列不强制类型，ORM 物化时直接抛 ValueError。上一版只在
三张温度表上逐个换 `TolerantDate`——等于把「下次别的 Date 列再被写进时间戳」
的复发权留在手里。这里改成**列类型层**的统一约束：

- 挂在 `Column.after_parent_attach`（实际事件名 `after_parent_attach`），模型
  定义期把每个原生 `Column(Date)` 换成 `TolerantDate`；DDL 仍是 DATE，无需迁移。
- 覆盖全部写入路径：ORM `add()`、Core `insert()`、`bulk_insert_mappings()` 都
  经 bind processor；`before_flush` 事件做不到这点（`services/sync/bulk_ops.py`
  有 12 处 Core insert）。读侧也一并归一，存量脏行无需逐表清理。

为什么不复用 `thermometer.record_date.as_date`：
- core 不能依赖 services（分层）；
- 它把 None / 无法解析的值回退「今天」，那是温度计「数据日期」的业务口径，
  放到全库会把 `positions.confirm_date` / `funds.end_date` 的合法 NULL 篡改掉。
这里只做**格式归一**：能解析成 ISO 日期（含时间戳前缀）就转 `date`，
None 保持 None，解析不了的原样透传（交给既有业务校验，不猜、不静默改数）。

安装点在 `app/__init__.py`，与 `install_invalidation()` 同源——早于任何模型 import。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Column, Date, event
from sqlalchemy.types import TypeDecorator


def coerce_date(value: Any) -> Any:
    """把 ISO 日期 / 时间戳字符串归一为 `date`；None 与其他类型原样返回。

    与 `as_date` 的关键差别：**不回退今天**。`None` 在全库多数 Date 列是合法
    空值（未确认日、仍在任、无固定到期日），回退业务日等于凭空造数据。
    """
    if value is None or isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
    return value


class TolerantDate(TypeDecorator):
    """Date 列：读历史时间戳字符串、写统一纯日期，DDL 保持 DATE。"""

    impl = Date
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return coerce_date(value)

    def result_processor(self, dialect, coltype):
        # 整个替换：TypeDecorator 默认会先跑 Date 的 str_to_date，那正是抛错处。
        def process(value):
            if value is None or isinstance(value, date):
                return value
            if isinstance(value, datetime):
                return value.date()
            return coerce_date(value)

        return process


_installed = False


def install_date_column_guard() -> None:
    """全局替换原生 `Column(Date)`。幂等，早于所有模型定义执行。"""
    global _installed
    if _installed:
        return

    def _swap(column: Column, parent) -> None:
        # 精确匹配原生 Date：DateTime / 已换过的 TolerantDate 都不得二次包装。
        if type(column.type) is Date:
            column.type = TolerantDate()

    event.listen(Column, 'after_parent_attach', _swap)
    _installed = True
