# -*- coding: utf-8 -*-
"""趋势跟踪策略（#2224 首个落地策略，用于验证框架端到端）。

规则（双均线，无未来函数）
    - 净值 > 快线 且 快线 > 慢线 → 趋势成立
    - 跌破快线、仍在慢线上 → 趋势走弱
    - 跌破慢线 → 趋势结束（默认要求连续 5 个交易日收在慢线下方，
      避免单日假跌破；可用 sell_confirm_days 覆盖，1 = 回到老口径）

2026-12-19 回测结论（docs/working-notes/strategy-trend-backtest-2026-12-19.md）
    - 20/60 单日跌破：持仓组年触发 5.71 次，10 日内回归 36%，扣费后跑输持有 29.7 个百分点；
      33.5% 卖出落在买入后 7 天内，吃了 1.5% 惩罚性赎回费。
    - 连续 5 日确认：年触发 3.12 次，短持有卖出降到 0.9%，扣费后超额收窄到 −1.1。
    - 海龟（Donchian）通道交叉验证同向：越灵敏越差。故默认开确认，不调快慢线窗口。

一个重要澄清（关系到合规与诚实）
    P0 诊断是**无状态实时计算**，不落库、不知道用户是否真的持有该标的。
    因此本策略产出的 action 表达的是「**趋势当前支持的方向**」，
    **不是**「对你持仓的买卖指令」。措辞一律是「趋势成立 / 走弱 / 结束」，
    不得写成「建议买入 / 建议卖出」。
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
    simple_moving_average,
)


class TrendFollowingStrategy(BaseStrategy):
    """趋势跟踪：势起而动，势在则有，势尽则退；不预判顶底。"""

    meta = StrategyMeta(
        code='trend_following',
        name='趋势跟踪',
        family=StrategyFamily.TIMING,
        required_data=frozenset({'nav'}),
        params_schema={'fast_window': 20, 'slow_window': 60, 'sell_confirm_days': 5},
        summary='跟随趋势：净值在快慢线之上视为趋势成立，跌破快线走弱，连续 5 日跌破慢线才认定趋势结束；回测显示此口径比单日跌破少得多假信号。',
        discipline='截断亏损，让利润奔跑。',
    )

    def warmup(self) -> int:
        # 慢线窗口 + 1（首个可判定的点）
        return int(self.meta.params_schema.get('slow_window', 60)) + 1

    def evaluate(self, ctx: StrategyContext) -> Signal:
        fast = int(ctx.params.get('fast_window', 20))
        slow = int(ctx.params.get('slow_window', 60))
        confirm = int(ctx.params.get('sell_confirm_days', 5))
        if fast >= slow:
            raise ValueError(f'fast_window({fast}) 必须小于 slow_window({slow})')
        if confirm < 1:
            raise ValueError(f'sell_confirm_days({confirm}) 必须 ≥ 1')

        values = ctx.values
        if len(values) < slow:
            return Signal(
                strategy_code=self.code,
                symbol=ctx.symbol,
                action=SignalAction.WATCH,
                state=PositionState.WATCHING,
                reason=f'历史样本 {len(values)} 条，不足 {slow} 条，暂不判定',
                metrics={'sample_size': len(values), 'required': slow},
                as_of=ctx.as_of,
            )

        fast_ma = simple_moving_average(values, fast)
        slow_ma = simple_moving_average(values, slow)
        cur = values[-1]
        f_val, s_val = fast_ma[-1], slow_ma[-1]
        if f_val is None or s_val is None:  # 理论上不可达，兜底防未来改动
            return Signal(
                strategy_code=self.code,
                symbol=ctx.symbol,
                action=SignalAction.WATCH,
                state=PositionState.WATCHING,
                reason='均线数据不足，暂不判定',
                as_of=ctx.as_of,
            )

        # 卖出侧确认：从最新点往前数「连续收在慢线下方」的交易日。
        # 只延迟 sell，不延迟 buy/hold/reduce——避免把「趋势结束」误报成买入。
        below_streak = 0
        for v, ma in zip(reversed(values), reversed(slow_ma)):
            if ma is None or v >= ma:
                break
            below_streak += 1

        metrics = {
            'nav': round(cur, 6),
            f'ma{fast}': round(f_val, 6),
            f'ma{slow}': round(s_val, 6),
            'sample_size': len(values),
            'below_slow_days': below_streak,
            'sell_confirm_days': confirm,
        }

        if cur > f_val and f_val > s_val:
            action, state = SignalAction.BUY, PositionState.HOLDING
            reason = f'净值 {cur:.4f} 在快线之上、快线高于慢线，趋势成立'
        elif cur > f_val:
            action, state = SignalAction.HOLD, PositionState.TRIAL
            reason = '净值站上快线，但快线尚未上穿慢线，趋势待确认'
        elif cur > s_val:
            action, state = SignalAction.REDUCE, PositionState.REDUCING
            reason = '净值跌破快线但仍高于慢线，趋势走弱'
        elif below_streak < confirm:
            # 已跌破慢线但确认未满：按「走弱」显示，不提前宣布趋势结束。
            action, state = SignalAction.REDUCE, PositionState.REDUCING
            reason = f'净值跌破慢线 {below_streak} 日，未满 {confirm} 日确认阈值，趋势走弱待确认'
        else:
            action, state = SignalAction.SELL, PositionState.CLEARED
            reason = f'净值连续 {confirm} 日跌破慢线，趋势结束'

        return Signal(
            strategy_code=self.code,
            symbol=ctx.symbol,
            action=action,
            state=state,
            reason=reason,
            metrics=metrics,
            as_of=ctx.as_of,
        )
