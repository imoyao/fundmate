# -*- coding: utf-8 -*-
"""重仓行的装配与**环比**（增持 / 减持 / 新进）——从 `manager_holdings.py` 拆出。

## 为什么要单独一个模块

`services/manager/manager_holdings.py` 的体量已冻结在
`scripts/guard_service_size.py` 的 BASELINE（lines 306 / max_func 98 / max_cc 30），
**一行余量都没有**。要给它加「持股数 + 环比」这些字段，只能把行装配整块搬出来、
调用点用「替换」保持净零——与 `manager_fund_returns.py` 同一个套路。

## 环比的口径（这条最容易被后来的实现改错）

季报只披露**前十大**，半年报/年报才全量（`holding_basis` = `top10` / `full`）。
于是「上一期有、本期没有」有两种完全不同的原因：

| 情况 | 事实 | 能不能标「清仓」 |
|---|---|---|
| 上期 `full`（全量披露），本期没出现 | 真卖了 | ✅ 可以 |
| 上期 `top10`（只披露前十大），本期没出现 | **可能还持有，只是掉出前十** | ❌ 不可以 |

故本模块只做三件保守的事：

1. **两期都出现的股票** → 比 `ratio` 差，标 `add` / `reduce` / `hold`（阈值见
   :data:`RATIO_BAND`）。跨口径也成立：`ratio` 是「占净值比」，两期同定义。
2. **上期缺席且上期是 `full`** → 标 `new`（真新进）。
3. **其余一律 `None`**（不可判）。宁可少一个标签，不可把「掉出前十」说成「清仓」。

## 为什么按 `ratio` 差而不是按股数

股数变化混入了分红送股、拆分，`shares` 变化的语义不唯一；占净值比的变化才是
「加仓/减仓」的意图证据。故**不把 `shares` 下发到前端**——它与 `market_value`
是同一件事的两种写法（市值 ≈ 股数 × 价格），同屏并列属冗余；读者判断仓位大小看
「占净值比」，看绝对体量看「持仓市值」，股数没有独立读者（AGENTS 数据策略：新字段
必须当场指定读者，否则不下发）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.services.holding.holding_industry import attach_sw1_industry
from app.services.penetration import BASIS_FULL

#: 「持平」带宽（占净值比百分点）。低于它的变化落在披露精度噪声里：
#: 季报 ratio 保留两位小数，净值波动本身就能造成 ±0.05 的漂移。
RATIO_BAND = 0.1


def _previous_period(db: Session, fund_code: str, current_period: str) -> Optional[str]:
    """该基金在 ``current_period`` 之前的最近一个报告期；没有返回 None。"""
    from app.domains.funds.models import FundHolding

    return (
        db.query(func.max(FundHolding.report_period))
        .filter(
            FundHolding.fund_code == fund_code,
            FundHolding.report_period < current_period,
        )
        .scalar()
    )


def _previous_ratios(db: Session, fund_code: str, period: str) -> Dict[str, Dict[str, Any]]:
    """上一期 ``{stock_code: {'ratio': float|None, 'basis': str}}``。

    同一期可能同时存在 `full` 与 `top10` 两套行（唯一键含 `holding_basis`）——
    **组内优先 `full`**，与 `manager_holdings._load_latest_holdings` / penetration 同规则；
    不合并，否则同一只股票会有两个 ratio 互相覆盖。
    """
    from app.domains.funds.models import FundHolding

    rows = db.query(FundHolding).filter(FundHolding.fund_code == fund_code, FundHolding.report_period == period).all()
    if not rows:
        return {}
    full = [r for r in rows if r.holding_basis == BASIS_FULL]
    chosen = full or rows
    return {
        r.stock_code: {
            'ratio': float(r.ratio) if r.ratio is not None else None,
            'basis': r.holding_basis,
        }
        for r in chosen
    }


def _delta(cur_ratio: Optional[float], prev: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """单只股票的环比判定，返回 ``{'ratio_delta', 'delta_key'}``。

    ``delta_key`` 取值：``add`` / ``reduce`` / ``hold`` / ``new`` / ``None``。
    ``None`` 不是「持平」，是**不可判**（上期没这只、且上期不是全量披露）。
    """
    if prev is None:
        return {'ratio_delta': None, 'delta_key': None}
    prev_ratio = prev.get('ratio')
    if cur_ratio is None or prev_ratio is None:
        return {'ratio_delta': None, 'delta_key': None}
    diff = round(cur_ratio - prev_ratio, 4)
    if diff > RATIO_BAND:
        key = 'add'
    elif diff < -RATIO_BAND:
        key = 'reduce'
    else:
        key = 'hold'
    return {'ratio_delta': diff, 'delta_key': key}


def build_holding_rows(db: Session, fund_code: str, holdings: List[Any]) -> List[Dict[str, Any]]:
    """把 ORM 持仓行装配成出参，并补 ``shares`` / ``ratio_delta`` / ``delta_key`` / 申万一级行业。

    Args:
        db: market 域会话。
        fund_code: 代表作代码（用于回查上一期）。
        holdings: 已经是「最新一期 + 已按口径选好」的持仓行（勿传截断后的展示行）。

    Returns:
        与 ``holdings`` 同序的 dict 列表；无可比上一期时两个环比键为 ``None``。
    """
    if not holdings:
        return []
    current_period = holdings[0].report_period
    prev_period = _previous_period(db, fund_code, current_period) if current_period else None
    prev_map = _previous_ratios(db, fund_code, prev_period) if prev_period else {}

    out: List[Dict[str, Any]] = []
    for h in holdings:
        ratio = float(h.ratio) if h.ratio is not None else None
        prev = prev_map.get(h.stock_code)
        if prev is None and prev_map and prev_period:
            # 上期存在行、但没这只：只有上期是全量披露才敢判「新进」
            prev_bases = {v['basis'] for v in prev_map.values()}
            delta = (
                {'ratio_delta': ratio, 'delta_key': 'new'}
                if prev_bases == {BASIS_FULL} and ratio is not None
                else {'ratio_delta': None, 'delta_key': None}
            )
        else:
            delta = _delta(ratio, prev)
        out.append(
            {
                'rank': h.rank,
                'stock_code': h.stock_code,
                'stock_name': h.stock_name or None,
                'ratio': ratio,
                'market_value': float(h.market_value) if h.market_value is not None else None,
                **delta,
            }
        )
    return attach_sw1_industry(db, out)


__all__ = ['RATIO_BAND', 'build_holding_rows']
