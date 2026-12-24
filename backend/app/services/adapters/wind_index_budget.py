# -*- coding: utf-8 -*-
"""万得指数日线取数的 QPS 节流与额度熔断（#4000 成本红线）。

## 为什么需要这一层

``index_kline`` 是**按次计费**的便宜接口（实测约 0.6 积分/次），但 2026-12-23
21:26 连发 11 只仍被上游 QPS 拒绝；同日 EDB 按量接口又打穿账户余额。
收费账号下「余额不足后继续逐只发请求」只会拿回同样的报错，且可能放大限流惩罚。

本模块只管节奏与熔断，不改 ``wind_index`` 的取数/解析语义：

- 相邻两次调用至少间隔 ``MIN_INTERVAL_SECONDS``，把 11 只连发压到上游 QPS 之下；
- 上游报「账户积分余额不足」进 6 小时冷却，报「QPS / 超过限制」进 90 秒冷却；
- 冷却期内 ``fetch_index_daily_many`` 跳过剩余代码，记入 ``errors`` 而不发请求。
"""

import time
from typing import Any, Callable, Dict, Iterable, Optional

#: 相邻两次调用的最小间隔（秒）：≈0.8 QPS，避开上游套餐 QPS 上限
MIN_INTERVAL_SECONDS = 1.2
#: 额度不足冷却（秒）：覆盖当日剩余批次，次日额度恢复后自然解除
_QUOTA_COOLDOWN_SECONDS = 6 * 3600
#: QPS 超限冷却（秒）：给上游限流窗口留出恢复时间
_QPS_COOLDOWN_SECONDS = 90

_QUOTA_MARKERS = ('账户积分余额不足', '积分余额不足', '余额不足')
_QPS_MARKERS = ('QPS', '超过限制', '频率')

_until = 0.0
_reason = ''
_last_call = 0.0


def wait_turn(*, sleep=None, now: float | None = None) -> None:
    """节流：距上次调用不足最小间隔时先等待，再刷新调用时刻。

    ``sleep`` 与 ``now`` 仅用于单测注入，避免用例真的 sleep。
    """
    global _last_call
    current = now if now is not None else time.time()
    delay = MIN_INTERVAL_SECONDS - (current - _last_call) if _last_call else 0.0
    if delay > 0:
        (sleep or time.sleep)(delay)
        current += delay
    _last_call = current


def note_error(exc: BaseException, *, now: float | None = None) -> bool:
    """上游异常含额度 / 频率特征时进入冷却；返回是否触发熔断。"""
    global _until, _reason
    text = str(exc)
    if any(m in text for m in _QUOTA_MARKERS):
        seconds, reason = _QUOTA_COOLDOWN_SECONDS, '账户积分余额不足'
    elif any(m in text for m in _QPS_MARKERS):
        seconds, reason = _QPS_COOLDOWN_SECONDS, 'QPS 超限'
    else:
        return False
    _until = (now if now is not None else time.time()) + seconds
    _reason = reason
    return True


def in_cooldown(*, now: float | None = None) -> bool:
    """冷却期内为真；调用方应跳过后续请求，记入 errors。"""
    return (now if now is not None else time.time()) < _until


def cooldown_reason() -> str:
    """当前熔断原因（供 errors 文案与日志使用）。"""
    return _reason


def reset() -> None:
    """清零节流与冷却状态（单测隔离用）。"""
    global _until, _reason, _last_call
    _until = 0.0
    _reason = ''
    _last_call = 0.0


def run_with_budget(
    codes: Iterable[str],
    call_one: Callable[[str], Any],
    *,
    logger: Optional[Any] = None,
) -> Dict[str, Any]:
    """按节流与熔断节奏逐只调用，单只失败记入 ``errors`` 不拖垮整批。"""
    rows: Dict[str, Any] = {}
    errors: Dict[str, str] = {}
    for code in codes:
        if in_cooldown():
            errors[code] = f'额度/频率熔断中：{cooldown_reason()}'
            continue
        wait_turn()
        try:
            rows[code] = call_one(code)
        except Exception as e:  # noqa: BLE001 - 单只失败记入 errors，不拖垮整批
            note_error(e)
            errors[code] = f'{type(e).__name__}: {e}'
            if logger is not None:
                logger.warning(f'Wind 指数日线 {code} 取数失败: {e}')
            continue
    return {'rows': rows, 'errors': errors}


__all__ = [
    'MIN_INTERVAL_SECONDS',
    'cooldown_reason',
    'in_cooldown',
    'note_error',
    'reset',
    'run_with_budget',
    'wait_turn',
]
