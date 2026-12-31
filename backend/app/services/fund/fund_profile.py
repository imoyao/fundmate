# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/10/9
# File : fund_profile.py
# app/services/fund/fund_profile.py
"""基金资料聚合（#1968 · 产品详情页基金详情区块）。

为什么需要这个聚合函数（issue 的硬规则「拼不出首屏就在本卡内补端点」）：

- **日涨跌**：funds 域无端点直接给，须由「最近两日单位净值」算出；照搬前端拼装就是两次串行请求（``?date=`` 当日 + 前一日），首屏被拉长；
- **基金经理**：funds 域无「某只基金的经理」端点（``managers/search`` 按姓名模糊搜），但 ``fund_managers`` 关联表含代表作标记、``manager_tenures`` 含任期，故经 join 取经理；
- 费率虽有 ``/api/funds/<code>/fee-rates/``，但与净值/经理分属不同步的请求。
故此处**一次查完**并返回；字段缺失一律返回 ``None`` 由前端降级为「—」，不编造占位值。**两处按需写库**：基础行（无 funds 行会 404）与公司均单只回填、失败静默；``allow_backfill=False`` 时都不写库、不出网。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.data_sources import FUND_NAV_SOURCE_LABEL
from app.services.fund.fund_company_backfill import ensure_fund_company
from app.services.fund.fund_detail_pending import profile_backfill_pending
from app.services.fund.fund_profile_on_demand import safe_ensure_fund_base_row
from app.services.fund.fund_scale_fallback import resolve_scale
from app.services.manager.manager_representative import mark_representatives


def _latest_two_navs(db: Session, fund_code: str) -> List[Any]:
    """最近两条单位净值（倒序：第 0 条是最新）。"""
    from app.domains.funds.models import DailyWorth

    return (
        db.query(DailyWorth.date, DailyWorth.unit_nav)
        .filter(DailyWorth.fund_code == fund_code, DailyWorth.unit_nav.isnot(None))
        .order_by(DailyWorth.date.desc())
        .limit(2)
        .all()
    )


def _change_pct(latest: Optional[float], prev: Optional[float]) -> Optional[float]:
    """日涨跌（%）。前一日缺失或为 0 时返回 None——不返回 0，避免「没数据」被读成「没涨」。"""
    if latest is None or not prev:
        return None
    return round((latest - prev) / prev * 100, 2)


def _managers_of(db: Session, fund) -> List[Dict[str, Any]]:
    """**现任**基金经理（任期见 manager_tenures；无任期行退回全量关联），按姓名排序。"""
    from app.domains.funds.models import FundManager, Manager
    from app.services.manager.fund_current_managers import current_manager_ids

    current_ids = current_manager_ids(db, fund.id)
    rows = (
        db.query(Manager, FundManager.is_classic)
        .join(FundManager, FundManager.mgr_id == Manager.id)
        .filter(FundManager.fund_id == fund.id)
        .all()
    )
    managers = [
        {
            'mgr_code': mgr.mgr_code,
            'name': mgr.name,
            'fund_code': fund.fund_code,
            'company': getattr(getattr(mgr, 'company', None), 'name', None),
            'appointment_date': mgr.appointment_date.isoformat() if mgr.appointment_date else None,
            'is_classic': bool(is_classic),
        }
        for mgr, is_classic in rows
        if current_ids is None or mgr.id in current_ids
    ]
    managers.sort(key=lambda m: m['name'] or '')
    return mark_representatives(db, managers)


def _fee_rates_of(db: Session, fund_code: str) -> Optional[Dict[str, Any]]:
    """费率（申购/赎回阶梯 + A/C 平衡天数）；取不到时返回 None，由前端降级为「—」。"""
    from app.services.fund.fund_fee_ledger import build_fee_ledger
    from app.services.fund.fund_service import FundService

    rates = None
    try:
        rates = FundService.get_fund_fee_rates(db, fund_code)
        if rates is not None:
            ledger = build_fee_ledger(db, fund_code, rates)
            ac = ledger.get('ac_balance') or {}
            rates['ac_balance_days'] = ac.get('balance_days')
            rates['ac_balance_reason'] = ac.get('reason')
    except Exception:  # noqa: BLE001 — 费率是补充信息，缺它不该让整个资料不可用
        pass
    return rates


def _company_or_none(db: Session, code: str, allow_backfill: bool) -> Optional[str]:
    """按需回填基金公司；``allow_backfill=False``（工具路径）不写库、不出网，直接回 None。"""
    return ensure_fund_company(db, code) if allow_backfill else None


def build_fund_profile(db: Session, fund_code: str, *, allow_backfill: bool = True) -> Optional[Dict[str, Any]]:
    """一次拼出单只基金的资料（首屏四项 + 费率 / 经理 / 类型 / 规模）。

    Args:
        allow_backfill: ``False`` 时跳过「基金公司」回填——工具路径须纯只读（不写库不出网）。
    Returns:
        资料 dict；**基金不存在时返回 None**（由调用方转 404）。
    """
    from app.domains.funds.models import Fund

    code = (fund_code or '').strip()
    if not code:
        raise ValueError('缺少 fund_code')

    safe_ensure_fund_base_row(db, code, enabled=allow_backfill)  # 首访建行；只读路径跳过
    fund = db.query(Fund).filter(Fund.fund_code == code).first()
    if fund is None:
        return None

    navs = _latest_two_navs(db, code)
    latest_date, latest_nav = navs[0] if navs else (None, None)
    prev_date, prev_nav = navs[1] if len(navs) >= 2 else (None, None)
    latest_nav = float(latest_nav) if latest_nav is not None else None
    prev_nav = float(prev_nav) if prev_nav is not None else None

    # 冷基金净值缺失（#4313）：回补在途则透出 nav_pending；只读工具路径不出网恒 False
    nav_pending = profile_backfill_pending(db, code, navs_missing=not navs) if allow_backfill else False

    company = getattr(fund, 'company', None)
    fund_type = getattr(fund, 'fund_type', None)
    variety = getattr(fund, 'variety', None)

    scale_value, scale_as_of = resolve_scale(db, code, fund.scale)

    profile = {
        'fund_code': fund.fund_code,
        'name': fund.name,
        'full_name': fund.full_name,
        # 类型标签直接用后端中文名（小类 / 大类），前端不另建映射表
        'fund_type': getattr(fund_type, 'name', None),
        'fund_variety': getattr(variety, 'name', None),
        'company': getattr(company, 'name', None),
        # 首屏三项：单位净值 + 净值日期 + 日涨跌
        'unit_nav': latest_nav,
        'nav_date': latest_date.isoformat() if latest_date else None,
        'prev_unit_nav': prev_nav,
        'prev_nav_date': prev_date.isoformat() if prev_date else None,
        'change_pct': _change_pct(latest_nav, prev_nav),
        # #4313：True = 净值后台回补在途，前端对净值/日涨跌做局部轮询
        'nav_pending': nav_pending,
        # 资料项
        'scale': scale_value,
        # 退档到季报期末净资产时给出报告期（ISO 日期）；`funds.scale` 当期值时为 None
        'scale_as_of': scale_as_of,
        # 股票仓位 = 行业配置合计、直持股票（ETF 联接仅 ≈2%，data-model §5.16）；无源保持 None
        'equity_position': float(fund.equity_position) if fund.equity_position is not None else None,
        'equity_position_period': fund.equity_position_period,
        'create_time': fund.create_time.isoformat() if fund.create_time else None,
        'risk_level': fund.risk_level,
        'benchmark': fund.benchmark,
        # 晨星 3 年期星级（#1440）：东财评级总汇页（晨星授权），与净值/费率链路非同口径故不并入 source，前端自标机构与期限；
        # 缺失 = 无评级（货基/新基金常态），不是采集失败，给 None 显示「—」，不猜 0。
        'morningstar_rating': fund.morningstar_rating,
        'morningstar_rating_delta': fund.morningstar_rating_delta,
        'morningstar_rating_asof': (fund.morningstar_rating_asof.isoformat() if fund.morningstar_rating_asof else None),
        'managers': _managers_of(db, fund),
        'fee_rates': _fee_rates_of(db, code),
        # 数据来源（#1969）：净值 / 费率 / 基础资料整条链路都走天天基金（东方财富），
        # 脚注要说站点名而不是 daily_worth / funds 这些表名
        'source': FUND_NAV_SOURCE_LABEL,
    }

    # 「基金公司」按需回填（#2037 方案 A）：`company_id` 为空时按 symbol 单只回填并落库，失败降级 None；
    # 触达不到的基金永远不请求、不存——全库覆盖率不是目标。放在拼装之后：回填会 commit 使 ORM 实例过期。
    if profile['company'] is None:
        profile['company'] = _company_or_none(db, code, allow_backfill)
    return profile
