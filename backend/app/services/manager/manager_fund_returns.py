# -*- coding: utf-8 -*-
"""任职基金的区间收益（近1月 / 近3月 / 近1年）——读路径独立成模块。

## 为什么单独一个模块

`services/manager/manager_profile.py` 的体量已冻结在 `scripts/guard_service_size.py`
的 `BASELINE` 里（只能降不能涨），把这段取数塞进去会直接判红。按该守卫给的正解
「新增能力放新模块」，这里只做一件事：把 `fund_risk_metrics` 的最新一行贴到
任职基金列表上。调用点仍是 `_managed_funds` 的返回处（一行，net-zero）。

## 为什么读表而不是现算

`fund_risk_metrics` 是 `daily_worth` 的可复现派生投影（按交易日落「最新一交易日
一行」），读它是一次 `IN` 查询；逐只现算要读每只基金的净值序列（N 次），而经理页
只是列表展示，不需要现算精度。

⚠️ 缺失留 ``None`` 而不是 ``0``：#2284 之前的旧行三列为 NULL，写 0 会被读成
「不涨不跌」，那是编造。前端据 ``null`` 降级「—」。
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

#: 贴上列表的区间收益列（顺序即取值顺序，与下单查询保持一致）
PERIOD_RETURN_KEYS = ('ret_1m', 'ret_3m', 'ret_1y')


def attach_period_returns(db: Session, items: List[Dict[str, Any]]) -> None:
    """原地给 ``items`` 补 ``ret_1m / ret_3m / ret_1y``（缺失为 ``None``）。

    同一基金可能有多行历史 ⇒ ``order_by(as_of desc)`` 后首次命中即最新；
    用 ``setdefault`` 而不是覆盖，避免后到的旧行盖掉新行。
    """
    codes = [i['fund_code'] for i in items if i.get('fund_code')]
    if not codes:
        return
    from app.domains.funds.models import FundRiskMetrics

    rows = (
        db.query(
            FundRiskMetrics.fund_code,
            FundRiskMetrics.ret_1m,
            FundRiskMetrics.ret_3m,
            FundRiskMetrics.ret_1y,
        )
        .filter(FundRiskMetrics.fund_code.in_(codes))
        .order_by(FundRiskMetrics.fund_code, FundRiskMetrics.as_of.desc())
        .all()
    )
    latest: Dict[str, Any] = {}
    for code, *values in rows:
        latest.setdefault(code, values)
    for item in items:
        values = latest.get(item.get('fund_code') or '') or (None, None, None)
        for key, value in zip(PERIOD_RETURN_KEYS, values):
            item[key] = float(value) if value is not None else None


def managed_funds_payload(db: Session, total: int, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """组 `_managed_funds` 的返回信封，顺带补齐区间收益与「现状三列」。

    ⚠️ 之所以由本模块组装信封：`manager_profile.py` 的体量已冻结
    （`guard_service_size.BASELINE`：lines ≤ 375 / max_func ≤ 104），
    在那里多写一行都会被判红。把「加几行」换成「换一行调用」是净零的合法做法。

    ⚠️ 也因此本模块兼任**列表附加列的挂点**：区间收益（`attach_period_returns`）与
    类型/规模/仓位（`manager_fund_facts.attach_fund_facts`，#4040）都从这里贴上去，
    而不是各自去改已冻结的 `manager_profile`。

    ``active_in_list`` 照旧只统计**已列出的 limit 条**（不是全量在任数）：
    有 42 只基金、返 20 条时，「在任 2 只」若按全量统计会与列表自相矛盾。
    """
    from app.services.manager.manager_fund_facts import attach_fund_facts  # noqa: PLC0415 - 避免循环导入

    attach_period_returns(db, items)
    attach_fund_facts(db, items)
    return {
        'total': total,
        'active_in_list': sum(1 for i in items if i['is_active'] is True),
        'items': items,
    }


__all__ = ['PERIOD_RETURN_KEYS', 'attach_period_returns', 'managed_funds_payload']
