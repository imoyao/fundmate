# -*- coding: utf-8 -*-
"""基金费率的**按需回填**（2026-12-25，源 #1941 体检证据卡）。

## 为什么需要它

一条费率链路要 2 个 HTTP（``pingzhongdata`` + ``jjfl_`` 费率页）才拿全，全市场 3 万只逐只抓
是不可能的（``data-strategy.md`` §4.3 第 3 条：逐只抓取类任务一律按目标池限量）。
于是从搜索框进来、既不在持仓也不在自选的基金，本地一片空白——体检「持有成本」整段
只剩「—」，用户看到的是一个**骨架**而不是证据。

本模块补的就是这一格：**打开基金详情（诊断证据卡）时，若本地费率不完整，就单只抓一次
并落库**，之后正常读。与 ``fund_scale_on_demand`` / ``fund_nav_on_demand`` 同一条
L3 按需取纪律（§4.4），不新增数据源。

## 缺口判据（唯一判据，不是「看起来旧」）

**本地费率在不在**——具体三条，任一不满足就算缺口：

1. 没有申购档（``purchase`` 空）；
2. 没有赎回阶梯（``redeem`` 空）；
3. 没有运作费用（管理 / 托管 / 销售服务任一缺）。

为什么不看「上次同步是哪天」：费率极少变（一只基金可能几年不动），拿时间当判据会
**反复打源**；而「缺档位」是确定性缺口——缺就一定该补，有就一定能算。费率真变了
由上层的全市场 job / 手动回填负责（同 ``fund_fee_sync`` 的 upsert 自愈）。

## 三条闸门（同 fund_scale_on_demand）

1. **不阻塞首屏**：判定纯内存（看本次已经读出来的 ledger），抓取与写库丢后台线程。
2. **不重复打源**：同一只基金 30 分钟内只触发一次（进程内标记 + CacheService 文件层 TTL）。
3. **全局节流 + 一键关停**：任意两次触发至少间隔 3 秒；``FUND_FEE_ON_DEMAND_ENABLED=0``
   即停（空值 / 乱值不改变默认，默认开）。

## 数据库会不会被填满

**不会**。费率是**当期快照**：每只基金 ``fee_ratios`` 只有「申购档数 + 赎回档数 + 3 条
运作费用」这么几行，重复同步是 upsert 覆盖、不是追加；没有时间序列表，也没有
「每次打开写一行」。实测 005827 写完共 9 行。
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Mapping, Optional

from loguru import logger

from app.core.cache import CacheService

#: 开关取值白名单（照 fund_scale_on_demand 体例）：空值 / 乱值都按「开启」处理
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

#: 防抖 TTL（秒）：同一只基金 30 分钟内只触发一次
_ATTEMPT_TTL_SECONDS = 30 * 60
#: 进程内标记条目上限：撑爆即整体清空（防抖本就是「尽力避免重复请求」）
_ATTEMPT_CACHE_MAX = 512
#: 全局节流：任意两次触发之间的最小间隔（秒）
_MIN_TRIGGER_INTERVAL = 3.0

_cache = CacheService(namespace='fund_fee_on_demand')

# 进程内「最近已触发」标记：fund_code -> time.monotonic()
_attempted: dict = {}
# 上一次触发的 monotonic 时刻；None = 本进程尚未触发过（不能用 0.0 当默认值）
_last_trigger_at: Optional[float] = None
_lock = threading.Lock()


def enabled() -> bool:
    """按需取费率开关：默认开启，显式置 0/false/no/off 即关停。"""
    return os.getenv('FUND_FEE_ON_DEMAND_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def reset_attempt_state() -> None:
    """清空进程内触发标记（测试与需强制重试的场景用）。"""
    global _last_trigger_at
    with _lock:
        _attempted.clear()
        _last_trigger_at = None


def needs_backfill(ledger: Mapping[str, Any]) -> bool:
    """本地费率是否不完整（**唯一判据**，见模块 docstring）。

    入参就是本次已算好的 ``fee_ledger``（``build_fee_ledger`` 的返回），不额外查库：
    申购档空 / 赎回阶梯空 / 运作费用缺任一 ⇒ 缺口。
    """
    if not isinstance(ledger, Mapping):
        return True
    if not ledger.get('purchase'):
        return True
    if not ledger.get('redeem'):
        return True
    annual = ledger.get('annual_cost')
    if not isinstance(annual, Mapping) or not annual.get('available'):
        return True
    return False


def maybe_trigger_fee_backfill(fund_code: str, ledger: Mapping[str, Any]) -> bool:
    """费率不完整时，后台单只回补该基金费率。返回**是否真的触发了**。

    触发链路：本函数只做判定与丢线程（``async_backfill.trigger_backfill('fee', code)``），
    外部 HTTP 与写库都在后台线程里完成，读请求不等待。
    """
    global _last_trigger_at

    code = (fund_code or '').strip()
    if not code or not enabled():
        return False
    if not needs_backfill(ledger):
        return False

    now = time.monotonic()
    cache_key = f'fee_backfill:{code}'
    with _lock:
        attempted_at = _attempted.get(code)
        if attempted_at is not None and (now - attempted_at) < _ATTEMPT_TTL_SECONDS:
            return False
        if _cache.get(cache_key) is not None:
            return False
        if _last_trigger_at is not None and (now - _last_trigger_at) < _MIN_TRIGGER_INTERVAL:
            return False

        _last_trigger_at = now
        if len(_attempted) >= _ATTEMPT_CACHE_MAX:
            _attempted.clear()
        _attempted[code] = now
        try:
            _cache.set(cache_key, '1', ttl=_ATTEMPT_TTL_SECONDS)
        except Exception as e:  # noqa: BLE001 - 缓存层故障不该阻断触发
            logger.warning(f'按需取费率：写防抖标记失败 fund {code}: {e}')

    try:
        from app.services.common import async_backfill

        async_backfill.trigger_backfill('fee', code)
    except Exception as e:  # noqa: BLE001 - 读路径绝不能因触发失败而报错
        logger.warning(f'按需取费率回补触发失败 fund {code}: {e}')
        return False

    logger.info(f'费率不完整，后台回补 fund {code}（申购/赎回/运作费用）')
    return True


__all__ = [
    'enabled',
    'maybe_trigger_fee_backfill',
    'needs_backfill',
    'reset_attempt_state',
]
