# -*- coding: utf-8 -*-
"""价值投资策略：用所跟踪指数的估值历史分位判断贵贱。

数据依赖
    `ctx.extra['valuation']` 由 `DataProvider.valuation_snapshot` 提供（本地库）：
        - `pe`：指数 PE（华泰 PE(TTM) 优先，否则中证官方 pe_1）
        - `pe_percentile`：近 5 年 PE 历史分位（0~100，乐咕月频基线优先）
        - `as_of`：估值日期；`index_code`：归属指数代码
    取不到估值分位的标的诚实降级为 WATCH，不拿净值冒充估值。

规则
    - 分位不高于 `buy_percentile`（默认 30%）→ 低估区间；
    - 分位不低于 `sell_percentile`（默认 70%）→ 高估区间；
    - 中间 → 持有区间。

口径边界
    当前只覆盖能通过 `channel_links` 映射到本地指数估值的标的（场内 ETF、
    场外联接基金等）；主动基金尚无跟踪指数映射与估值穿透，按缺失降级。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from app.services.strategy_engine.contracts import (
    BaseStrategy,
    PositionState,
    Signal,
    SignalAction,
    StrategyContext,
    StrategyFamily,
    StrategyMeta,
)


def _number(value: Any) -> float | None:
    """真数字（排除 bool / 字符串），脏值返回 None。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


class ValueInvestingStrategy(BaseStrategy):
    """价值投资：低估区间布局、高估区间退出、中间持有。"""

    meta = StrategyMeta(
        code='value_investing',
        name='价值投资',
        family=StrategyFamily.VALUATION,
        required_data=frozenset({'valuation'}),
        params_schema={'buy_percentile': 30.0, 'sell_percentile': 70.0},
        summary='用所跟踪指数的 PE 历史分位：低分位为低估区间，高分位为高估区间，中间持有。',
        discipline='低估时逐步布局，高估时逐步退出。',
    )

    def warmup(self) -> int:
        return 0

    def evaluate(self, ctx: StrategyContext) -> Signal:
        buy_pct = float(ctx.params.get('buy_percentile', 30.0))
        sell_pct = float(ctx.params.get('sell_percentile', 70.0))
        if not (0 <= buy_pct < sell_pct <= 100):
            raise ValueError(f'分位阈值非法：buy={buy_pct}, sell={sell_pct}')

        valuation = ctx.extra.get('valuation') if isinstance(ctx.extra, Mapping) else None
        if not isinstance(valuation, Mapping):
            return Signal(
                strategy_code=self.code,
                symbol=ctx.symbol,
                action=SignalAction.WATCH,
                state=PositionState.WATCHING,
                reason='暂无对应指数估值数据，价值投资暂不判定',
                metrics={},
                as_of=ctx.as_of,
            )

        pct = _number(valuation.get('pe_percentile'))
        if pct is None:
            return Signal(
                strategy_code=self.code,
                symbol=ctx.symbol,
                action=SignalAction.WATCH,
                state=PositionState.WATCHING,
                reason='对应指数缺少可用估值分位，价值投资暂不判定',
                metrics={},
                as_of=ctx.as_of,
            )

        pe = _number(valuation.get('pe'))
        raw_as_of = valuation.get('as_of')
        as_of = raw_as_of if isinstance(raw_as_of, date) else ctx.as_of
        metrics = {'pe_percentile': round(pct, 1)}
        if pe is not None:
            metrics['pe'] = round(pe, 2)
        if valuation.get('index_code'):
            metrics['index_code'] = str(valuation['index_code'])

        pe_text = f'PE {pe:.2f}、' if pe is not None else ''
        if pct <= buy_pct:
            action, state = SignalAction.BUY, PositionState.TRIAL
            reason = f'指数{pe_text}估值分位 {pct:.1f}%，不高于 {buy_pct:g}% 低估线'
        elif pct >= sell_pct:
            action, state = SignalAction.REDUCE, PositionState.REDUCING
            reason = f'指数{pe_text}估值分位 {pct:.1f}%，不低于 {sell_pct:g}% 高估线'
        else:
            action, state = SignalAction.HOLD, PositionState.HOLDING
            reason = f'指数{pe_text}估值分位 {pct:.1f}%，位于 {buy_pct:g}%～{sell_pct:g}% 区间内'

        return Signal(
            strategy_code=self.code,
            symbol=ctx.symbol,
            action=action,
            state=state,
            reason=reason,
            metrics=metrics,
            as_of=as_of,
        )
