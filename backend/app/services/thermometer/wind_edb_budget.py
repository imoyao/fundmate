# -*- coding: utf-8 -*-
"""Wind EDB 按需窗口与额度熔断（#4000 后续，成本红线）。

## 为什么不能首次全历史拉

``economic_query_indicator_series`` 按返回量计费：单次约 1200 点封顶 ⇒ 60~122 积分。
换手率分位只需要 ``_MIN_HISTORY=200`` 个交易日，首次从 2010-06 拉满 16 年
（每行业 3 段、31 行业约 93 次）换不来任何展示价值。首次只取最近
``INITIAL_LOOKBACK_DAYS`` 自然日（≈250+ 交易日，留足 200 天下限余量），
之后由 CSV 增量逐日推进——按每天 100~200 积分预算即可渐进建满 31 行业。

## 为什么熔断放在取数层

31 行业循环在 ``industry_crowding._sw_share_records``（冻结文件），一旦上游回
「账户积分余额不足」或 QPS 超限，继续逐行业发请求只是拿 26 条同样的报错。
本模块记住冷却截止时刻，``wind_turnover_hist`` 在冷却期内直接回本地缓存、
**零上游请求**，既不改冻结文件，也不破坏「上游失败回缓存、不抛异常」的契约。
"""

import time
from datetime import date, timedelta

#: 首次回看窗口（自然日）：≈ 250+ 交易日，满足 200 天下限且单次远低于 1200 点封顶
INITIAL_LOOKBACK_DAYS = 400
#: 冷却时长（秒）：覆盖当日剩余批次，避免同一轮 / 紧邻调度反复撞限
_COOLDOWN_SECONDS = 6 * 3600
#: 上游明确表示额度 / 频率不足的报文特征（不猜，其余故障不触发熔断）
_QUOTA_MARKERS = ('账户积分余额不足', 'QPS', '超过限制')

_until = 0.0


def initial_begin(today: date | None = None) -> date:
    """首次取数的起点（含）；``today`` 仅用于单测注入。"""
    return (today or date.today()) - timedelta(days=INITIAL_LOOKBACK_DAYS - 1)


def note_error(exc: BaseException, *, now: float | None = None) -> bool:
    """上游异常含额度 / 频率不足特征时进入冷却；返回是否触发。"""
    text = str(exc)
    if not any(marker in text for marker in _QUOTA_MARKERS):
        return False
    global _until
    _until = (now if now is not None else time.time()) + _COOLDOWN_SECONDS
    return True


def in_cooldown(*, now: float | None = None) -> bool:
    """冷却期内为真；调用方应只回本地缓存，不发上游请求。"""
    return (now if now is not None else time.time()) < _until


def reset() -> None:
    """清零冷却状态（单测隔离用）。"""
    global _until
    _until = 0.0


__all__ = ['INITIAL_LOOKBACK_DAYS', 'in_cooldown', 'initial_begin', 'note_error', 'reset']
