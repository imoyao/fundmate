# -*- coding: utf-8 -*-
"""单只基金规模的季报兜底与按需补数（详情页「基金资料」规模格）。

`funds.scale` 是「最近总份额 × 单位净值」的当期估算，全市场规模榜（新浪）只覆盖约
1/4 的基金（实测 6699/26938，005827 就不在榜内）⇒ 为空不等于没同步。退到本地季报
期末净资产（`fund_scale_history` 最新一期，同一 unit 亿元），并只在退档时给出报告期
`scale_as_of`——季报值不标日期比空着更误导。两处都没有时按需触发一次后台补数
（30 分钟去重，读请求不等待）。

与 `services/manager/manager_fund_facts.py` 共用同一套「估算优先、季报兜底、带报告期」
口径与 `_latest_quarter_assets` / `_iso`，避免详情页与经理任职基金表出现两套规模分母。
"""

from __future__ import annotations

from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.services.manager.manager_fund_facts import _iso, _latest_quarter_assets


def resolve_scale(db: Session, fund_code: str, scale: Optional[float]) -> Tuple[Optional[float], Optional[str]]:
    """返回 `(规模亿元, 报告期 ISO 日期)`；估算口径无报告期给 None。"""
    if scale is not None:
        return float(scale), None
    quarter = _latest_quarter_assets(db, [fund_code]).get(fund_code)
    if quarter and quarter[0] is not None:
        return float(quarter[0]), _iso(quarter[1])
    # 两处都没有 ⇒ 按需补一次规模史（后台线程、30 分钟去重；同 fund_scale_on_demand）
    from app.services.fund.fund_scale_on_demand import maybe_trigger_scale_backfill  # noqa: PLC0415

    maybe_trigger_scale_backfill(fund_code, 0)
    return None, None


__all__ = ['resolve_scale']
