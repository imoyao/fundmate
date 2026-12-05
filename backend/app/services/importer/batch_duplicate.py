# -*- coding: utf-8 -*-
"""批次内「同日 / 同标的 / 同额」重复标注：只提醒，不拦截。

## 为什么不是拦截

同一天在同一账户对同一只基金分两笔等额申购是**真实会发生的**：限购拆单、
定额分批、一笔普通申购一笔定投，都会在账单上留下「同日同标同额」的两行。
把这条判据当铁律拦掉，等于静默吃掉一笔真账——用户只看到「导入 N 条、跳过
M 条」，却不知道少的是哪一笔。

两种错法的代价不对称：**漏提醒** ⇒ 用户自己对着账单核一遍；**误拦** ⇒
账少了且不可见。所以这里只写 ``duplicate_warning``（人可读提示 + 批内行号），
**绝不碰 ``is_duplicate``**——那个字段在 ``orchestrator_commit`` 里是「跳过
不落库」的意思，写上就等于替用户删了一笔。

重复行仍会正常导入；要删哪一行由用户自己在预览里决定。

## 判据

同账户（``ledger_id``，缺则用账户名）+ 同标的 + 同方向 + 同日
（``confirm_date`` 优先，缺失退 ``trade_date``）+ 金额相等（精确到分）。

一对一**不消费**：同批 3 行相同 ⇒ 第 2、3 行都指向第 1 行——都摆出来让用户
自己判断，比「只提示一次、剩下一律放过」更接近人工核对的方式。

边界：``error`` 行不参与（它本来就不会落库）；缺日期 / 缺金额 / 缺方向的行
不参与（判据不足时宁可不提示，也不制造噪声）。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from app.domains.transactions.dates import as_day

_CENT = Decimal('0.01')


def _row_day(row: Dict[str, Any]) -> Optional[date]:
    """预览行的「有效日」：确认日优先（份额与资金真正落定的事实），其次申请日。"""
    return as_day(row.get('confirm_date')) or as_day(row.get('trade_date'))


def _row_amount(row: Dict[str, Any]) -> Optional[Decimal]:
    """金额（元）精确到分；脏值当缺失——判重不该把导入打挂。"""
    value = row.get('amount')
    if value in (None, ''):
        return None
    try:
        return Decimal(str(value)).quantize(_CENT)
    except (InvalidOperation, ValueError, ArithmeticError):
        return None


def _row_key(row: Dict[str, Any]) -> Optional[Tuple[str, str, str, date, Decimal]]:
    """分组键：账户 / 标的 / 方向 / 日 / 金额，任一缺失即不参与判定。"""
    account = row.get('ledger_id') or str(row.get('account_name') or '').strip()
    symbol = str(row.get('symbol') or '').strip().upper()
    op_type = str(row.get('op_type') or '').strip().lower()
    day = _row_day(row)
    amount = _row_amount(row)
    if not account or not symbol or not op_type or day is None or amount is None:
        return None
    return str(account), symbol, op_type, day, amount


def mark_batch_duplicates(rows: List[Dict[str, Any]]) -> int:
    """就地打 ``duplicate_warning`` / ``duplicate_of_row``，返回标注条数。

    行号是 1-based 的**批内序号**（与前端表格首列一致），便于用户直接定位。
    """
    first_seen: Dict[Tuple[str, str, str, date, Decimal], int] = {}
    marked = 0
    for index, row in enumerate(rows, start=1):
        if row.get('error'):
            continue
        key = _row_key(row)
        if key is None:
            continue
        first = first_seen.get(key)
        if first is None:
            first_seen[key] = index
            continue
        row['duplicate_warning'] = (
            f'与第 {first} 行同账户、同标的、同日（{key[3].isoformat()}）、同金额（{key[4]} 元）'
            '——若确实是两笔独立交易可直接导入；若为同一次导入的重复行，请删掉多出来的那一行'
        )
        row['duplicate_of_row'] = first
        marked += 1
    return marked
