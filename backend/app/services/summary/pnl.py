# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：pnl（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from datetime import date

from sqlalchemy import or_

from app.core.constants import (
    EXCHANGE_RATES,
)
from app.core.database import Session
from app.core.money import Money
from app.domains.positions.models import Position

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
from app.services.fund.fund_utils import CASH_EQUIVALENT_ASSET_TYPES
from app.services.ledger.ledger_cumulative_pnl import buy_fee_by_ledger, realized_pnl_by_ledger

# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from app.services.pnl.pnl_fees import family_buy_fee_cents
from app.services.pnl.pnl_service import (
    family_realized_pnl_cents,
    net_invested_by_position,
    position_pnl_cents,
    realized_pnl_by_position,
)

from .orphan import orphan_money_fund_totals_by_ledger
from .totals import _load_user_assets, _member_ledger_ids


def _shift_months(d: date, months: int) -> date:
    """将日期向前/向后平移 N 个月，月末日期自动 clamp 到目标月最后一天。

    例：2026-03-31 -1 月 → 2026-02-28，避免日期溢出。
    """
    import calendar

    month_index = d.year * 12 + (d.month - 1) + months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def family_pnl_cents(db: Session, family_id: int = 1, member_id: int | None = None) -> dict[str, int]:
    """家庭级三段盈亏（分），口径与 pnl_service 一致，供家庭级快照落库（#1220）。

    realized    = 全流水 realized_pnl 合计（含已清仓持仓结转与孤儿分红）；
    unrealized  = 各 active 持仓（市值 − 成本基数）之和；
    buy_fee     = 买入侧手续费（卖出费已在 realized 里扣过，不重复）；
    total       = realized + unrealized − buy_fee。
    """
    positions, _ = _load_user_assets(db, family_id, member_id)
    member_ledger_ids = _member_ledger_ids(db, family_id, member_id)
    realized_map = realized_pnl_by_position(db, family_id, member_ledger_ids)
    invested_map = net_invested_by_position(db, family_id, member_ledger_ids)
    unrealized = 0
    for p in positions:
        rate = EXCHANGE_RATES.get(p.currency, 1.0)
        unrealized += position_pnl_cents(
            p,
            rate=rate,
            realized_cents=realized_map.get(p.id, 0),
            net_invested=invested_map.get(p.id, 0),
        )['unrealized_pnl_cents']
    realized = family_realized_pnl_cents(db, family_id, member_ledger_ids)
    buy_fee = family_buy_fee_cents(db, family_id, member_ledger_ids)
    return {
        'realized_pnl_cents': realized,
        'unrealized_pnl_cents': unrealized,
        'buy_fee_cents': buy_fee,
        'total_pnl_cents': realized + unrealized - buy_fee,
    }


def get_ledger_pnl(db: Session, family_id: int = 1, member_id: int | None = None) -> dict[int, dict[str, int]]:
    """按账户聚合三段盈亏（分）：账户级快照与「累计盈亏」展示共用（#1220）。

    已实现 / 买入费走流水级、未实现逐持仓算（理由见 `ledger_cumulative_pnl`）；
    账户键取两者并集，故全部清仓的账户仍会出现；键 0 是无账户归属的哨兵（写快照时跳过）。
    """
    positions, _ = _load_user_assets(db, family_id, member_id)
    member_ledger_ids = _member_ledger_ids(db, family_id, member_id)
    invested_map = net_invested_by_position(db, family_id, member_ledger_ids)
    totals: dict[int, dict[str, int]] = {}

    def _bucket(ledger_id: int) -> dict[str, int]:
        return totals.setdefault(ledger_id, {'realized_pnl_cents': 0, 'unrealized_pnl_cents': 0, 'buy_fee_cents': 0})

    for p in positions:
        unrealized = position_pnl_cents(
            p,
            rate=EXCHANGE_RATES.get(p.currency, 1.0),
            net_invested=invested_map.get(p.id, 0),
        )['unrealized_pnl_cents']
        _bucket(p.ledger_id or 0)['unrealized_pnl_cents'] += unrealized

    for ledger_id, cents in realized_pnl_by_ledger(db, family_id, member_ledger_ids).items():
        _bucket(ledger_id)['realized_pnl_cents'] = cents
    for ledger_id, cents in buy_fee_by_ledger(db, family_id, member_ledger_ids).items():
        _bucket(ledger_id)['buy_fee_cents'] = cents

    for b in totals.values():
        b['total_pnl_cents'] = b['realized_pnl_cents'] + b['unrealized_pnl_cents'] - b['buy_fee_cents']
    return totals


def _money_fund_ledgers_with_holdings(db: Session, family_id: int) -> set[int]:
    """当日有货基表达（孤儿净额非 0 或现金等价持仓）的账户集合（#863 P1-5）。

    仅纳入 active 且 quantity>0 的持仓：已平仓 / NULL 状态的旧货基持仓不应被误判为
    「当日有货基表达」，否则会在快照里写入 money_fund_income_cents（实际已无本金）。
    """
    # #1305 #16：合并函数一次返回两张表，这里只用本金净额那张
    net_map, _income_map = orphan_money_fund_totals_by_ledger(db, family_id)
    ledgers = {lid for lid, v in net_map.items() if v != 0 and lid}
    pos_rows = (
        db.query(Position.ledger_id)
        .filter(
            Position.family_id == family_id,
            Position.ledger_id.isnot(None),
            Position.ownership_status == 'active',
            Position.quantity > 0,
            or_(
                Position.asset_type.in_(CASH_EQUIVALENT_ASSET_TYPES),
                Position.is_money_fund.is_(True),
            ),
        )
        .distinct()
        .all()
    )
    for (lid,) in pos_rows:
        if lid:
            ledgers.add(lid)
    return ledgers


def _money_fund_daily_income_cents(db: Session, family_id: int, target: date, ledger_id: int | None = None) -> int:
    """当日货基收益（分）：委托 money_fund_income 单日计算（自动预估，#863 P1-5 展示用）。

    仅作展示列写入快照，不参与 total_assets（总资产含的是渠道 is_income 收益桶）。
    """
    from app.services.money_fund.money_fund_income import calculate_money_fund_income

    result = calculate_money_fund_income(
        db,
        start_date=target,
        end_date=target,
        scope='ledger' if ledger_id is not None else 'family',
        ledger_id=ledger_id,
        family_id=family_id,
    )
    series = result.get('daily_series') or []
    # 按 target 日期显式过滤，避免依赖返回顺序取到非目标日的数据（AI review #49）
    income = next((item.get('income') for item in series if item.get('date') == target.isoformat()), None)
    # income 可能为 None（当日无万份收益），避免 Money.yuan_to_cents(None) 抛异常
    return Money.yuan_to_cents(income) if income is not None else 0
