# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：groups（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from typing import Any

from app.core.asset_types import normalize_major_category
from app.core.constants import (
    ALLOCATION_LABELS,
    CATEGORY_META,
    EXCHANGE_RATES,
    MARKET_LABELS,
    TYPE_LABELS,
    ValuationMode,
)
from app.core.database import Session
from app.core.money import Money
from app.domains.assets.models import Asset
from app.domains.positions.models import Position
from app.services.analytics.allocation_breakdown import allocation_group_items

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from app.services.position.position_valuation import market_value_cents

from .constants import _LIABILITY_KEY, _UNKNOWN_TYPE
from .totals import _load_user_assets

# ---------------------------------------------------------------------------
# 维度分组（批次 2b）：持仓/资产按产品类型/账户/配置目标分组，含 items 明细
# ---------------------------------------------------------------------------
_POS_GROUP_DIMENSIONS = ('type', 'account', 'allocation')


def _pos_group_payload(p: Position, effective_nav_yuan: float | None = None) -> dict[str, Any]:
    """持仓分组明细：展示单位 + 标签，市值/盈亏按汇率后端换算（唯一出口）。

    市值走全站唯一口径 :func:`position_valuation.market_value_cents`（#2154 契约的第 6 个出口）。
    此前这里裸算「份额 × 快照价」，绕过了 override 优先级：
    balance 模式持仓（投顾组合 / 银行理财，无份额无价格、市值只来自
    ``market_value_override``）在产品类型 / 账户 / 配置目标三个维度里恒为 0，
    而同一页的总资产卡把它算进去了 —— 同一份持仓在同一屏里出现两个数。
    契约测试见 ``tests/services/test_summary_total_assets_contract.py``。
    """
    rate = EXCHANGE_RATES.get(p.currency, 1.0)
    shares = Money.min_unit_to_shares(p.quantity)
    price = Money.price_units_to_yuan(p.current_price)
    cost = Money.price_units_to_yuan(p.avg_price)
    market_value = Money.cents_to_yuan(market_value_cents(p, effective_nav_yuan=effective_nav_yuan, rate=rate))

    # 盈亏只在「市值可由价格推出」时才有意义。override（人工录入单值）与 balance 模式
    # 的市场价并未参与，减成本得出的「浮盈」不可信——与 ``_asset_group_payload`` 的
    # pnl=0 同一条约定：拿不准就不给数，而不是给一个看起来精确的错数。
    unpriced = (getattr(p, 'market_value_override', None) is not None) or (
        (getattr(p, 'valuation_mode', None) or ValuationMode.NAV.value) == ValuationMode.BALANCE.value
    )
    pnl = 0.0 if unpriced else round(market_value - round(shares * cost * rate, 2), 2)

    return {
        'id': p.id,
        'name': p.name,
        'symbol': p.symbol,
        'asset_type': p.asset_type,
        'type_label': TYPE_LABELS.get(p.asset_type, p.asset_type or _UNKNOWN_TYPE),
        'market': p.market,
        'market_label': MARKET_LABELS.get(p.market, p.market),
        'allocation': p.allocation,
        'allocation_label': ALLOCATION_LABELS.get(p.allocation, p.allocation or '未分类'),
        'account_name': p.account_name,
        'quantity': shares,
        'current_price': price,
        'market_value': market_value,
        'pnl': pnl,
    }


def _asset_group_payload(a: Asset) -> dict[str, Any]:
    """通用资产分组明细（非负债），金额为人民币元。"""
    return {
        'id': a.id,
        'name': a.name,
        'asset_type': normalize_major_category(a.major_category),
        'type_label': CATEGORY_META.get(normalize_major_category(a.major_category), (_UNKNOWN_TYPE, None))[0],
        'account_name': a.account_name,
        'market_value': round(Money.cents_to_yuan(a.amount), 2),
        'pnl': 0.0,
    }


def get_position_groups(
    db: Session, family_id: int = 1, dimension: str = 'type', member_id: int | None = None
) -> list[dict[str, Any]]:
    """按维度分组汇总持仓/资产（含 items 明细），供资产总览分组卡片消费。

    聚合、汇率换算、市值/盈亏全部在后端；前端纯渲染，不再保留 EXCHANGE_RATES。
    dimension: type（产品类型）/ account（账户，含非负债通用资产）/ allocation（配置目标）。
    返回列表按 total 降序，与 distributions 接口口径一致。
    """
    if dimension not in _POS_GROUP_DIMENSIONS:
        dimension = 'type'
    positions, assets = _load_user_assets(db, family_id, member_id)

    groups: dict[str, dict[str, Any]] = {}

    def _add(key: str, payload: dict[str, Any]) -> None:
        g = groups.get(key)
        if g is None:
            g = groups[key] = {'name': key, 'total': 0.0, 'total_pnl': 0.0, 'count': 0, 'items': []}
        g['total'] += payload['market_value']
        g['total_pnl'] += payload['pnl']
        g['count'] += 1
        g['items'].append(payload)

    if dimension == 'account':
        for p in positions:
            _add(p.account_name or '未指定账户', _pos_group_payload(p))
        for a in assets:
            amount = Money.cents_to_yuan(a.amount)
            if amount <= 0 or a.major_category == _LIABILITY_KEY:
                continue
            _add(a.account_name or '未指定账户', _asset_group_payload(a))
    elif dimension == 'allocation':
        for key, payload in allocation_group_items(positions, assets, _pos_group_payload, _asset_group_payload):
            _add(key, payload)
    else:
        for p in positions:
            key = TYPE_LABELS.get(p.asset_type, p.asset_type or _UNKNOWN_TYPE)
            _add(key, _pos_group_payload(p))

    result = sorted(groups.values(), key=lambda g: -g['total'])
    for g in result:
        g['total'] = round(g['total'], 2)
        g['total_pnl'] = round(g['total_pnl'], 2)
    return result


# ---------------------------------------------------------------------------
# 资产快照（同比计算底座）：asset_snapshots 表实现每日总资产历史，供
# 「较上月/较去年同期」真实展示；历史积累期无数据时前端降级展示（见方案文档）。
# ---------------------------------------------------------------------------
