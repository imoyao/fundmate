# -*- coding: utf-8 -*-
"""导入期「金额 ÷ 份额 ⇒ 成交净值」的三值自洽校验。

## 为什么需要这一层

券商导出的表格里，同一笔申购有三个独立来源的数字：确认金额、确认份额、确认净值。
它们本应满足 ``金额 ≈ 份额 × 净值``，实际却常对不上，原因有两类，性质完全不同：

**（一）源列精度不足 —— 正常，该修。**

天天基金「对账单查询」的「确认净值」列只给到 **2 位小数**，而同一行的确认份额是
官方值（2 位）。拿真实数据看：

| 基金 | 确认金额 | 确认份额 | CSV 净值 | 金额 ÷ 份额 | 官方 4 位净值 |
|---|---|---|---|---|---|
| 014330 | 40.88 | 43.8800 | 0.9300 | **0.9316** | 0.9316 |
| 016600 | 10.88 | 3.6400 | 2.9900 | **2.9890** | 2.9890 |
| 017518 | 14.21 | 8.6800 | 1.6400 | **1.6371** | 1.6370 |

2 位截断的相对误差上限是 ``0.005 / nav``：净值 0.9 元的基金可达 0.55%，3 元的只有
0.17%——所以「低价基金偏差大」是数学必然，不是数据坏了。但这条偏差会一路渗进
成本：``_build_import_data`` 把 nav 直接当 ``avg_price``，于是持仓成本被系统性低估
（014330 库里 avg_price=1.17，真实加权成本 1.1739）。

反推值 ``金额 ÷ 份额`` 的精度只受份额列限制（``0.01 / shares``），在份额 ≥ 10 份时
优于 0.1%，**严格好于 2 位净值**。故容差内的行一律用反推值提升精度。

**（二）三值真矛盾 —— 异常，该报。**

列错位、金额误含手续费、份额含了红利再投、OCR 认错一位数字……这类偏差是数量级的，
必须让用户看见。判据取「理论上限的 2 倍」：给小基金留一倍余量，避免正常行刷屏。

## 与 import_hash 的先后顺序（重要）

``compute_record_hash`` 的指纹含 nav（``f'{float(nav):.4f}'``）。本模块**必须**在
哈希算完之后才改 nav，否则同一份 CSV 重导会算出新指纹、被当成新行重复入库——
而库里历史数据的指纹是按 2 位 nav 算的，一旦漂移就再也对不上。故调用点固定在
``_rows_from_records`` 里「算 hash」与「构造预览行」之间。

## 边界

1. ``is_calculated=True`` 的行直接跳过：它的 shares 本就是 ``amount / nav`` 算出来的，
   再反推一遍只是恒等式，没有校验信息量；
2. 只在容差内**提精度**，不改变数值方向；超容差时**不动 nav**，只标注 ``nav_warning``
   交用户核对——猜错了比不改更糟；
3. 货基（净值恒 1）也纳入：反推恒得 1.0000，无损；但它的「收益」行 shares=0，
   由前置条件自然跳过。
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional

from app.services.common.import_records import StandardTransactionRecord

# 「确认净值」列普遍只到 2 位 ⇒ 单项绝对误差 ≤ 0.005 元
NAV_QUOTE_STEP = Decimal('0.005')
# 「确认份额」列普遍到 0.01 份 ⇒ 单项绝对误差 ≤ 0.01 份
SHARE_QUOTE_STEP = Decimal('0.01')
# 真矛盾的门槛 = 理论上限 × 2（留一倍余量，正常行不刷屏）
TOLERANCE_FACTOR = Decimal('2')
# 净值落库精度：与 positions.avg_price / transactions.price 的 0.0001 元单位对齐
NAV_QUANT = Decimal('0.0001')

# 参与校验的资产类型。货基净值恒 1，反推无损；其余（股票/债券/现金）净值列语义不同，不碰。
_CONSISTENCY_ASSET_TYPES = frozenset({'fund', 'money_fund'})


def implied_nav(amount: Optional[Decimal], shares: Optional[Decimal]) -> Optional[Decimal]:
    """反推成交净值 = 金额 ÷ 份额；任一缺失/非正时返回 None。

    调用方拿 None 即「这一行没有校验条件」，**不得**回落到源列净值去猜。
    """
    if not amount or not shares:
        return None
    if amount <= 0 or shares <= 0:
        return None
    return amount / shares


def tolerance_ratio(nav: Decimal, shares: Decimal) -> Decimal:
    """容许的相对偏差：两个源列各自精度的相对化之和，再乘容差倍数。

    ``nav`` 越小、``shares`` 越小，容许偏差越大——这是精度决定的，不是放宽标准。
    """
    if nav <= 0 or shares <= 0:
        return Decimal('0')
    return TOLERANCE_FACTOR * (NAV_QUOTE_STEP / nav + SHARE_QUOTE_STEP / shares)


def _fmt_money(value: Decimal) -> str:
    return f'{value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)}'


def _fmt_shares(value: Decimal) -> str:
    return f'{value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)}'


def reconcile_amount_share_nav(records: List[StandardTransactionRecord]) -> int:
    """就地校正 nav 精度 / 标注真矛盾，返回被标注（超容差）的行数。

    三条处置路径：

    - **基准线缺失**（nav 为空/非正，而 amount、shares 齐全）⇒ 用反推值补上，
      ``nav_basis='implied'``；
    - **容差内**（源列精度不足）⇒ 用反推值提升到 4 位，``nav_basis='implied'``；
      数值改动幅度受容差约束，不会掩盖方向性错误；
    - **超容差**（三值真矛盾）⇒ **不动 nav**，写 ``nav_warning`` 供预览页展示，
      计入返回的行数。
    """
    flagged = 0
    for rec in records:
        if rec.error or rec.asset_type not in _CONSISTENCY_ASSET_TYPES:
            continue
        # shares 本身就是推算值 ⇒ 反推只是恒等式，无校验信息量
        if rec.is_calculated:
            continue

        implied = implied_nav(rec.amount, rec.shares)
        if implied is None:
            continue
        implied_q = implied.quantize(NAV_QUANT, rounding=ROUND_HALF_UP)

        if not rec.nav or rec.nav <= 0:
            rec.nav = implied_q
            rec.nav_basis = 'implied'
            continue

        nav = rec.nav
        rel = abs(implied - nav) / implied
        tol = tolerance_ratio(nav, rec.shares)

        if rel <= tol:
            # 源列精度不足：提精度，但不改数值方向（Δ 已受 tol 约束）
            if implied_q != nav.quantize(NAV_QUANT, rounding=ROUND_HALF_UP):
                # #3565 溯源：先记下被覆盖前的源列净值（2 位原值），落 extra 供核对
                rec.nav_source = nav
                rec.nav = implied_q
                rec.nav_basis = 'implied'
            continue

        # 超容差：保留源列值，让用户拿三个数字自己判断哪个错了
        rec.nav_warning = (
            f'金额 {_fmt_money(rec.amount)} ÷ 份额 {_fmt_shares(rec.shares)} 得净值 {implied_q}，'
            f'与确认净值 {nav.quantize(NAV_QUANT, rounding=ROUND_HALF_UP)} 相差 {rel:.2%}，'
            f'超出容差 {tol:.2%}，请核对金额 / 份额 / 净值'
        )
        flagged += 1
    return flagged


__all__ = [
    'NAV_QUOTE_STEP',
    'SHARE_QUOTE_STEP',
    'TOLERANCE_FACTOR',
    'implied_nav',
    'reconcile_amount_share_nav',
    'tolerance_ratio',
]
