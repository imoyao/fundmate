# -*- coding: utf-8 -*-
"""基金季频规模史的**按需回填**（源 CNB #1941 用户「覆盖面可以按你的推荐进行扩大」）。

## 为什么需要它

`fund_scale_history`（季频总份额 / 期末净资产）此前**只能靠人工跑脚本**
`scripts/backfill_fund_scale_history.py`，目标池 = 持仓 ∪ 自选。于是：

- RF2「规模暴增」在绝大多数基金上恒为 `unavailable`（不足 5 期）——
  **不是没有数据源，是没人去抓**（同 #2120 P0-2 冷集净值那条的形态）；
- 用户「看榜单点进去」的基金不在持仓 ∪ 自选里，永远拿不到规模史。

本模块补的就是这一格：**打开基金详情（诊断证据卡）时，若本地规模史不足 5 期，
就单只抓一次 F10 `gmbd` 并把全史落库**，之后正常读。抓的是同一份公开源
（`em_f10_scale.fetch_scale_history`，一次请求给全史），不新增数据源。

## 为什么按需而不是扩全量目标池

`data-strategy.md` §4.3 第 3 条：逐只抓取类任务**一律按目标池限量**。全库 3 万只
逐只打 = 3 万次请求 / 数小时，且 99% 用户看不到（#1403 限流炸弹的原始形态）。
这里的触发点只有**用户真的打开了那只基金**，天然是「用户触达范围」——
与 `fund_nav_on_demand` / `fund_profile_on_demand` 同一条纪律（§4.4 L3 按需取）。

## 三条闸门（每条都有代价，不是口号）

1. **不阻塞首屏**：判定是纯内存的（**期数够不够**），抓取与写库都丢进后台线程。
2. **不重复打源**：同一只基金 30 分钟内只触发一次（进程内标记 + `CacheService`
   文件层 TTL，后者跨进程 / 跨重启生效）——否则用户每次刷新都打一次上游。
3. **全局节流 + 一键关停**：任意两次触发至少间隔 3 秒（防「遍历全市场」把源打爆）；
   `FUND_SCALE_ON_DEMAND_ENABLED=0/false/no/off` 即停（空值 / 乱值不改变默认，默认开）。

## 为什么判据是「期数」而不是「最新报告期」

规模史是**季频**数据、一年只变 4 次。「最新一期是哪天」无法区分「数据是新的、
只是本季还没披露」与「根本没抓过」——实测后者占绝大多数（库里 237 只 / 全库 3 万）。
期数则是一个**确定的缺口判据**：不足 5 期 ⇒ RF2 算不出来 ⇒ 值得补这一次。

## 与「每日调度」的分工（两件事，别互相替代）

- **本模块**：用户打开哪只补哪只（按需、单只、首访）；
- **`fund_scale_history` 季频 job**（见 `sync/jobs/fund_scale_history_job.py`）：
  每季度把持仓 ∪ 自选的规模史刷一遍（覆盖「用户可能看、但还没打开」的那批）。

两者都幂等，重复跑无副作用。
"""

from __future__ import annotations

import os
import threading
import time
from typing import Optional

from loguru import logger

from app.core.cache import CacheService

#: 开关取值白名单（照 fund_nav_on_demand 体例）：空值 / 乱值都按「开启」处理
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

#: RF2 判据需要的**最小期数**：最新一期 + 4 期前（与 scale_surge.build_scale_surge 同）。
#: 少于它就一定算不出规模暴增 —— 这是"该补"的**唯一判据**（不是"数据看起来旧"）。
MIN_PERIODS = 5

#: 防抖 TTL（秒）：同一只基金 30 分钟内只触发一次。取舍同 fund_nav_on_demand。
_ATTEMPT_TTL_SECONDS = 30 * 60
#: 进程内标记条目上限：撑爆即整体清空（防抖本就是「尽力避免重复请求」）。
_ATTEMPT_CACHE_MAX = 512
#: 全局节流：任意两次触发之间的最小间隔（秒）。
_MIN_TRIGGER_INTERVAL = 3.0

_cache = CacheService(namespace='fund_scale_on_demand')

# 进程内「最近已触发」标记：fund_code -> time.monotonic()
# ⚠️ 未记录用 `.get()` 返回的 **None** 表示，**不能拿 0.0 当默认值**（的坑见
# fund_nav_on_demand：monotonic 是进程启动后秒数，启动初期小于 TTL 会被算成「命中」）。
_attempted: dict = {}
# 上一次触发的 monotonic 时刻；None = 本进程尚未触发过（同上，不用 0.0）
_last_trigger_at: Optional[float] = None
_lock = threading.Lock()


def enabled() -> bool:
    """按需取规模史开关：默认开启，显式置 0/false/no/off 即关停。"""
    return os.getenv('FUND_SCALE_ON_DEMAND_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def reset_attempt_state() -> None:
    """清空进程内触发标记（测试与需强制重试的场景用）。"""
    global _last_trigger_at
    with _lock:
        _attempted.clear()
        _last_trigger_at = None


def needs_backfill(period_count: int) -> bool:
    """本地规模史期数是否不足以判定 RF2（**唯一判据**，见模块 docstring）。

    `period_count` 是 `load_scale_history` 返回的期数——不是「有没有数据」，
    而是「够不够算出一个 4 期对比」。恰好 5 期就够（最新 + 4 期前）。
    """
    return period_count < MIN_PERIODS


def maybe_trigger_scale_backfill(fund_code: str, period_count: int) -> bool:
    """规模史不足时，后台单只回补该基金的全史规模。返回**是否真的触发了**。

    触发链路：本函数只做判定与丢线程（`async_backfill.trigger_backfill('scale', code)`），
    外部 HTTP 与写库都在后台线程里完成，读请求不等待。

    被关停 / 已防抖 / 被节流 / 期数本来就够时一律返回 ``False``（静默，不抛错）。
    """
    global _last_trigger_at

    code = (fund_code or '').strip()
    if not code or not enabled():
        return False
    if not needs_backfill(period_count):
        return False

    now = time.monotonic()
    cache_key = f'scale_backfill:{code}'
    with _lock:
        attempted_at = _attempted.get(code)
        if attempted_at is not None and (now - attempted_at) < _ATTEMPT_TTL_SECONDS:
            return False
        # 跨进程 / 跨重启：文件层 TTL 标记（进程重启后仍能挡住重复请求）
        if _cache.get(cache_key) is not None:
            return False
        # 全局节流：不按 code 区分，防「遍历全市场」把外部源打爆
        if _last_trigger_at is not None and (now - _last_trigger_at) < _MIN_TRIGGER_INTERVAL:
            return False

        _last_trigger_at = now
        if len(_attempted) >= _ATTEMPT_CACHE_MAX:
            _attempted.clear()
        _attempted[code] = now
        try:
            _cache.set(cache_key, '1', ttl=_ATTEMPT_TTL_SECONDS)
        except Exception as e:  # noqa: BLE001 - 缓存层故障不该阻断触发
            logger.warning(f'按需取规模史：写防抖标记失败 fund {code}: {e}')

    try:
        from app.services.common import async_backfill

        async_backfill.trigger_backfill('scale', code)
    except Exception as e:  # noqa: BLE001 - 读路径绝不能因触发失败而报错
        logger.warning(f'按需取规模史回补触发失败 fund {code}: {e}')
        return False

    logger.info(f'规模史不足（{period_count} 期 < {MIN_PERIODS}），后台回补 fund {code} 全史')
    return True


__all__ = [
    'MIN_PERIODS',
    'enabled',
    'maybe_trigger_scale_backfill',
    'needs_backfill',
    'reset_attempt_state',
]
