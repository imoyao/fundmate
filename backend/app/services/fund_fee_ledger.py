# -*- coding: utf-8 -*-
"""基金持有成本账（#1942）：赎回费阶梯 / 7 天惩罚提醒 / A-C 平衡天数 / 年度持有成本。

从 ``fund_diagnosis`` 拆出，原因仅是 services 层体量闸门（单文件 ≤800 行）；
口径纪律不变：缺费率一律 ``None``；管理费/托管费/销售服务费来自 ``fee_ratios``
（``management / custody / sales_service``，由 ``fund_fee_sync`` 从费率页同步），
缺项时如实降级，不补 0。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.coerce import iso_or_none, to_float_or_none

SOURCE_FEE = 'fee_ratios / purchase_rules / redeem_rules'


def _block(
    *,
    available: bool,
    reason: Optional[str],
    source: Optional[str],
    as_of: Optional[str],
    age_note: Optional[str],
    **payload: Any,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'available': available,
        'reason': reason,
        'source': source,
        'as_of': as_of,
        'age_note': age_note,
    }
    out.update(payload)
    return out


def _pct(rate: Optional[float]) -> Optional[float]:
    return round(rate * 100, 4) if rate is not None else None


# ── 持有成本账 ───────────────────────────────────────────────────────────


def short_term_redeem_penalty(redeem: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """持有不足 7 天的赎回费档位（半开区间 ``[start_day, end_day)`` 覆盖第 6 天）。"""
    if not redeem:
        return _block(
            available=False,
            reason='暂无赎回费率数据',
            source=SOURCE_FEE,
            as_of=None,
            age_note='费率为最近一次同步快照',
            threshold_days=7,
            rate=None,
            applies=None,
        )
    for tier in sorted(redeem, key=lambda t: t.get('start_day') or 0):
        start = tier.get('start_day') or 0
        end = tier.get('end_day')
        if start <= 6 and (end is None or end > 6):
            rate = to_float_or_none(tier.get('rate'))
            return _block(
                available=True,
                reason=None,
                source=SOURCE_FEE,
                as_of=None,
                age_note='费率为最近一次同步快照',
                threshold_days=7,
                rate=rate,
                applies=bool(rate is not None and rate > 0),
                start_day=start,
                end_day=end,
            )
    return _block(
        available=True,
        reason=None,
        source=SOURCE_FEE,
        as_of=None,
        age_note='费率为最近一次同步快照',
        threshold_days=7,
        rate=None,
        applies=False,
    )


def ac_balance_days(purchase_fee_rate: Optional[float], service_fee_annual_rate: Optional[float]) -> Optional[float]:
    """A/C 份额持有成本平衡天数：``t* = 折后申购费 / 销售服务费 × 365``。

    两个费率为同口径小数（0.015 = 1.5%）。任一缺失 / 申购费 ≤0 / 销售服务费 ≤0
    时返回 None，不补 0（无申购费通常为 C 类份额，同代码测算不适用）。
    """
    if purchase_fee_rate is None or service_fee_annual_rate is None:
        return None
    if purchase_fee_rate <= 0 or service_fee_annual_rate <= 0:
        return None
    return round(purchase_fee_rate / service_fee_annual_rate * 365, 1)


def _fee_as_of(db: Session, fund_code: str) -> Optional[str]:
    from app.domains.funds.models import FeeRatio

    value = db.query(func.max(FeeRatio.updated_at)).filter(FeeRatio.fund_code == fund_code).scalar()
    if value is None:
        return None
    return value.date().isoformat() if hasattr(value, 'date') else iso_or_none(value)


def _annual_fee_rates(db: Session, fund_code: str) -> Dict[str, float]:
    """读取管理费 / 托管费 / 销售服务费（``fee_type`` 年化小数）。

    由 ``fund_fee_sync`` 从费率页同步写入；读到才用，读不到不猜。
    """
    from app.domains.funds.models import FeeRatio

    rows = (
        db.query(FeeRatio.fee_type, FeeRatio.rate)
        .filter(
            FeeRatio.fund_code == fund_code,
            FeeRatio.fee_type.in_(['management', 'custody', 'sales_service']),
        )
        .all()
    )
    rates: Dict[str, float] = {}
    for fee_type, rate in rows:
        value = to_float_or_none(rate)
        if value is not None and fee_type not in rates:
            rates[fee_type] = value
    return rates


def _annual_cost_block(rates: Mapping[str, float]) -> Dict[str, Any]:
    management = rates.get('management')
    custody = rates.get('custody')
    sales = rates.get('sales_service')
    parts = [management, custody, sales]
    total = round(sum(parts), 6) if all(v is not None for v in parts) else None
    available = total is not None
    reason = None if available else '管理费/托管费/销售服务费未完整入库，年度持有成本无法计算'
    return _block(
        available=available,
        reason=reason,
        source=SOURCE_FEE,
        as_of=None,
        age_note='年度费率为年化小数；缺项保持 null，不补 0',
        management_fee=management,
        management_fee_pct=_pct(management),
        custody_fee=custody,
        custody_fee_pct=_pct(custody),
        sales_service_fee=sales,
        sales_service_fee_pct=_pct(sales),
        total_annual_rate=total,
        total_annual_rate_pct=_pct(total),
    )


def _first_purchase_rate(purchase: Sequence[Mapping[str, Any]]) -> Optional[float]:
    """金额下限最低的比例档费率（固定金额档不是比例，不能代入 A/C 平衡公式）。"""
    for tier in sorted(purchase, key=lambda t: t.get('start_quota') or 0):
        if tier.get('fee_amount'):
            continue
        rate = to_float_or_none(tier.get('rate'))
        if rate is not None:
            return rate
    return None


def _ac_balance_block(purchase: Sequence[Mapping[str, Any]], rates: Mapping[str, float]) -> Dict[str, Any]:
    purchase_rate = _first_purchase_rate(purchase)
    service = rates.get('sales_service')
    days = ac_balance_days(purchase_rate, service)
    available = days is not None
    if available:
        reason = None
        # `applicable` 区分「算不出来」与「本来就不成立」两件事：
        # A 类份额没有销售服务费、C 类份额没有申购费 ⇒ 公式无意义，界面上应写
        # 「不适用」而不是「—」。把两者都渲染成「—」会让人以为数据没同步
        # （2026-12-25 005827 实拍：A 类基金，销售服务费 0.00%，页面显示「—」）。
        applicable = True
    elif service is None:
        reason = '销售服务费率未入库，无法计算 A/C 份额持有成本平衡天数'
        applicable = True  # 缺数据：补上就能算
    elif service <= 0:
        reason = '该份额无销售服务费（通常为 A 类份额），A/C 平衡不适用'
        applicable = False
    elif purchase_rate is None:
        reason = '缺少申购费率档，无法计算 A/C 份额持有成本平衡天数'
        applicable = True
    elif purchase_rate <= 0:
        reason = '该份额无申购费（通常为 C 类份额），A/C 平衡不适用'
        applicable = False
    else:
        reason = '销售服务费率或申购费率不可用，无法计算 A/C 份额持有成本平衡天数'
        applicable = True
    return _block(
        available=available,
        reason=reason,
        source=SOURCE_FEE,
        as_of=None,
        age_note='按标准申购费率（未含渠道折扣）与销售服务费年率计算',
        applicable=applicable,
        purchase_fee_rate=purchase_rate,
        service_fee_annual_rate=service,
        balance_days=days,
    )


def build_fee_ledger(db: Session, fund_code: str, fee_rates: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    rates = fee_rates or {}
    purchase = sorted(rates.get('purchase') or [], key=lambda t: t.get('start_quota') or 0)
    redeem = sorted(rates.get('redeem') or [], key=lambda t: t.get('start_day') or 0)
    annual_rates = _annual_fee_rates(db, fund_code)
    has_fee = bool(purchase or redeem or annual_rates)
    return _block(
        available=has_fee,
        reason=None if has_fee else '暂无申购/赎回费率数据',
        source=SOURCE_FEE,
        as_of=_fee_as_of(db, fund_code),
        age_note='费率为最近一次同步快照；管理费/托管费/销售服务费缺项时为 null',
        purchase=purchase,
        redeem=redeem,
        short_term_redeem=short_term_redeem_penalty(redeem),
        ac_balance=_ac_balance_block(purchase, annual_rates),
        annual_cost=_annual_cost_block(annual_rates),
    )


__all__ = ['SOURCE_FEE', 'ac_balance_days', 'build_fee_ledger', 'short_term_redeem_penalty']
