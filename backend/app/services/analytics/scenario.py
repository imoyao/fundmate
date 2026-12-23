# -*- coding: utf-8 -*-
"""情景分布（块 Bootstrap，P1 #1944 第 3 项）：历史日收益分布的块重采样外推。

回答一句话：**按这只基金近一年真实出现过的日收益，未来 3 个月大致落在什么区间**。
纯计算，不查库、不抓数、不落库；数据来自调用方给的净值序列（与 ``analytics/var.py``
同一份清洗与日收益口径，见 ``_clean_points`` / ``_daily_returns`` 复用）。

口径（改动前先读）：
1. **块重采样**：把近一年日收益按 20 个交易日切成块（捕捉短期自相关，不是逐日独立抽样），
   随机有放回抽 3 块拼成 60 个交易日的一条路径，按复利累乘；
2. **确定性**：随机数种子固定（``SIM_SEED``），同一输入永远同一输出——可复核、可单测；
3. **样本门槛**：日收益样本 < 1 年（240 个交易日，A 股一年约 243 个交易日）拒绝运行；期限 > 样本 2 倍也拒绝——
   用三个月样本外推三个月是外推，用三个月外推一年是编；
4. **不预测**：结果是「历史分布的外推」，不是收益预期，caveats 固定带口径提示；
   ``available=false`` 时不给任何数字（不补 0）。

边界：不判断涨跌方向、不给目标价与买卖建议；分位数用 nearest-rank 不插值
（与 ``var._historical_var`` 同一取舍）。
"""

from __future__ import annotations

import math
import random
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.analytics.var import _clean_points, _daily_returns

SOURCE = 'daily_worth（累计净值）/ analytics.var 同源日收益'

#: 重采样块长度（交易日）：约一个月，保留短期动量/惯性。
BLOCK_DAYS = 20
#: 情景期限（交易日）：约三个月。
HORIZON_DAYS = 60
#: 模拟路径数。
SIMULATIONS = 500
#: 样本下限（交易日）：满一年（A 股一年约 243 个交易日，取 240 留容差）。低于它不做外推。
MIN_RETURNS = 240
#: 随机种子：固定，保证同一输入可复核。
SIM_SEED = 20261223

_CAVEATS = [
    '情景分布是历史日收益的重采样外推，假设过去一年的分布会重现，不是收益预测',
    '期限 > 样本 2 倍时拒绝运行；分布漂移（换经理、改策略）时结论失效',
    '分位数用 nearest-rank，不插值',
]


def _percentile(ordered: Sequence[float], q: float) -> float:
    """nearest-rank 分位：第 ceil(q × n) 小（1 起数），不插值。"""
    k = max(1, math.ceil(q * len(ordered)))
    return ordered[k - 1]


def block_bootstrap(
    returns: Sequence[float],
    *,
    block_days: int = BLOCK_DAYS,
    horizon_days: int = HORIZON_DAYS,
    simulations: int = SIMULATIONS,
    seed: int = SIM_SEED,
) -> Optional[Dict[str, Any]]:
    """块 Bootstrap 情景分布（纯函数）：返回分位与亏损概率，样本不足返回 None。

    ``returns`` 为日收益率序列（小数，0.01 = 1%）。样本 < ``MIN_RETURNS`` 或
    ``horizon_days > len(returns) × 2`` 时返回 None（调用方据此给 reason）。
    """
    n = len(returns)
    if n < MIN_RETURNS or horizon_days > n * 2:
        return None
    blocks = [list(returns[i : i + block_days]) for i in range(0, n - block_days + 1, block_days)]
    if not blocks:
        return None
    need = math.ceil(horizon_days / block_days)
    rng = random.Random(seed)
    outcomes: List[float] = []
    for _ in range(simulations):
        total = 1.0
        for _ in range(need):
            for r in rng.choice(blocks):
                total *= 1.0 + r
        outcomes.append(total - 1.0)
    outcomes.sort()
    losses = sum(1 for v in outcomes if v < 0)
    return {
        'percentiles_pct': {
            'p5': round(_percentile(outcomes, 0.05) * 100, 2),
            'p50': round(_percentile(outcomes, 0.50) * 100, 2),
            'p95': round(_percentile(outcomes, 0.95) * 100, 2),
        },
        'loss_probability_pct': round(losses / len(outcomes) * 100, 1),
        'sample_blocks': len(blocks),
    }


def build_scenario_block(points: Sequence[Tuple[date, float]], *, as_of: Optional[date] = None) -> Dict[str, Any]:
    """组块信封：``available / reason / source / as_of / age_note`` + 分位与亏损概率。

    ``points`` 为 ``(日期, 累计净值)`` 序列（调用方已清洗 / 已按窗口取数）。
    缺样本一律返回 None 数字（不补 0），并给出 ``reason``。
    """
    ordered = _clean_points(points)
    returns = _daily_returns(ordered) if len(ordered) >= 2 else []
    result = block_bootstrap(returns)
    if result is None:
        if len(returns) < MIN_RETURNS:
            reason = f'近一年日收益样本不足（{len(returns)} < {MIN_RETURNS}），不做情景外推'
        else:
            reason = f'期限（{HORIZON_DAYS} 交易日）超过样本 2 倍，拒绝外推'
        return {
            'available': False,
            'reason': reason,
            'source': SOURCE,
            'as_of': ordered[-1][0].isoformat() if ordered else None,
            'age_note': '基于最近一年日收益的块重采样；缺样本时不给数字',
            'block_days': BLOCK_DAYS,
            'horizon_days': HORIZON_DAYS,
            'simulations': SIMULATIONS,
            'sample_returns': len(returns),
            'percentiles_pct': None,
            'loss_probability_pct': None,
            'caveats': list(_CAVEATS),
        }
    return {
        'available': True,
        'reason': None,
        'source': SOURCE,
        'as_of': ordered[-1][0].isoformat(),
        'age_note': '基于最近一年日收益的块重采样；历史分布外推，不是收益预测',
        'block_days': BLOCK_DAYS,
        'horizon_days': HORIZON_DAYS,
        'simulations': SIMULATIONS,
        'sample_returns': len(returns),
        'percentiles_pct': result['percentiles_pct'],
        'loss_probability_pct': result['loss_probability_pct'],
        'sample_blocks': result['sample_blocks'],
        'caveats': list(_CAVEATS),
    }


__all__ = ['BLOCK_DAYS', 'HORIZON_DAYS', 'MIN_RETURNS', 'SIMULATIONS', 'block_bootstrap', 'build_scenario_block']
