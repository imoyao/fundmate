# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：overview（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from collections import defaultdict
from typing import Any

from app.core.constants import (
    EXCHANGE_RATES,
)
from app.core.database import Session
from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.services.common.summary_scope import effective_scope, family_scope_payload, ledger_visible

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from app.services.pnl.pnl_fees import family_buy_fee_cents
from app.services.pnl.pnl_service import (
    family_realized_pnl_cents,
    net_invested_by_position,
    position_pnl_cents,
    realized_pnl_by_position,
)
from app.services.position.position_valuation import market_value_cents

from .orphan import orphan_money_fund_totals_by_ledger
from .totals import _load_user_assets, family_totals, ratio_pct


def get_summary_data(
    db: Session, family_id: int = 1, member_id: int | None = None, visible_ids: set | None = None
) -> dict[str, Any]:
    """返回仪表盘聚合数据（总资产、总负债、负债率、净资产、盈亏拆分、市场分布）

    口径（D127 双口径）：**顶层 = 当前用户可见账户**；``family_scope`` 是家庭对照块，
    只在金额真的不同时下发（判据与边界见 ``_family_scope_block``）。

    盈亏口径见 `services/pnl/pnl_service.py`（#1183）：
    - realized   已实现：卖出结转盈亏 + 现金分红，以**流水**为事实源（清仓后仍可查）
    - unrealized 未实现：持仓浮动盈亏 = 市值 − 成本基数
    - total      总盈亏 = realized + unrealized − buy_fee（费用口径见 `pnl_fees`）

    注意 `unrealized` 只取 `position_pnl_cents` 的 `unrealized_pnl_cents` 一段，
    费用按家庭级合计扣一次——逐持仓连 `total_pnl_cents` 一起取会扣两遍。

    `liability_ratio`（负债率，%）= 总负债 ÷ 总资产，交给 `ratio_pct` 统一舍入；
    总资产 ≤ 0 时为 None（**不是 0%**，见 `ratio_pct` 的注释）。
    它是首页卡「负债」那一格唯一的语义出口：负债绝对值单独看只会吓人，
    「占家庭总资产多少」才说得清这是房贷还是危险（用户 2026-11-04 拍板）。
    """
    ledger_ids, include_unowned = effective_scope(db, family_id, member_id, visible_ids)
    positions, assets = _load_user_assets(db, family_id, member_id, ledger_ids, include_unowned)

    market_distribution: dict[str, float] = {}

    # 已实现/净投入盈亏与持仓必须按**同一份集合**过滤（#1173 的纪律），否则会出现
    # 「持仓算的是 A 成员 ∩ 可见、盈亏算的是全家」的口径分叉。
    realized_map = realized_pnl_by_position(db, family_id, ledger_ids)
    invested_map = net_invested_by_position(db, family_id, ledger_ids)

    # 一次遍历 positions，完成未实现盈亏、市场分布
    # （总资产不在此累加：交给唯一出口 family_totals，见函数注释）
    unrealized_cents = 0
    for p in positions:
        rate = EXCHANGE_RATES.get(p.currency, 1.0)
        # 市值（#1174 收口）：委托唯一口径，override / balance / nav 三种情形在函数内统一处理
        market_value = Money.cents_to_yuan(market_value_cents(p, rate=rate))

        unrealized_cents += position_pnl_cents(
            p,
            rate=rate,
            realized_cents=realized_map.get(p.id, 0),
            net_invested=invested_map.get(p.id, 0),
        )['unrealized_pnl_cents']

        market = p.market or '其他市场'
        market_distribution[market] = market_distribution.get(market, 0.0) + market_value

    # 总资产 / 总负债 / 净资产 —— 委托唯一聚合出口（#2154），禁止在此另写累加
    totals = family_totals(
        db, family_id, positions=positions, assets=assets, ledger_ids=ledger_ids, include_unowned=include_unowned
    )

    # 已实现盈亏以流水为事实源，含已清仓持仓的结转盈亏与孤儿分红
    realized_cents = family_realized_pnl_cents(db, family_id, ledger_ids)
    # 买入侧手续费：不资本化进成本，直接从总盈亏扣。取家庭级合计而非 Σ 逐持仓 map——
    # 清仓后持仓行被删、费用挂在孤儿流水上，按持仓求和会漏，而 realized 那边含孤儿。
    buy_fee_cents = family_buy_fee_cents(db, family_id, ledger_ids)

    return {
        'total_assets_cny': totals['total_assets'],
        'total_liabilities_cny': totals['total_liabilities'],
        'net_assets_cny': totals['net_worth'],
        'liability_ratio': ratio_pct(totals['total_liabilities'], totals['total_assets']),
        'realized_pnl_cny': round(Money.cents_to_yuan(realized_cents), 2),
        'unrealized_pnl_cny': round(Money.cents_to_yuan(unrealized_cents), 2),
        'buy_fee_cny': round(Money.cents_to_yuan(buy_fee_cents), 2),
        'total_pnl_cny': round(Money.cents_to_yuan(realized_cents + unrealized_cents - buy_fee_cents), 2),
        'market_distribution': {k: round(v, 2) for k, v in market_distribution.items()},
        'family_scope': _family_scope_block(db, family_id, member_id, visible_ids, totals),
    }


def _family_scope_block(
    db: Session,
    family_id: int,
    member_id: int | None,
    visible_ids: set | None,
    own_totals: dict[str, float],
) -> dict[str, Any] | None:
    """「家庭」对照块的取数与组装；判据与边界全在 ``summary_scope.family_scope_payload``."""
    if visible_ids is None:
        return None
    all_ids = {row.id for row in db.query(Ledger.id).filter(Ledger.family_id == family_id).all()}
    if all_ids <= set(visible_ids):
        return None  # 没有不可见账户：省掉两次聚合查询（不是省判据，判据在纯函数里也有一份）
    family_ledger_ids, family_unowned = effective_scope(db, family_id, member_id, None)
    family_positions, family_assets = _load_user_assets(db, family_id, member_id, family_ledger_ids, family_unowned)
    totals = family_totals(
        db,
        family_id,
        positions=family_positions,
        assets=family_assets,
        ledger_ids=family_ledger_ids,
        include_unowned=family_unowned,
    )
    return family_scope_payload(visible_ids, all_ids, totals, own_totals)


def get_account_groups(
    db: Session, family_id: int = 1, member_id: int | None = None, visible_ids: set | None = None
) -> list[dict]:
    """返回按账户分组的汇总数据，负债金额为负数.

    ``visible_ids``（#3246 / D127）：**不做双口径**——分组名就是账户名，给家庭口径
    等于把不可见账户的名字与金额列出来，那是明细泄露。只有可见口径。
    """
    ledger_ids, include_unowned = effective_scope(db, family_id, member_id, visible_ids)
    positions, assets = _load_user_assets(db, family_id, member_id, ledger_ids, include_unowned)
    groups: dict[str, dict[str, float | int]] = defaultdict(lambda: {'total': 0.0, 'count': 0})

    # 1. 处理持仓 (均为资产)
    #    市值必须走唯一口径 market_value_cents（#1174）——旧版裸算「份额 × 快照价」，
    #    balance 模式（无份额无价格、市值靠 market_value_override）恒得 0，
    #    导致 account_groups 合计与 /api/summary/ 的 total_assets_cny 对不上（#2154）。
    for p in positions:
        acc = p.account_name or '未指定账户'
        rate = EXCHANGE_RATES.get(p.currency, 1.0)
        market_value = Money.cents_to_yuan(market_value_cents(p, rate=rate))
        if market_value == 0:
            continue
        groups[acc]['total'] += market_value
        groups[acc]['count'] += 1

    # 2. 处理通用资产 (负债取负)
    for a in assets:
        acc = a.account_name or '未指定账户'
        amount = Money.cents_to_yuan(a.amount)
        if amount <= 0:
            continue
        if a.major_category == 'liability':
            amount = -amount
        groups[acc]['total'] += amount
        groups[acc]['count'] += 1

    # 3. 孤儿货基/逆回购流水按 ledger_id 归组（本金净额 + #863 渠道收益；无 ledger 归「游离」）
    ledger_names = {led.id: led.name for led in db.query(Ledger).filter(Ledger.family_id == family_id).all()}
    orphan_map, income_map = orphan_money_fund_totals_by_ledger(db, family_id)
    merged: dict[int, int] = {}
    for _lid in set(orphan_map) | set(income_map):
        if not ledger_visible(_lid, ledger_ids):
            continue
        merged[_lid] = orphan_map.get(_lid, 0) + income_map.get(_lid, 0)
    for lid, net_cents in merged.items():
        acc = ledger_names.get(lid, '游离') if lid else '游离'
        groups[acc]['total'] += Money.cents_to_yuan(net_cents)
        groups[acc]['count'] += 1

    # 4. 转换为列表并排序 (金额大的在上)
    result = [
        {'name': name, 'total': round(data['total'], 2), 'count': data['count']}
        for name, data in groups.items()
        if data['count'] > 0
    ]
    result.sort(key=lambda x: abs(x['total']), reverse=True)
    return result
