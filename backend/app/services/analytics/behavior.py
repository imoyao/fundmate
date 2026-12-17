# -*- coding: utf-8 -*-
# Author : imoyao
"""交易行为画像（#994 模块一 · 账户级核心，#1986「结构性例外：永不退役项」）。

只吃**用户自己的 L1 流水**——盈米 MCP 结构上无法提供（看不到用户交易），
这正是「fundfof 花钱也买不到」的差异化锚点。XIRR 回答「年化多少」，本模块回答
「你是怎样的投资者」：胜率 / 盈亏比 / 平均持仓周期。

## 口径 v2（2026-10-17 真实库实测后修正，改动前先读）

1. **盈亏 = FIFO 配对自算，不读 `realized_pnl`**。
   真实库实测（主仓 invest.db 2026-10-17）：存量/导入流水的 `realized_pnl` **全为 0**
   （如 022365：买入 808373 分、卖出 698611 分，realized_pnl 仍 0）——写入侧结转
   只覆盖部分交易路径，0 与「真零盈亏」无法区分。故本模块自己配对：
   **配对盈亏 = 卖出回款 × (配对份额/卖出份额) − 配对买入成本份额摊销**
   （`amount` 列，分；买入 amount 为含费总投入、卖出为回款，费用差异不再单独摊，
   属可复核的近似口径，见 caveats）。
2. **观察单位 = 卖出笔**：一笔 sell 的配对盈亏合计 > 0 记胜。
   - **全额配对**（卖出份额全部找到买入批次）才进胜率/盈亏比样本——部分配对的
     未配对部分成本未知，摊进样本会偏；
   - 部分配对 / 无份额（quantity=0 的卖出，如场外转出）只进持仓周期（按已配对份额）
     并计数 `unmatched_sell_count`，**不编造成本**；
   - `withdraw` 是现金类取出，非平仓决策：不进盈亏样本、不参与配对。
3. **平均持仓周期**：FIFO 配对 buy / dividend_reinvest → sell，按配对份额加权平均自然日。
   - 进队：`buy`（申购/买入）、`dividend_reinvest`（再投增加份额，等价买入）。
     `deposit` 不进队（现金类无份额概念）。
   - 单位：`quantity` 存储单位 = 0.0001 份（整数），配对全程原始整数，无浮点误差。
   - 持有期 = 卖出确认日 − 买入确认日；`confirm_date` 缺失回退 `trade_date`；双方皆缺的
     批次不进周期（弹出队列防死循环）。
   - 同 symbol 多账户合并（产品级口径，与 `calculate_symbol_xirr` 同一收敛键）。
4. **分红单列**：`dividend_cash` 不是平仓决策，不进胜率样本，单列 `cash_dividend_total`（元）。
5. **is_income 排除**（#863）：收益发放行（渠道导入的收益）不是交易决策，一律排除。
6. 金额单位：流水侧 `amount` / `fee` 以**分**存储（列注释），出参一律**元**（round 2 位）；
   份额出参保持 0.0001 份整数原形态。

## #2619 增补指标（口径写死，便于手工复算）

| 指标 | 公式 / 边界 |
|---|---|
| `holding_days_p25/p50/p75` | 样本 = **每笔卖出**的份额加权持有天数（`Σ份额×天数 / 配对份额`）；`statistics.quantiles(n=4, method='inclusive')` 线性插值后**统一保留 1 位小数**（与 `avg_holding_days` 同精度，故 1.25 会显示 1.2）；样本 < 2 回 `None` |
| `avg_holding_days` | 全局份额加权（`Σ份额×天数 / Σ配对份额`），**不是**分位数的均值——两处分母不同，别互相校验 |
| `consecutive_add_count` | 同一标的**相邻两笔均为买入**（中间无卖出）且**不同一天**的对数；再投 `dividend_reinvest` 视为买入；**同日多笔视为一次建仓的拆单，不计加仓** |
| `rebuy_after_loss_count` | 某标的**全额配对且盈亏 < 0** 的卖出之后，该标的再次买入的次数；每次亏损卖出最多记一次（回补后标志清除，不重复计） |

⚠️ 两个「不做好坏评价」的边界：本模块只出统计量，**不输出**「换手过高」「追涨」这类
价值判断；也不做跨用户对比。

## 范围

本模块出**指标**；API 端点（Pro 面板模块一）由 Phase 2 后续卡接入 views。
"""

import statistics
from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from loguru import logger

from app.domains.transactions.dates import txn_day
from app.services.analytics.behavior_events import BehaviorAccumulator

_CAVEATS = [
    '盈亏按 买入→卖出 FIFO 配对自算（卖出回款−配对买入成本），不依赖流水结转字段',
    '手续费不单独摊销（买入 amount 为含费总投入、卖出为回款，费用已内含于近似口径）',
    '平均持仓周期按份额加权；导入前已有的持仓无买入流水，不参与',
]


def is_income_row(txn: Any) -> bool:
    """#863：仅 ``True`` 排除（``NULL`` = 历史未标记，仍算本金；两个统计共用此判据）。"""
    return bool(getattr(txn, 'is_income', None))


def _empty_stats() -> Dict[str, Any]:
    """空形态：与 xirr 的 _empty_xirr_result 同风格，前端据此降级「—」。"""
    return {
        'closed_count': 0,  # 全额配对的卖出笔数（胜率/盈亏比样本量）
        'win_rate': None,
        'avg_win': None,
        'avg_loss': None,
        'profit_loss_ratio': None,
        'avg_holding_days': None,
        # 持仓周期（#013883）：首笔买入 → 末笔卖出（未清仓用今天）的自然日跨度，
        # 对齐支付宝「持有天数」；与份额加权的 avg_holding_days 是两个正交口径。
        'holding_period_days': None,
        # #2619 持有期分位数：样本 = 每笔卖出（份额加权天数），与 avg_holding_days
        # 的「全局份额加权」口径不同——一个答「平均拿多久」，一个答「拿得久的有多久」。
        'holding_days_p25': None,
        'holding_days_p50': None,
        'holding_days_p75': None,
        'holding_days_samples': 0,
        # #2619 交易结构：连续加仓 = 同标的相邻两笔均买入的对数；
        # 割肉回补 = 亏损卖出之后同一标的再次买入的次数（每次亏损卖出最多记一次）。
        'consecutive_add_count': 0,
        'rebuy_after_loss_count': 0,
        'realized_pnl_total': None,  # Σ 配对盈亏（元），仅全额配对的卖出笔
        'cash_dividend_total': None,
        'buy_count': 0,
        'sell_count': 0,
        'unmatched_sell_count': 0,  # 部分配对/无份额的卖出笔数（不进盈亏样本）
        'unmatched_sell_shares': 0,  # 未配对卖出份额（0.0001 份）
        'caveats': list(_CAVEATS),
    }


def compute_behavior_stats(
    transactions: Sequence[Any],
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """由已收敛的流水序列计算行为画像（纯函数，不碰 db、不做资产类型过滤）。

    Args:
        transactions: 流水对象序列，需具备 ``txn_type / quantity / amount /
            confirm_date / trade_date / is_income / symbol`` 属性（Transaction
            或同形态 duck-type）。收敛键（symbol 变体 + family）由调用方保证。
            内部按交易日升序重排，乱序输入安全。
        start_date / end_date: 可选统计窗口（YYYY-MM-DD，含边界）。**必须传全量
            流水**：窗口只决定「哪些事件计入统计」，FIFO 配对始终在全量序列上做
            ——否则窗口内卖出找不到窗口前的买入批次，持有期会整批丢失。

    Returns:
        见模块 docstring 口径 v2 与 :func:`_empty_stats` 结构。
    """
    win_start = date.fromisoformat(start_date) if start_date else None
    win_end = date.fromisoformat(end_date) if end_date else None

    # 按交易日升序：FIFO 依赖时间序，不信任调用方给的顺序（同日买卖次序不影响周期=0）
    ordered = sorted(
        (t for t in (transactions or []) if not is_income_row(t) and getattr(t, 'txn_type', None)),
        key=lambda t: txn_day(t) or date.min,
    )
    # 事件流（窗口计数 + FIFO 配对）在 behavior_events；本函数只做取数与汇总
    acc = BehaviorAccumulator(win_start, win_end)
    acc.consume(ordered)

    out = _empty_stats()
    out['buy_count'] = acc.buy_count
    out['sell_count'] = acc.sell_count
    out['closed_count'] = acc.closed_count
    out['unmatched_sell_count'] = acc.unmatched_sell_count
    out['unmatched_sell_shares'] = acc.unmatched_sell_shares
    if acc.has_dividend:
        out['cash_dividend_total'] = round(acc.dividend_total / 100, 2)
    _write_pnl_stats(out, acc.closed_pnls)
    _write_holding_stats(out, acc)
    out['holding_period_days'] = _holding_period_days(acc)
    out['consecutive_add_count'] = acc.consecutive_add_count
    out['rebuy_after_loss_count'] = acc.rebuy_after_loss_count

    logger.debug(
        f'行为画像：平仓 {acc.closed_count} 笔 / 胜率 {out["win_rate"]} / '
        f'持有期 {out["avg_holding_days"]} 天 / 未配对卖出 {acc.unmatched_sell_count} 笔'
    )
    return out


def _write_pnl_stats(out: Dict[str, Any], closed_pnls: List[int]) -> None:
    """胜率 / 盈亏比 / 实现盈亏（一笔卖出一个样本，金额一律元、保留 2 位）。"""
    if not closed_pnls:
        return
    wins = [p for p in closed_pnls if p > 0]
    losses = [p for p in closed_pnls if p < 0]
    out['realized_pnl_total'] = round(sum(closed_pnls) / 100, 2)
    out['win_rate'] = round(len(wins) / len(closed_pnls) * 100, 2)
    if wins:
        out['avg_win'] = round(sum(wins) / len(wins) / 100, 2)
    if losses:
        out['avg_loss'] = round(sum(losses) / len(losses) / 100, 2)  # 负数
    if wins and losses:
        avg_win = sum(wins) / len(wins)
        avg_loss = abs(sum(losses) / len(losses))
        out['profit_loss_ratio'] = round(avg_win / avg_loss, 4) if avg_loss > 0 else None


def _holding_period_days(acc: BehaviorAccumulator, today: Optional[date] = None) -> Optional[int]:
    """持仓周期（#013883）：首笔买入 → 末笔卖出的自然日跨度，对齐支付宝「持有天数」。

    与 ``avg_holding_days``（份额加权的配对持有期）刻意分开：支付宝展示的是
    「这次建仓到清仓一共多少天」，不做份额加权。013883 首笔买入 2022-01-05、
    末笔卖出 2025-12-24 ⇒ 1449 天；而份额加权只有 1008 天（后期大额买入
    只持有 65 天把均值拉低）。两者都是真实口径，同屏并示并各自标注。

    - 起点必须是**买入/再投**（`first_buy_day`）；只有卖出没有买入（导入前老仓）
      无起点，回 None 不编造。
    - 终点取末笔卖出；未清仓（无卖出）用 `today` 表示「持有至今」。
    """
    if acc.first_buy_day is None:
        return None
    end = acc.last_sell_day or (today or date.today())
    days = (end - acc.first_buy_day).days
    return days if days >= 0 else None


def _write_holding_stats(out: Dict[str, Any], acc: BehaviorAccumulator) -> None:
    """持有期均值与分位数（#2619）：分母分别是 Σ配对份额 与 每笔卖出的份额加权天数。"""
    if acc.matched_shares > 0:
        out['avg_holding_days'] = round(acc.weighted_days / acc.matched_shares, 1)

    # #2619 持有期分位数：样本 ≥ 2 才算（单样本分位数无意义，回 None 不造假）
    out['holding_days_samples'] = len(acc.holding_samples)
    if len(acc.holding_samples) >= 2:
        q25, q50, q75 = statistics.quantiles(acc.holding_samples, n=4, method='inclusive')
        out['holding_days_p25'] = round(q25, 1)
        out['holding_days_p50'] = round(q50, 1)
        out['holding_days_p75'] = round(q75, 1)


def build_symbol_behavior(
    db,
    symbol: str,
    family_id: int = 1,
    include_cash_equivalents: bool = False,
) -> Dict[str, Any]:
    """产品级行为画像：跨账户按 symbol 收敛流水（与 ``calculate_symbol_xirr`` 同口径）。

    收敛键 = 流水身份键（``symbol_scope.build_transaction_symbol_conditions``，
    #1966/#1972 同一真相源）；资产类型过滤与 XIRR 三个 scope 同一套
    ``EXCLUDED_ASSET_TYPES``。symbol 级口径不做市场消歧（与 XIRR 同边界）。
    """
    from sqlalchemy import or_

    from app.core.asset_types import EXCLUDED_ASSET_TYPES
    from app.domains.transactions.models import Transaction
    from app.services.common.symbol_scope import build_transaction_symbol_conditions, query_positions_by_symbol

    if not symbol:
        raise ValueError('缺少 symbol 参数')

    positions = query_positions_by_symbol(db, symbol, family_id=family_id)

    txn_q = db.query(Transaction).filter(
        Transaction.family_id == family_id, or_(*build_transaction_symbol_conditions(symbol))
    )
    if not include_cash_equivalents:
        # NULL 的 asset_type 默认视为投资类资产，纳入计算（与 XIRR 同口径）
        txn_q = txn_q.filter(Transaction.asset_type.is_(None) | Transaction.asset_type.not_in(EXCLUDED_ASSET_TYPES))
    transactions = txn_q.all()

    logger.debug(f'产品级行为画像(symbol={symbol})：持仓行 {len(positions)}，流水 {len(transactions)} 笔')
    return compute_behavior_stats(transactions)
