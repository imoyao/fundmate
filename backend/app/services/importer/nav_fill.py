# -*- coding: utf-8 -*-
"""导入期「成交净值」的取值口径：成交净值必然落在确认日**或之前**。

## 为什么需要这一层

场外基金是 T 日下单、T+1 确认份额，券商导出的表格普遍**只给确认日**
（天天基金「对账单查询」表格里就只有「确认日期」一列）。而同一行的
「确认净值」其实是 **T 日成交净值**——拿真实数据反推（金额 ÷ 份额）可见：

| 基金 | 确认日 | 份额 | 金额 | 金额 ÷ 份额 | 官方净值命中 |
|---|---|---|---|---|---|
| 014330 | 2023-03-13（周一） | 43.8800 | 40.88 | 0.9316 | 03-10（周五）= 0.9316 |
| 014330 | 2023-03-20（周一） | 10.7900 | 10.00 | 0.9268 | 03-17（周五）= 0.9270 |
| 014330 | 2023-03-30（周四） | 10.9700 | 10.00 | 0.9116 | 03-29（周三）= 0.9117 |

确认日当天的官方净值（0.9345 / 0.9200 / 0.9152）三笔**全部对不上**。

所以「用 confirm_date 精确查净值」这个做法，在缺净值或缺份额的行上必然取到
T+1 的净值，份额随之算错（上例 43.88 会被算成 43.74），且这个错误看起来完全
合理——它不会抛异常，只会让成本与收益悄悄偏一点。本模块把口径收成一处。

## 口径与边界

1. 取 **严格早于确认日的最近一个有净值的交易日**。确认日是份额登记日（T+1），
   成交净值在 T 日；取「≤ 确认日」会在确认日当天有净值时取回 T+1 的净值，
   份额随之算错。**边界**：T+0 确认的品种（部分货基）与 T+n（QDII）不适用，
   这两类要么自带净值、要么落在本函数之外（货基已归 ``money_fund``）；
2. 限制回看窗口 ``max_lag_days``：数据缺口时**不许**静默取到几个月前的净值——
   宁可返回空、让用户自己补，也不制造一条看起来合理的错误记录；
3. **只读本地库，不联网**。导入走的是请求级事务，外部调用会把写锁占到大半分钟
   （见 ``docs/spec`` 里请求级事务的教训）；而且「库里没净值」本身是数据质量
   问题，不该在导入时用另一次网络请求掩盖。

## 三件套补齐（``fill_missing_nav_and_shares``）

券商截图普遍只给「金额 / 份额」里的**一个**，净值一律不给（国泰「交易明细」：
买入给金额、取出给份额且标「金额待确认」）。三者互为 ``金额 = 份额 × 净值``，
故拿到成交净值后缺哪个补哪个：缺份额按 ``金额 ÷ 净值``、缺金额按 ``份额 × 净值``。
不补的后果不是「少一列」，而是整行不可用 —— 用户得对着截图逐个手填，
截图导入也就失去意义（2026-12-08 反馈的正是这个现象）。
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.core.symbol_utils import strip_exchange_prefix
from app.domains.funds.models import DailyWorth

# 回看窗口（自然日）：覆盖春节/国庆长假 + 几个周末仍有余量。
# 超过这个跨度还找不到净值，说明该基金这段区间没有净值数据，属于缺口而非滞后。
DEFAULT_MAX_LAG_DAYS = 10
# 份额精度：与项目最小单位（份 × 10000）对齐；金额精度：分
SHARE_QUANT = Decimal('0.0000')
AMOUNT_QUANT = Decimal('0.01')


def navs_on_or_before(
    db: Session,
    fund_codes: List[str],
    target_date: Optional[date],
    *,
    max_lag_days: int = DEFAULT_MAX_LAG_DAYS,
) -> Dict[str, Tuple[Decimal, date]]:
    """按基金代码取「**早于** ``target_date`` 的最近一个交易日净值」。

    ``target_date`` 传确认日：返回的是成交日（T 日）的净值，不是确认日当天的。
    返回 ``{fund_code: (unit_nav, nav_date)}``；窗口内无净值的基金**直接缺席**
    （调用方据此留空，不得回落到「目标日精确匹配」——那正是本模块要消灭的口径）。

    **入参 symbol 允许是场内形态**（``SZ161725`` / ``510300.SH``）：``daily_worth.fund_code``
    恒存裸 6 位码（``core/venues`` 的存储约定），故查询键统一剥前缀、返回键仍用**调用方给的原值**。
    不剥前缀的后果是 `fund_code IN ('SZ161725')` 永远零命中——而它不抛异常、只是静默留空，
    AI 截图导入（catalog 把 16x LOF 按场内归一成 `SZ161725`）因此 100% 补不上净值。

    为什么按 (fund_code, max(date)) 分组再回连，而不是 ``ORDER BY date DESC LIMIT 1``
    逐只查：导入一次常有几十只基金，逐只查是 N 次往返；分组子查询一次拿全。
    """
    codes = [c for c in (fund_codes or []) if c]
    if not codes or target_date is None:
        return {}

    # symbol → 裸码的分组：同一只基金可能同时以「裸码」与「带前缀」两种写法传入
    symbols_by_code: Dict[str, List[str]] = {}
    for symbol in codes:
        symbols_by_code.setdefault(strip_exchange_prefix(symbol), []).append(symbol)

    floor = target_date - timedelta(days=max_lag_days)
    latest = (
        db.query(
            DailyWorth.fund_code.label('fund_code'),
            func.max(DailyWorth.date).label('nav_date'),
        )
        .filter(
            DailyWorth.fund_code.in_(list(symbols_by_code)),
            # **严格小于**确认日：确认日是份额登记日（T+1），成交净值在 T 日。
            # 用 `<=` 会在确认日当天有净值时取回确认日本身——那正是要消灭的口径。
            DailyWorth.date < target_date,
            DailyWorth.date >= floor,
        )
        .group_by(DailyWorth.fund_code)
        .subquery()
    )
    rows = (
        db.query(DailyWorth.fund_code, DailyWorth.unit_nav, DailyWorth.date)
        .join(
            latest,
            and_(
                DailyWorth.fund_code == latest.c.fund_code,
                DailyWorth.date == latest.c.nav_date,
            ),
        )
        .all()
    )

    result: Dict[str, Tuple[Decimal, date]] = {}
    for code, raw_nav, nav_date in rows:
        # 净值列可空（历史脏数据存在 NULL）：空值/非正数一律当缺失，不猜
        try:
            nav = Decimal(str(raw_nav))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if nav <= 0:
            continue
        for symbol in symbols_by_code.get(code, ()):
            result[symbol] = (nav, nav_date)
    return result


def fill_missing_nav_and_shares(db: Session, records: List) -> int:
    """就地补齐 ``StandardTransactionRecord`` 的三件套，返回被补到净值的行数。

    只处理「场外基金 + 有确认日 + 三件套缺其一」的行；净值取 :func:`navs_on_or_before`
    （成交净值在确认日之前）。折算方向**以金额为准**：有金额就按 ``金额 ÷ 净值`` 定份额
    （份额列常是 2 位截断值），只有份额时（赎回/取出「金额待确认」）才按 ``份额 × 净值`` 定金额。
    缺净值又不在回看窗口内的行原样留空，交用户补填（见模块头第 2 条）。
    """
    needed = [
        r
        for r in records
        if r.asset_type == 'fund' and r.symbol and r.confirm_date and (not r.nav or not r.shares or not r.amount)
    ]
    if not needed:
        return 0

    # 按确认日分组批量查：一次导入常有几十只基金，逐只查是 N 次往返
    date_groups: Dict[date, set] = {}
    for r in needed:
        date_groups.setdefault(r.confirm_date, set()).add(r.symbol)

    filled = 0
    for confirm_date, symbols in date_groups.items():
        nav_map = navs_on_or_before(db, list(symbols), confirm_date)
        for r in needed:
            hit = nav_map.get(r.symbol) if r.confirm_date == confirm_date else None
            if not hit:
                continue
            r.nav = hit[0].quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
            if r.amount and r.amount > 0:
                r.shares = (r.amount / r.nav).quantize(SHARE_QUANT, rounding=ROUND_HALF_UP)
            elif r.shares and r.shares > 0:
                # 只给了份额（赎回/取出「金额待确认」）→ 金额按份额 × 成交净值补
                r.amount = (r.shares * r.nav).quantize(AMOUNT_QUANT, rounding=ROUND_HALF_UP)
            r.is_calculated = True
            filled += 1
    return filled


__all__ = ['DEFAULT_MAX_LAG_DAYS', 'fill_missing_nav_and_shares', 'navs_on_or_before']
