# -*- coding: utf-8 -*-
"""波段交易策略：在净值自身的历史分位区间里做低频高抛低吸。

规则（日频，无未来函数）
    - 用指标层 `percentile_rank` 现算当前净值在近 `lookback`（默认 120 个净值日）
      内的百分位；
    - 分位不高于 `buy_percentile`（默认 20%）→ 低位区间；
    - 分位不低于 `sell_percentile`（默认 80%）→ 高位区间；
    - 两者之间 → 持有区间。

合规与口径
    信号只陈述「净值落在历史区间的哪一段」，不构成买卖指令；
    基金日频净值含申赎费，策略刻意用 120 日低频区间而非高频波段，避免噪声触发。
"""

from __future__ import annotations

from app.services.strategy_engine.contracts import (
    BaseStrategy,
    PositionState,
    Signal,
    SignalAction,
    StrategyContext,
    StrategyFamily,
    StrategyMeta,
)
from app.services.strategy_engine.indicators import percentile_rank


class SwingTradingStrategy(BaseStrategy):
    """波段交易：净值分位触及区间两端才切换状态，中部保持持有。"""

    meta = StrategyMeta(
        code='swing_trading',
        name='波段交易',
        family=StrategyFamily.TIMING,
        required_data=frozenset({'nav'}),
        params_schema={'lookback': 120, 'buy_percentile': 20.0, 'sell_percentile': 80.0},
        summary='看净值在近 120 个净值日中的分位：低分位为低位区间，高分位为高位区间，中部持有。',
        discipline='在区间两端反向操作，中间不动。',
    )

    def warmup(self) -> int:
        return int(self.meta.params_schema.get('lookback', 120))

    def evaluate(self, ctx: StrategyContext) -> Signal:
        lookback = int(ctx.params.get('lookback', 120))
        buy_pct = float(ctx.params.get('buy_percentile', 20.0))
        sell_pct = float(ctx.params.get('sell_percentile', 80.0))
        if lookback < 2:
            raise ValueError(f'lookback({lookback}) 必须不小于 2')
        if not (0 <= buy_pct < sell_pct <= 100):
            raise ValueError(f'分位阈值非法：buy={buy_pct}, sell={sell_pct}')

        values = ctx.values
        if len(values) < lookback:
            return Signal(
                strategy_code=self.code,
                symbol=ctx.symbol,
                action=SignalAction.WATCH,
                state=PositionState.WATCHING,
                reason=f'历史样本 {len(values)} 条，不足 {lookback} 条，波段交易暂不判定',
                metrics={'sample_size': len(values), 'required': lookback},
                as_of=ctx.as_of,
            )

        pct = percentile_rank(values, lookback)
        cur = values[-1]
        if pct is None:  # 理论上不可达，兜底防未来改动
            return Signal(
                strategy_code=self.code,
                symbol=ctx.symbol,
                action=SignalAction.WATCH,
                state=PositionState.WATCHING,
                reason='净值分位无法计算，波段交易暂不判定',
                as_of=ctx.as_of,
            )

        metrics = {
            'nav': round(cur, 6),
            'percentile': round(pct, 1),
            'lookback': lookback,
            'sample_size': len(values),
        }

        if pct <= buy_pct:
            action, state = SignalAction.BUY, PositionState.TRIAL
            reason = f'净值 {cur:.4f} 处于近 {lookback} 日 {pct:.1f}% 分位，不高于 {buy_pct:g}% 低位线'
        elif pct >= sell_pct:
            action, state = SignalAction.REDUCE, PositionState.REDUCING
            reason = f'净值 {cur:.4f} 处于近 {lookback} 日 {pct:.1f}% 分位，不低于 {sell_pct:g}% 高位线'
        else:
            action, state = SignalAction.HOLD, PositionState.HOLDING
            reason = f'净值 {cur:.4f} 处于近 {lookback} 日 {pct:.1f}% 分位，位于 {buy_pct:g}%～{sell_pct:g}% 区间内'

        return Signal(
            strategy_code=self.code,
            symbol=ctx.symbol,
            action=action,
            state=state,
            reason=reason,
            metrics=metrics,
            as_of=ctx.as_of,
        )
