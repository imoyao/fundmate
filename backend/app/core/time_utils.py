# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/30 17:05
# File : time_utils.py
# -*- coding: utf-8 -*-
"""统一的时间工具，所有时间相关操作必须从此模块获取当前时间"""

from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo('Asia/Shanghai')


def now_shanghai() -> datetime:
    """返回当前上海时区的 datetime 对象"""
    return datetime.now(SHANGHAI_TZ)


def as_shanghai(dt: Optional[datetime]) -> Optional[datetime]:
    """把 datetime 归一为**东八区 aware**，用于跨来源的时间比较（#1793）。

    为什么需要：SQLite 的 DateTime 列不保留时区偏移——写入时是 aware（如
    `job.snapshot_time = now_shanghai()`），读回来却是 naive 的东八区墙钟时间。
    两侧直接相减会抛 `TypeError: can't subtract offset-naive and offset-aware
    datetimes`，且该错误只在「读 DB 的值再与 now_shanghai() 比较」时出现，
    典型的隐藏缺陷（health 端点的调度健康判定即因此 500）。

    口径（务必与本项目既有约定一致，勿改成 UTC 假设）：
    - naive：按**东八区墙钟时间**补齐 tzinfo；
    - aware：统一 `astimezone` 到 Asia/Shanghai；
    - None：原样返回，便于调用方链式判空。
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=SHANGHAI_TZ)
    return dt.astimezone(SHANGHAI_TZ)


def today_shanghai() -> date:
    """返回当前上海时区的 date 对象"""
    return now_shanghai().date()


def latest_weekday(today: Optional[date] = None) -> date:
    """最近的**工作日**：今天是周一~周五就返回今天，否则返回上一个周五。

    用途只限于「判断上游日线数据是否新鲜」这类**宽松**场景：节假日无法由日历判断，
    调用方一律再叠一层「今天 - 3 天」兜底放宽（长假/停牌都能过）。

    ⚠️ 这是**近似交易日**，不是交易日历。要精确交易日请用 `app.core.trading_calendar`
    那一套；本函数名里刻意不带 trading，免得被当成权威日历引用。

    为什么要有这一份：`thermometer/industry_crowding` 与 `thermometer/wind_turnover`
    各写过一遍同算法，而且都用**进程本地 `date.today()`**——服务器跑 UTC 时，北京
    时间 08:00 前它算出的「今天」还是昨天，缓存新鲜度会莫名判成过期。统一取东八区
    业务日（与 `today_shanghai()` 同源）。
    """
    base = today if today is not None else today_shanghai()
    if base.weekday() < 5:
        return base
    return base - timedelta(days=base.weekday() - 4)
