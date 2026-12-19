# -*- coding: utf-8 -*-
"""长期持有策略：以一年期回撤检查线守住长期持有纪律。

规则（日频，无未来函数）
    - 取最近 `window`（默认 250 个净值日）的净值区间高点；
    - 当前净值距区间高点回撤未达 `check_drawdown_pct`（默认 30%）→ 持有区间；
    - 回撤达到检查线 → 进入检查区间，提示按规则复核，不预判顶底。

为什么用回撤而不是均线
    长期持有的核心纪律是「不因短期波动改变结论」。双均线会在大幅震荡里反复
    触发信号，把长期持有者变成趋势交易者；回撤检查线只在大幅回撤时把状态从
    「持有」切到「检查」，一年通常不触发，符合低频、克制的口径。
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


class LongTermHoldStrategy(BaseStrategy):
    """长期持有：不择时买入，只在深度回撤越过检查线时提示复核。"""

    meta = StrategyMeta(
        code='long_term_hold',
        name='长期持有',
        family=StrategyFamily.TIMING,
        required_data=frozenset({'nav'}),
        params_schema={'window': 250, 'check_drawdown_pct': 30.0},
        summary='以一年期回撤为检查线：未越过检查线维持长期持有区间，越过则进入检查区间。',
        discipline='不因短期波动卖出，只在规则越线时检查。',
    )

    def warmup(self) -> int:
        return int(self.meta.params_schema.get('window', 250))

    def evaluate(self, ctx: StrategyContext) -> Signal:
        window = int(ctx.params.get('window', 250))
        check_pct = float(ctx.params.get('check_drawdown_pct', 30.0))
        if window < 2:
            raise ValueError(f'window({window}) 必须不小于 2')
        if not 0 < check_pct <= 100:
            raise ValueError(f'check_drawdown_pct({check_pct}) 必须在 (0, 100] 内')

        values = ctx.values
        if len(values) < window:
            return Signal(
                strategy_code=self.code,
                symbol=ctx.symbol,
                action=SignalAction.WATCH,
                state=PositionState.WATCHING,
                reason=f'历史样本 {len(values)} 条，不足 {window} 条，长期持有暂不判定',
                metrics={'sample_size': len(values), 'required': window},
                as_of=ctx.as_of,
            )

        sample = values[-window:]
        cur = sample[-1]
        peak = max(sample)
        drawdown_pct = (peak - cur) / peak * 100.0 if peak > 0 else 0.0
        ma = sum(sample) / len(sample)
        metrics = {
            'nav': round(cur, 6),
            'peak': round(peak, 6),
            f'ma{window}': round(ma, 6),
            'drawdown_pct': round(drawdown_pct, 2),
            'sample_size': len(values),
        }

        if drawdown_pct >= check_pct:
            action, state = SignalAction.REDUCE, PositionState.REDUCING
            reason = f'距 {window} 日高点 {peak:.4f} 回撤 {drawdown_pct:.2f}%，达到 {check_pct:g}% 检查线，进入检查区间'
        else:
            action, state = SignalAction.HOLD, PositionState.HOLDING
            reason = (
                f'距 {window} 日高点 {peak:.4f} 回撤 {drawdown_pct:.2f}%，'
                f'未超过 {check_pct:g}% 检查线，维持长期持有区间'
            )

        return Signal(
            strategy_code=self.code,
            symbol=ctx.symbol,
            action=action,
            state=state,
            reason=reason,
            metrics=metrics,
            as_of=ctx.as_of,
        )
