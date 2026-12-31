# -*- coding: utf-8 -*-
"""详情页冷基金「准备中」判定与按需回补统一入口（#4313）。

## 为什么需要它

详情页两个端点（``fund-profile`` / ``fund-performance``）对冷基金（不在持仓 ∪
自选池）的净值缺失早有诚实降级：字段照返、缺的显「—」。底层也早有两层回补——
#2120 的 ``maybe_trigger_nav_backfill``（净值全历史后台回补，触发即返回 True 但
返回值一直无人消费）与 #167 的风险指标现算回退——但用户首访看到的全是「—」，
不知道稍后会自动出数，体验上等于「数据没了」。

本模块把「触发」的返回值变成**给前端的「准备中」信号**，并统一两条回补通道：

- 优先走 ``fund_metrics_on_demand.ensure_fund_metrics``（#4308）：净值全历史 +
  风险快照一次到位，**浏览详情页顺带焐热对比页与同类分位**（两入口不必各自冷启动）；
- #4308 未合并（``ImportError``）时回退 #2120 单净值路径——本卡先合入零行为
  变化，#4308 合并后自动升级，无需再改这里。

## 语义契约（前端轮询依赖它收敛）

返回 ``True`` = 「准备中」：本端点所需的净值数据还没到、且上游**未被负缓存判死**
（负缓存 = 上游确认没有这只基金的数据，属「确实没有」，不该让前端空轮询）。
返回 ``False`` = 数据已就绪 / 确实没有 / 通道关停。

关键点：True **不要求**「本轮刚派发」——回补在途（in-flight）时后续请求也返回
True，否则前端轮询在第二次请求就被掐断、数据到了也刷不出来。重复派发由各触发
器自己的 in-flight 去重与防抖兜底，这里 fire-and-forget 即可。

## 边界

- 两路**互斥**：走 #4308 就不再调 #2120 触发器，绝不双触发把外部源打两遍。
- 各触发器的防抖（30 分钟 TTL）/ 全局节流 / 一键关停原样生效，本模块不复制
  状态机——两处并发状态必然漂移（#4310 同一教训：状态机只有一份）。
- 只读工具路径（``allow_backfill=False``）由调用方 gate，本模块不感知。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional, Sequence, Tuple

from loguru import logger


def _prepare_4308(code: str, db: Any) -> Optional[bool]:
    """#4308 路径的公共判定。

    Returns:
        ``None`` = #4308 未落地（ImportError，调用方走回退路径）；
        ``False`` = 关停 / 负缓存 / 判定异常（「确实没有」或不可用）；
        ``True`` = 数据「准备中」（已 fire-and-forget 派发，重复派发由闸门去重）。
    """
    try:
        from app.services.fund.fund_metrics_on_demand import (  # noqa: PLC0415
            _is_negative,
            enabled,
            ensure_fund_metrics,
        )
    except ImportError:
        return None
    except Exception as e:  # noqa: BLE001 - 判定失败不影响详情页主流程
        logger.warning(f'详情页按需回补判定失败 {code}: {e}')
        return False
    try:
        if not enabled() or _is_negative(code):
            return False
        ensure_fund_metrics(db, code)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(f'详情页按需回补派发失败 {code}: {e}')
        return False


def perf_backfill_pending(
    db: Any,
    fund_code: str,
    *,
    points: Sequence[Tuple[date, float]],
    window_start: date,
) -> bool:
    """业绩端点（``fund-performance``）的「准备中」判定。

    序列盖不住最长档位窗口（``needs_long_history`` 口径：序列为空或首点晚于窗口
    起点 + 节假日容差）且上游未判死 ⇒ ``True``。窗口已盖住 = 数据就绪，恒 ``False``。
    """
    code = (fund_code or '').strip()
    if not code:
        return False
    from app.services.fund.fund_nav_on_demand import needs_long_history  # noqa: PLC0415

    prepped = _prepare_4308(code, db)
    if prepped is not None:
        # 4308 路径：负缓存判死 / 关停 ⇒ False；数据没到 ⇒ 准备中（派发已在 _prepare 里）
        if not prepped:
            return False
        try:
            return bool(needs_long_history(points, window_start))
        except Exception:  # noqa: BLE001
            return True
    # 回退路径（#4308 未合并）：沿用 #2120 触发器的原始判定、防抖与节流
    from app.services.fund.fund_nav_on_demand import maybe_trigger_nav_backfill  # noqa: PLC0415

    return bool(maybe_trigger_nav_backfill(fund_code, points, window_start))


def profile_backfill_pending(db: Any, fund_code: str, *, navs_missing: bool) -> bool:
    """资料端点（``fund-profile``）的「准备中」判定。

    ``navs_missing`` = 最近两日单位净值都拿不到（冷基金常态）。回退路径（#4308
    未合并）下 profile 场景没有序列与窗口可判，保持诚实「—」、不派发不报准备中。
    """
    code = (fund_code or '').strip()
    if not code or not navs_missing:
        return False
    return bool(_prepare_4308(code, db))


__all__ = ['perf_backfill_pending', 'profile_backfill_pending']
