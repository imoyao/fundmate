# -*- coding: utf-8 -*-
# Author : imoyao
"""交易行为画像的事件流消费：FIFO 配对队列 + 窗口计数。

WHY 独立于 `behavior.py`
    `compute_behavior_stats` 原本是 194 行 / cc62 的单函数，五件事串成一条直线：
    窗口判定 → 买入事件（加仓 / 回补计数 + 入队）→ 卖出事件（FIFO 配对 + 未配对
    计数）→ 汇总。前四件是**状态机**（改队列与标志位），第五件是**纯汇总**（读状态、
    写字段）；拆开后改任一段都不会被另一段遮挡，`behavior.py` 只留公开入口与汇总。

边界
    - 不碰 db、不做资产类型过滤（与 `behavior.py` 同规）：入参是调用方已收敛的流水；
    - 状态只在 `BehaviorAccumulator` 内累积，`compute_behavior_stats` 通过只读属性
      取结果——不把十几个计数器当参数在函数间传递；
    - **口径以 `behavior.py` 模块 docstring 为准**（窗口含义、FIFO 摊销、部分配对不
      进盈亏样本、分红单列等），本文件只做实现，不重复解释。
"""

from datetime import date
from typing import Any, Dict, List, Optional

from app.domains.transactions.dates import txn_day

#: 进 FIFO 队列的买入类流水（再投等价买入；deposit 是现金类无份额，不进队）。
_BUY_LOT_TYPES = frozenset({'buy', 'dividend_reinvest'})
_SELL_TYPE = 'sell'
_DIVIDEND_CASH_TYPE = 'dividend_cash'

#: 卖出份额尾差容差的分母：`缺口 / 卖出份额 ≤ 1/1000（0.1%）` 视为全额配对。
#: 来源：不同渠道（支付宝/券商/基金 TA）对基金份额的小数位四舍五入不同，
#: 累计买入份额与一次清仓的卖出份额常差零点几份（013883 实测差 0.2 份 / 0.001%）。
#: 只用**相对**阈值、不设绝对阈值：绝对阈值会误伤「卖 10 份只配到 2 份」这类
#: 真部分配对（0.8 份 < 1 份），而相对阈值对大仓位的小数尾差与真缺口都能正确区分。
_TAIL_DENOM = 1000


def _tail_match(sell_shares: int, matched: int, fully_matched: bool) -> tuple:
    """FIFO 配对结果的尾差判定，返回 ``(tail_only, closed)``。

    拆成纯函数让 `_apply_sell` 的圈复杂度不随新增口径膨胀，也便于单测边界。
    - ``tail_only``：卖出略多于买入、相对缺口 ≤0.1%、且真配对到份额（matched>0）
      且成本可算（fully_matched）——这类零头是渠道间份额小数位四舍五入差异。
    - ``closed``：可进胜率/盈亏样本的全额配对（含尾差容错）。
    ``fully_matched=False``（批次无成本）或 matched==0（只有卖出没买入）都不容错，
    继续按未配对排除，不编造成本。
    """
    shortfall = sell_shares - matched
    tail_only = matched > 0 and fully_matched and shortfall > 0 and shortfall * _TAIL_DENOM <= sell_shares
    return tail_only, fully_matched and (matched >= sell_shares or tail_only)


def holding_period_days(first_buy, last_sell, today=None) -> Optional[int]:
    """持仓周期（#013883）：首笔买入→末笔卖出的自然日跨度，对齐支付宝「持有天数」。

    与份额加权的 avg_holding_days 正交：前者答「这一轮从建仓到清仓共多少天」，
    不做份额加权。起点必须是买入/再投（无买入的老仓回 None），终点取末笔卖出，
    未清仓用 today 表示「持有至今」。day 入参为 date 或 None。
    """
    if first_buy is None:
        return None
    end = last_sell or (today or date.today())
    days = (end - first_buy).days
    return days if days >= 0 else None


class BehaviorAccumulator:
    """逐笔消费流水，累积 FIFO 队列与统计计数。

    窗口只影响**计数**，不影响配对：FIFO 始终在全量序列上做（见
    `compute_behavior_stats` 的 docstring），否则窗口内卖出找不到窗口前的买入批次。
    """

    def __init__(self, win_start: Optional[date] = None, win_end: Optional[date] = None):
        self.win_start = win_start
        self.win_end = win_end

        self.buy_count = 0
        self.sell_count = 0
        self.closed_count = 0
        self.unmatched_sell_count = 0
        self.unmatched_sell_shares = 0

        # FIFO 配对队列：symbol → [{'date': date, 'shares': int, 'cost': int}]
        # cost = 该批次含费总投入（分）；份额/成本缺失的批次只用于周期，不用于盈亏
        self.lots: Dict[str, List[Dict[str, Any]]] = {}
        self.closed_pnls: List[int] = []  # 全额配对卖出笔的盈亏（分）
        self.weighted_days = 0  # Σ(配对份额 × 持有天数)
        self.matched_shares = 0  # Σ 配对份额
        self.holding_samples: List[float] = []  # 每笔卖出一个样本（份额加权天数，#2619）
        self.consecutive_add_count = 0
        self.rebuy_after_loss_count = 0
        self.dividend_total = 0
        self.has_dividend = False

        # 持仓周期边界（#013883）：首笔买入日 → 最晚卖出日（未清仓则用今天）。
        # 与 avg_holding_days（份额加权的配对持有期）是两个正交口径：前者答
        # 「这一轮从建仓到清仓共跨越多少自然日」，对齐支付宝的「持有天数」。
        self.first_buy_day: Optional[date] = None
        self.last_sell_day: Optional[date] = None

        self._last_was_buy: Dict[str, bool] = {}  # 同标的上一次成交是否买入（连续加仓）
        self._last_buy_date: Dict[str, Optional[date]] = {}  # 同标的上一次买入日（排除同日拆单）
        self._loss_pending_rebuy: Dict[str, bool] = {}  # 该标的上一次全额配对是亏损（待回补）

    def in_window(self, d: Optional[date]) -> bool:
        """事件日是否落在统计窗口内（全期模式恒 True；区间模式下无日期事件无法归位）。"""
        if self.win_start is None and self.win_end is None:
            return True
        if d is None:
            return False
        if self.win_start is not None and d < self.win_start:
            return False
        if self.win_end is not None and d > self.win_end:
            return False
        return True

    def consume(self, ordered) -> None:
        """按交易日升序消费流水（排序由调用方保证）。"""
        for txn in ordered:
            txn_type = txn.txn_type
            if txn_type == _DIVIDEND_CASH_TYPE:
                self._apply_dividend(txn)
            elif txn_type in _BUY_LOT_TYPES:
                self._apply_buy(txn)
            elif txn_type == _SELL_TYPE:
                self._apply_sell(txn)

    def _apply_dividend(self, txn) -> None:
        # 分红不是平仓决策：单列现金分红总额，不进胜率样本
        self.has_dividend = True
        self.dividend_total += int(getattr(txn, 'amount', None) or 0)

    def _apply_buy(self, txn) -> None:
        key = getattr(txn, 'symbol', None) or ''
        d = txn_day(txn)
        in_window = self.in_window(d)
        # 持仓周期起点：最早的买入/再投归属日（全量，不受统计窗口影响）
        if d is not None and (self.first_buy_day is None or d < self.first_buy_day):
            self.first_buy_day = d
        if in_window:
            self.buy_count += 1
        # 连续加仓：上一笔也是买入（中间没有卖出）且**不是同一天**⇒ 记一次。
        # 为什么排除同日：渠道导入常把一笔建仓拆成多条流水（真库实测同日多笔极多），
        # 不排除会把「一次建仓的拆单」读成「反复加仓」，指标直接失去信息量
        # （真库 812 笔买入曾算出 565 次加仓）。状态标志无条件维护。
        if in_window and self._last_was_buy.get(key) and self._last_buy_date.get(key) != d:
            self.consecutive_add_count += 1
        self._last_was_buy[key] = True
        self._last_buy_date[key] = d
        # 割肉回补：亏损卖出之后再次买入；每次亏损卖出最多记一次。
        # 无论是否在窗口内，这次买入都已消费掉「待回补」状态。
        if self._loss_pending_rebuy.get(key):
            if in_window:
                self.rebuy_after_loss_count += 1
            self._loss_pending_rebuy[key] = False
        shares = int(getattr(txn, 'quantity', None) or 0)
        if shares > 0:
            self.lots.setdefault(key, []).append(
                {'date': d, 'shares': shares, 'cost': int(getattr(txn, 'amount', None) or 0)}
            )

    def _apply_sell(self, txn) -> None:
        sell_shares = abs(int(getattr(txn, 'quantity', None) or 0))
        d = txn_day(txn)
        key = getattr(txn, 'symbol', None) or ''
        in_window = self.in_window(d)
        # 持仓周期终点：最晚的卖出归属日（全量，不受统计窗口影响）
        if d is not None and (self.last_sell_day is None or d > self.last_sell_day):
            self.last_sell_day = d
        self._last_was_buy[key] = False
        if in_window:
            self.sell_count += 1

        matched, cost, days_weighted, fully_matched = self._match_fifo(key, sell_shares, d)
        shortfall = sell_shares - matched
        tail_only, closed = _tail_match(sell_shares, matched, fully_matched)

        # 尾差已按平仓处理，它的零点几份缺口不计入 unmatched（否则一笔同时进两边）。
        if in_window and not tail_only:
            self.unmatched_sell_shares += shortfall
        if matched > 0 and in_window:
            self.weighted_days += days_weighted
            self.matched_shares += matched
            # 分位数样本：本笔卖出的份额加权持有天数（每笔一个样本）
            self.holding_samples.append(days_weighted / matched)

        if sell_shares == 0 or not closed:
            if in_window:
                self.unmatched_sell_count += 1
            return

        proceeds = int(getattr(txn, 'amount', None) or 0)
        # 尾差场景：回款按「配对份额 / 卖出份额」缩放，避免把未配对份额的回款
        # 算进盈亏（口径 v2：盈亏 = 卖出回款×配对份额占比 − 配对成本）；配不到
        # 的那零点几份份额无成本，但其回款比例极小，缩放后不编造成本也不虚增收益。
        if tail_only:
            proceeds = proceeds * matched // sell_shares
        pnl = proceeds - cost
        # 亏损卖出 ⇒ 该标的进入「待回补」状态（下次买入计一次割肉回补）。
        # 状态无条件更新：窗口外的亏损卖出同样是真实发生的「割肉」。
        self._loss_pending_rebuy[key] = pnl < 0
        if in_window:
            self.closed_pnls.append(pnl)
            self.closed_count += 1

    def _match_fifo(self, key: str, sell_shares: int, sell_date: Optional[date]) -> tuple:
        """从该 symbol 的买入队列里按 FIFO 配对，返回 (配对份额, 配对成本, 加权天数, 是否全额)。

        ``fully_matched`` 在两种情况下为 False：卖出份额为 0（场外转出等），或配到的批次
        缺 ``amount``（盈亏不可算，**不编造成本**）。
        """
        queue = self.lots.get(key, [])
        matched = 0  # 本笔已配对份额
        cost = 0  # 配对部分的买入成本（分）
        days_weighted = 0  # 本笔的 Σ(份额×天数)
        fully_matched = sell_shares > 0  # qty=0 的卖出（场外转出等）永远非全额配对

        while matched < sell_shares and queue:
            lot = queue[0]
            take = min(sell_shares - matched, lot['shares'])
            if lot['date'] is not None and sell_date is not None:
                days_weighted += take * max((sell_date - lot['date']).days, 0)
            if lot['shares'] > 0 and lot['cost'] > 0:
                # 成本按份额摊销（整数地板除），摊多少扣多少——批次剩余份额缩小后
                # cost 必须同步扣减，否则下一批卖出会重复摊销整批成本（实测踩过）
                take_cost = lot['cost'] * take // lot['shares']
                cost += take_cost
                lot['cost'] -= take_cost
            else:
                fully_matched = False  # 批次无成本信息（amount 缺失）→ 盈亏不可算
            matched += take
            lot['shares'] -= take
            if lot['shares'] == 0:
                queue.pop(0)
        return matched, cost, days_weighted, fully_matched
