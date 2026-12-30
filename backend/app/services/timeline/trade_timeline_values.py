# -*- coding: utf-8 -*-
"""走势叠加层的数值口径：单位换算 + 复权换算（#3625）。

## 为什么单独成模块

两件事都不属于「重放」本身：

- **单位换算**：存储单位（分 / 0.0001 元 / 0.0001 份）→ 展示单位。原本内联在
  ``trade_timeline.py``，搬到此处是因为该文件体量已冻结（``guard_service_size``
  基线 587 行）、且换算与重放是两件事；
- **复权换算**：把「单位净值口径」的成本 / 成交价搬到「累计净值口径」的坐标上。

## 复权换算要解决什么（#3625 实测）

走势图主曲线画 ``daily_worth.acc_nav``（**累计净值**），而成本线与买卖点是用户
**真实成交价**（单位净值口径）。分红历史长的场外基金两者差一个「累积分红」：

    160222：单位净值 0.7428 / 累计净值 2.5158（相差 3.4 倍）
    净值曲线 2.4144~2.5162、成本线 0.8171~1.3405、成交价 0.6588~1.4860

ECharts ``scale: true`` 按全部 series 取值域 ⇒ 轴被撑到 0.66~2.52，**净值曲线只剩
5.5% 的高度**（用户报的「勾选买卖点后走势变成一条平的线」）。截图 y 轴上的
``0.6~2.7`` 与底部那条 0.9 附近的虚线，就是成本线把下限拽下来的结果。

## 口径（推导，实现不得偏离）

记每份：``u(d)`` 单位净值、``c(d)`` 累积分红（现金口径累加）、
``a(d) = u(d) + c(d)`` = 累计净值（``daily_worth`` 两列之差）。

- 真实持有收益（每份）= ``u(d) − p + [c(d) − c(d_buy)]``（``p`` = 买入均价，unit 口径）；
- 在累计净值空间里，同一个量 = ``a(d) − [p + c(d_buy)]``
  ⇒ **等价成本 = p + c(d_buy)**。

⚠️ **``c`` 必须取「买入时刻」的值，不是当日值**：用当日 ``c(d)`` 会让成本线随
分红积累不断上漂——那条线看着也在涨，却哪天的成本都不代表（比不画更坏）。
所以换算只能发生在重放里（重放知道每笔的买入日），不能在渲染层按当日 offset 相加。

- **无分红标的**（``c ≡ 0``）：``avg_cost_acc_yuan == avg_cost_yuan``，行为与 #3625
  之前逐字节一致（回归判据）；
- **卖出 / 取出**：等价成本（单位成本）不变——移动加权按剩余份额比例缩减，成本率守恒；
- **清仓**：归零（与 ``avg_cost_yuan`` 同规则，新一轮建仓不续前轮）。
"""

from __future__ import annotations

import datetime as dt
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.symbol_utils import strip_exchange_prefix
from app.domains.funds.models import DailyWorth

# 存储单位 → 输出单位换算
_CENTS_PER_YUAN = 100
_PRICE_UNITS = 10_000  # 0.0001 元
_QTY_UNITS = 10_000  # 0.0001 份


def to_yuan(cents: Optional[int]) -> float:
    return round((cents or 0) / _CENTS_PER_YUAN, 2)


def to_price_yuan(units: Optional[int]) -> float:
    return round((units or 0) / _PRICE_UNITS, 4)


def to_qty(units: Optional[int]) -> float:
    return round((units or 0) / _QTY_UNITS, 4)


def avg_cost_yuan(cost_cents: int, qty_units: int) -> Optional[float]:
    """持仓均价（元/份）。无持仓时返回 None——「低于成本线」编码的参照不存在。"""
    if qty_units <= 0:
        return None
    # 分×10000 ÷ 100 ÷ 份额最小单位 = 元/份
    return round(cost_cents * _PRICE_UNITS / _CENTS_PER_YUAN / qty_units, 4)


@dataclass(frozen=True)
class CumDividendSeries:
    """**累积分红（每份）**的按日阶梯序列：``c(d) = acc_nav − unit_nav``。

    场外基金的分红是**离散事件**：c 在除息日跳一次、之后持平。故按日查值时取
    「不晚于该日的最后一个已知值」（前向填充）——用当天的原始值会在无净值的日子
    （节假日 / 数据缺口）退回 0，等价成本随之跌回单位口径，画出一条锯齿。

    空序列（股票 / 债券 / 未落库的基金）恒返回 0.0：等价成本退化为原值，
    调用方无需分支判断品类。
    """

    days: List[dt.date] = field(default_factory=list)
    values: List[float] = field(default_factory=list)

    def at(self, day: Optional[dt.date]) -> float:
        if day is None or not self.days:
            return 0.0
        idx = bisect_right(self.days, day) - 1
        return self.values[idx] if idx >= 0 else 0.0


EMPTY_CUM_DIVIDEND = CumDividendSeries()


def load_cum_dividend_series(db: Session, symbol: str) -> CumDividendSeries:
    """取该标的的累积分红序列（market 域会话；无记录返回空序列）。

    ``daily_worth.fund_code`` 是**裸 6 位码**（``OF.`` 前缀只是 watchlist trends
    接口的历史入参约定，见 ``core/venues.py``），与 ``product_trend._fetch_nav_series``
    同一归一规则。

    ``acc_nav`` 或 ``unit_nav`` 任一缺失的行跳过：差值算不出来时**不做猜测**，
    缺失段由前向填充沿用上一个已知值（而不是插 0）。
    """
    # 场外前缀 `OF.` 的剥离走唯一入口 `strip_exchange_prefix`（#1864）
    code = strip_exchange_prefix(symbol)
    rows = (
        db.query(DailyWorth.date, DailyWorth.acc_nav, DailyWorth.unit_nav)
        .filter(DailyWorth.fund_code == code)
        .order_by(DailyWorth.date)
        .all()
    )
    days: List[dt.date] = []
    values: List[float] = []
    for nav_date, acc_nav, unit_nav in rows:
        if acc_nav is None or unit_nav is None:
            continue
        days.append(nav_date)
        values.append(round(float(acc_nav) - float(unit_nav), 6))
    if not days:
        logger.debug(f'无累计净值序列，叠加层按原口径绘制(symbol={symbol})')
    return CumDividendSeries(days=days, values=values)


def blend_div_offset(prev_offset: float, prev_qty_units: int, added_qty_units: int, cum_dividend: float) -> float:
    """新增份额后重算「按份额加权的买入时刻累计分红」。

    ``offset = Σ(q_i · c(d_i)) / Σq_i``：等价成本 = 单位成本 + offset，而单位成本
    本身也是份额加权的结果——两者分层（offset 只随**买入**变，卖出不改变）。
    """
    total = prev_qty_units + added_qty_units
    if total <= 0:
        return 0.0
    blended = (prev_offset * prev_qty_units + cum_dividend * added_qty_units) / total
    return round(blended, 6)


def acc_value(unit_price_yuan: Optional[float], offset: float) -> Optional[float]:
    """单位净值口径的价格 → 累计净值口径的等价价格（``None`` 透传）。

    ``None`` 必须透传而不是加 0：首笔买入前没有持仓成本，那是「没有参照」，
    不是「成本 0 元」——换成 0 会在图上画出一条贴着 x 轴的假成本线，
    也会让空心编码把每个点都判成「高于成本」。
    """
    if unit_price_yuan is None:
        return None
    return round(unit_price_yuan + offset, 4)
