# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：distributions（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from collections import defaultdict
from typing import Any

from app.core.asset_types import normalize_major_category
from app.core.constants import (
    CATEGORY_META,
    EXCHANGE_RATES,
    MARKET_LABELS,
    TYPE_LABELS,
)
from app.core.database import Session
from app.core.money import Money
from app.services.analytics.allocation_breakdown import allocation_payload
from app.services.common.summary_scope import effective_scope, ledger_visible

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
from app.services.fund.fund_utils import is_cash_equivalent_position

# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from app.services.position.position_valuation import market_value_cents

from .constants import _INVESTMENT_LABEL, _LIABILITY_KEY, _UNKNOWN_TYPE
from .orphan import orphan_money_fund_totals_by_ledger
from .totals import _load_user_assets, _per_ledger_buckets, _round_totals, family_totals


def get_distributions(
    db: Session, family_id: int = 1, member_id: int | None = None, visible_ids: set | None = None
) -> dict[str, Any]:
    """家庭级多维市值分布聚合（后端唯一出口）。

    供 Overview / AssetPanorama 等分布图表消费：持仓按产品类型 / 五笔钱 /
    市场 / 账户四维聚合，通用资产按大类聚合（负债单独统计），并返回
    总资产 / 总负债 / 净资产汇总。聚合与汇率换算全部收敛后端，前端不再
    遍历全量明细自行计算（D5：后端是唯一数据出口）。

    ``visible_ids``（#3246 / D127）：分布是**明细派生指标**，只给可见口径——按账户/市场
    拆分的家庭口径会把不可见账户的构成直接暴露出来（同 ``get_account_groups``）。
    """
    ledger_ids, include_unowned = effective_scope(db, family_id, member_id, visible_ids)
    positions, assets = _load_user_assets(db, family_id, member_id, ledger_ids, include_unowned)

    def _pos_mv(p) -> float:
        # 口径分叉修复（#1183 附带修复，同时是 #1181 验收第 3 条的前提）：
        # 原先这里裸算「份额 × 快照价」，绕过唯一市值口径，
        # 导致 balance 模式（份额/价格为 0、市值靠 market_value_override）恒算成 0，
        # 且与 get_summary_data 的仪表盘总额对不上（decisions.md D1 未收口的尾巴）。
        # 快照金额正是由本函数聚合而来，不修则无净值产品永远进不了资产快照。
        rate = EXCHANGE_RATES.get(p.currency, 1.0)
        return Money.cents_to_yuan(market_value_cents(p, rate=rate))

    type_map: dict[str, float] = defaultdict(float)
    market_map: dict[str, float] = defaultdict(float)
    account_map: dict[str, float] = defaultdict(float)
    positions_total_mv = 0.0
    cash_equiv_total = 0.0
    for p in positions:
        mv = _pos_mv(p)
        positions_total_mv += mv
        if is_cash_equivalent_position(p):
            # #863 口径 A：货基/逆回购持仓市值统计入「流动资金」分类（非「投资理财」）
            cash_equiv_total += mv
        type_map[TYPE_LABELS.get(p.asset_type, p.asset_type or _UNKNOWN_TYPE)] += mv
        market_map[MARKET_LABELS.get(p.market, p.market or _UNKNOWN_TYPE)] += mv
        account_map[p.account_name or '未指定账户'] += mv

    # 通用资产按大类聚合；负债单独统计，不进大类分布与总资产
    category_map: dict[str, float] = defaultdict(float)
    liability_map: dict[str, float] = defaultdict(float)
    for a in assets:
        amount = Money.cents_to_yuan(a.amount)
        if amount <= 0:
            continue
        if a.major_category == _LIABILITY_KEY:
            liability_map[a.name or '其他负债'] += amount
        else:
            # #1354：银行理财/投顾/信托/私募/理财型保险归一到「投资理财」，不再各成一档
            label = CATEGORY_META.get(normalize_major_category(a.major_category), (_UNKNOWN_TYPE, None))[0]
            category_map[label] += amount
    # 持仓市值归大类：普通持仓入「投资理财」，货基/逆回购入「流动资金」（#863 口径 A）
    category_map[_INVESTMENT_LABEL] += positions_total_mv - cash_equiv_total
    if cash_equiv_total > 0:
        category_map[CATEGORY_META['cash'][0]] += cash_equiv_total
    # 孤儿流水本金净额 + 渠道收益（#863 D1 收益桶）并入流动资金分类
    net_map, income_map = orphan_money_fund_totals_by_ledger(db, family_id)
    orphan_cents = sum(v for k, v in net_map.items() if ledger_visible(k, ledger_ids)) + sum(
        v for k, v in income_map.items() if ledger_visible(k, ledger_ids)
    )
    cash_flow_yuan = Money.cents_to_yuan(orphan_cents)
    if cash_flow_yuan != 0:
        category_map[CATEGORY_META['cash'][0]] += cash_flow_yuan

    def _to_list(d: dict[str, float]) -> list[dict[str, float]]:
        return [{'name': k, 'value': round(v, 2)} for k, v in sorted(d.items(), key=lambda kv: -kv[1]) if v > 0]

    # 总资产 / 总负债 / 净资产 —— 委托唯一聚合出口（#2154），禁止在此另写累加
    totals = family_totals(
        db, family_id, positions=positions, assets=assets, ledger_ids=ledger_ids, include_unowned=include_unowned
    )

    return {
        'type_distribution': _to_list(type_map),
        **allocation_payload(positions, assets, _pos_mv, totals['total_liabilities'], cash_flow_yuan),
        'market_distribution': _to_list(market_map),
        'account_distribution': _to_list(account_map),
        'category_distribution': _to_list(category_map),
        'liability_distribution': _to_list(liability_map),
        'total_assets': totals['total_assets'],
        'total_liabilities': totals['total_liabilities'],
        'net_worth': totals['net_worth'],
        'positions_total_mv': round(positions_total_mv, 2),
    }


def get_ledger_distributions(db: Session, family_id: int = 1) -> dict[int, dict[str, float]]:
    """按账户聚合的总资产 / 总负债 / 净资产（元），供账户级快照落库（#1181）。

    口径**就是**家庭级那一份：本函数已不再自己累加，而是委托
    `_per_ledger_buckets`（与 `family_totals` 共用同一实现，#2179）。
    故「各账户桶合计 == 家庭级总数」是结构上的恒等式，不再靠两边各自算对来维持。

    Returns:
        {ledger_id: {'total_assets', 'total_liabilities', 'net_worth'}}；
        无账户归属（ledger_id 为 NULL）的条目统一归到哨兵键 0。
    """
    # 不再自己累加：委托与 family_totals 共用的唯一实现（#2179），
    # 故「Σ账户桶 ≡ 家庭桶」是构造出来的恒等式，而不是两边各自算对。
    buckets = _per_ledger_buckets(db, family_id)
    return {ledger_id: _round_totals(bucket) for ledger_id, bucket in buckets.items()}
