# -*- coding: utf-8 -*-
"""任职基金的三个「现状」列：类型 / 规模 / 股票仓位（#4040）。

## 为什么单独成模块

`services/manager/manager_profile.py` 的体量已顶满 `scripts/guard_service_size.py` 的基线
（373 行，只减不增），`manager_fund_returns.py` 是它旁边那个「贴附加列」的挂点
（`managed_funds_payload`）。本模块只做一件事：把三列贴到已构造好的 `items` 上，
调用点仍是 `managed_funds_payload` 里的一行。

## 数据来源与口径（三列都用**本地库**，本页不新增任何逐行上游请求）

| 列 | 主源 | 兜底 | 缺失 |
|---|---|---|---|
| 类型 | `fund_types.name`（经 `funds.fund_type_id`） | — | `null` |
| 规模 | `funds.scale`（**当前估算**：最近总份额 × 单位净值） | `fund_scale_history.net_assets`（季报期末净资产，带报告期） | `null` |
| 股票仓位 | `funds.equity_position`（% ，带 `equity_position_period`） | — | `null` |

两个「别弄错」：

1. **规模的两个源不等价**。`funds.scale` 是当前估算、无报告期；`fund_scale_history.net_assets`
   是季报披露的期末净资产。同一只基金两者实测差 2~15%（例：000960 估算 31.75 亿 vs 季报
   38.00 亿）。故本模块**优先估算**（回答「现在多大」），兜底季报时把 `scale_as_of` 一并
   给出来，让前端标注「这是哪个报告期的数」。**不可**把两者混成一个无出处的数字。
2. **`equity_position = 0.0` 是真实值，不是缺失**。债基/货基确实 0 仓位（真库实测 000950
   为 0.0）。只有 `None` 才降级为「—」——把 0 显示成「—」会让「零仓位」看起来像「没数据」。

## 真库覆盖率（2026-12-24 抽样，样本 = 热集 379 位经理的 591 条在管基金）

| 列 | 有值 | 占比 |
|---|---|---|
| 规模（估算 ∪ 季报兜底） | 343 | **58%** |
| 股票仓位 | 236 | **40%** |
| 类型 | 364 | **62%** |

卡面原写「`equity_position` 仅 0.9%」——那是**全库 26938 只基金**的分母（含大量未采集的
长尾）。按经理页真实会被打开的那批基金算，仓位覆盖 40%，够撑一列；缺的那六成如实显示「—」。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session


def _iso(value: Any) -> Optional[str]:
    """`date` / 字符串统一成 `YYYY-MM-DD`（SQLite 读回可能是 str）。"""
    if value is None:
        return None
    return value.isoformat()[:10] if hasattr(value, 'isoformat') else str(value)[:10]


def _latest_quarter_assets(db: Session, codes: List[str]) -> Dict[str, tuple]:
    """每只基金**最近一期季报**的期末净资产 → `{code: (net_assets, report_date)}`。"""
    from app.domains.funds.models import FundScaleHistory  # noqa: PLC0415 - 与调用点同理由（惰性）

    rows = (
        db.query(FundScaleHistory.fund_code, FundScaleHistory.net_assets, FundScaleHistory.report_date)
        .filter(FundScaleHistory.fund_code.in_(codes), FundScaleHistory.net_assets.isnot(None))
        .order_by(FundScaleHistory.fund_code, FundScaleHistory.report_date.desc())
        .all()
    )
    latest: Dict[str, tuple] = {}
    for code, assets, report_date in rows:
        # 同 `attach_period_returns` 的口径：ordering 已降序，首次命中即最新
        latest.setdefault(code, (assets, report_date))
    return latest


def attach_fund_facts(db: Session, items: List[Dict[str, Any]]) -> None:
    """原地给 ``items`` 补 `fund_type / scale / scale_as_of / equity_position / equity_position_period`。

    缺失一律 ``None``（前端显示「—」），**不用 0 顶替**——见模块 docstring 第 2 条。
    """
    codes = [i['fund_code'] for i in items if i.get('fund_code')]
    if not codes:
        return
    from app.domains.funds.models import Fund, FundType  # noqa: PLC0415 - 保持顶层轻量

    rows = (
        db.query(
            Fund.fund_code,
            Fund.fund_type_id,
            Fund.scale,
            Fund.equity_position,
            Fund.equity_position_period,
        )
        .filter(Fund.fund_code.in_(codes))
        .all()
    )
    type_ids = {row[1] for row in rows if row[1] is not None}
    type_names: Dict[int, str] = {}
    if type_ids:
        type_names = {
            tid: name for tid, name in db.query(FundType.id, FundType.name).filter(FundType.id.in_(type_ids)).all()
        }

    quarter = _latest_quarter_assets(db, codes)

    facts: Dict[str, Dict[str, Any]] = {}
    for code, type_id, scale, equity, equity_period in rows:
        quarter_assets, quarter_date = quarter.get(code, (None, None))
        # 估算优先（回答「现在多大」）；没有估算才用季报，并带上报告期
        if scale is not None:
            value, as_of = float(scale), None
        elif quarter_assets is not None:
            value, as_of = float(quarter_assets), _iso(quarter_date)
        else:
            value, as_of = None, None
        facts[code] = {
            'fund_type': type_names.get(type_id) if type_id is not None else None,
            'scale': value,
            'scale_as_of': as_of,
            'equity_position': float(equity) if equity is not None else None,
            'equity_position_period': equity_period,
        }

    empty = {
        'fund_type': None,
        'scale': None,
        'scale_as_of': None,
        'equity_position': None,
        'equity_position_period': None,
    }
    for item in items:
        item.update(facts.get(item.get('fund_code') or '', empty))


__all__ = ['attach_fund_facts']
