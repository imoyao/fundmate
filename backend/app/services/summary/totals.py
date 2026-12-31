# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：totals（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from typing import Any, List, Optional, Type

from app.core.constants import (
    EXCHANGE_RATES,
)
from app.core.database import Session
from app.core.money import Money
from app.domains.assets.models import Asset
from app.domains.positions.models import Position
from app.services.common.summary_scope import apply_scope, ledger_visible

# 成员切片的账户集合唯一出口（#1173）
from app.services.family.family_member_service import ledger_ids_for_member

# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from app.services.nav_service import NavService
from app.services.position.position_valuation import market_value_cents

from .constants import _LIABILITY_KEY
from .orphan import orphan_money_fund_totals_by_ledger


# 业务常量集中定义（消除魔法字符串）
# ---------------------------------------------------------------------------
def _member_ledger_ids(db: Session, family_id: int, member_id: int | None) -> Optional[List[int]]:
    """按家庭成员切片时的账户集合——**唯一出口**（#1173）。

    口径纪律：成员 → 账户集合的映射只在这里算一次（收口在
    `services/family_member_service.ledger_ids_for_member`），持仓、资产、
    盈亏、汇总各处都拿同一份集合下推。口径若分散在多处，将来改一处就会
    出现「列表里两行、汇总只算一行」的分叉账。

    返回 ``None`` = 不按成员筛（家庭全量）；``[]`` = 该成员名下没有账户
    （调用方必须据此返回空集/全零，**不能**退化成全家庭）。
    """
    if member_id is None:
        return None
    return ledger_ids_for_member(db, family_id, member_id)


def _load_user_assets(
    db: Session,
    family_id: int,
    member_id: int | None = None,
    ledger_ids: Optional[List[int]] = None,
    include_unowned: bool = False,
) -> tuple[list[Type[Position]], Any]:
    """统一加载当前家庭的资产数据（持仓 + 通用资产），按 family_id 隔离（D1）。

    持仓只取 ownership_status='active'（§12.3）：E账户影子记录（shadow，ledger_id=NULL）
    仅对账不参与总资产，过滤后 ledger_id 关联不变，避免暂存区记录虚增总资产。

    ``member_id``（#1173）：按家庭成员切片时**只加载该成员名下账户的持仓**——
    持仓经账户间接归属（``Position.ledger_id → Ledger.owner_member_id``）。
    通用资产（``Asset``）不按成员过滤：它带 ``ledger_id``，成员归属同样经账户判定，
    故对资产同样按成员名下账户过滤（否则成员视图里的「房产」会算成家庭共有）。

    ``ledger_ids`` / ``include_unowned``（#3246 / D127）：``summary_scope.effective_scope``
    的返回值，给了就直接用、不再自己算成员集合（否则同一函数里两条口径）。``include_unowned``
    决定未绑定账户的明细是否放行，理由见 ``summary_scope.effective_scope``。
    """
    query = db.query(Position).filter(Position.family_id == family_id, Position.ownership_status == 'active')
    asset_query = db.query(Asset).filter(Asset.family_id == family_id)
    # 调用方给了生效集合就直接用：再自己算一遍成员集合，等于同一个函数里有两条口径
    effective_ids = _member_ledger_ids(db, family_id, member_id) if ledger_ids is None else ledger_ids
    query = apply_scope(query, Position.ledger_id, effective_ids, include_unowned)
    asset_query = apply_scope(asset_query, Asset.ledger_id, effective_ids, include_unowned)
    positions = query.all()
    assets = asset_query.all()
    return positions, assets


# ---------------------------------------------------------------------------
# 「总资产 / 总负债 / 净资产」唯一口径（#2154 → #2179）：账户级与家庭级共用一份规则
#
# WHY 单一出口：此前 `get_summary_data`、`get_distributions`、`get_account_groups`、
# `get_sankey_data` 四处各自累加，**只有前两处**在 #1174 收口时被改到唯一市值口径
# `market_value_cents`，`get_account_groups` 漏改、仍在裸算「份额 × 快照价」——
# balance 模式（无份额无价格、市值靠 `market_value_override`）的持仓在
# `/api/summary/` 里算 12.3 万、在 `account_groups` 里算 0，同一接口两个数。
# 修法不是再补一遍累加，而是把「累加规则」本身收敛成下面这一个函数：
# **任何需要家庭级总资产的调用方都必须委托这里**，禁止再手写 += 循环。
#
# 口径（含账外类现金，与账户详情环形图的「是否含账外类现金」问题解耦）：
#   总资产 = Σ 持仓市值（唯一口径 `market_value_cents`）
#          + Σ 非负债类通用资产（正数）
#          + 孤儿货基/逆回购流水净额（本金桶）
#          + 收益桶（is_income=True 的渠道收益 + 孤儿货基的分红 / 代扣税，见
#            `orphan_flow_delta`：钱到账了就必须在资产里，否则总资产少一块）
#   总负债 = Σ 负债类通用资产（正数）
#   净资产 = 总资产 − 总负债
# 「账外类现金」= 后两项孤儿流水（不建持仓、不进市值），**计入总资产**——
# 它是真实存在的用户资金，只是没有 UI 出口（见 #2154 关联卡）。
# ---------------------------------------------------------------------------


def _empty_bucket() -> dict[str, float]:
    """一个聚合桶：元、未 round（round 只做在稳定出口，避免累加过程里反复取整漂移）。"""
    return {'total_assets': 0.0, 'total_liabilities': 0.0, 'net_worth': 0.0}


def _per_ledger_buckets(
    db: Session,
    family_id: int,
    positions=None,
    assets=None,
    member_id: int | None = None,
    ledger_ids: Optional[List[int]] = None,
    include_unowned: bool = False,
) -> dict[int, dict[str, float]]:
    """**唯一累加实现**：把家庭资产按 `ledger_id` 归组累加（账户级与家庭级共用）。

    无账户归属（`ledger_id` 为 NULL）的条目统一归到哨兵键 **0**。

    WHY 这一层存在（#2179）：`get_ledger_distributions`（账户级快照）曾把
    `family_totals` 的累加逻辑**逐字重写了一遍**——持仓走 `market_value_cents`、
    排除非正数资产、负债单独归桶、孤儿流水并入，一模一样。那正是 #2154 要杀的形态本身：
    **口径一旦再变，这里就是那个「下次漏改的一处」**（#1174 收口市值口径时，
    `get_account_groups` 与 `get_sankey_data` 就是这么漏掉的）。
    现在两处共用这一份实现，账户级与家庭级在结构上不可能再分叉：
    `family_totals` = 所有桶按位相加，故 **Σ账户桶 ≡ 家庭桶** 是构造出来的恒等式，
    不是靠两边各自算对来维持的。

    调用方可传入已加载的 `positions` / `assets` 复用查询；不传则自行加载。

    ``ledger_ids``（#3246 / D127）：生效账户集合（成员 ∩ 可见性），``None`` = 不限制。
    持仓与资产由调用方加载时已过滤，**孤儿货基/逆回购流水是独立查询**，必须在这里
    再筛一次——否则「持仓按可见算、孤儿现金按全家算」会在同一个总资产里混两种口径。
    """
    if positions is None or assets is None:
        positions, assets = _load_user_assets(db, family_id, member_id, ledger_ids, include_unowned)

    # 市值唯一基准=库内 T 日最新净值（与 position_aggregation.py:239 同源）；此前漏传 effective_nav_yuan 致双基准=TD-010 根因。
    # 非基金无 NAV→None→回退快照价，与聚合侧一致；一次性批量取净值（非 N+1）注入 market_value_cents。
    fund_symbols = [p.symbol for p in positions if p.symbol and p.asset_type in ('fund', 'money_fund')]
    latest_navs = NavService.get_latest_navs(db, fund_symbols, allow_remote=False) if fund_symbols else {}

    totals: dict[int, dict[str, float]] = {}

    def _bucket(ledger_id) -> dict[str, float]:
        key = ledger_id or 0
        bucket = totals.get(key)
        if bucket is None:
            bucket = totals[key] = _empty_bucket()
        return bucket

    # 1. 持仓市值：唯一口径 market_value_cents（override / balance / nav 三种情形在函数内统一）
    for p in positions:
        rate = EXCHANGE_RATES.get(p.currency, 1.0)
        effective_nav = latest_navs.get(p.symbol) if (p.symbol and p.asset_type in ('fund', 'money_fund')) else None
        _bucket(p.ledger_id)['total_assets'] += Money.cents_to_yuan(
            market_value_cents(p, rate=rate, effective_nav_yuan=effective_nav)
        )

    # 2. 通用资产：非正数跳过；负债类单独归桶（保持正数，净资产在出口处才相减）
    for a in assets:
        amount = Money.cents_to_yuan(a.amount)
        if amount <= 0:
            continue
        bucket = _bucket(a.ledger_id)
        if a.major_category == _LIABILITY_KEY:
            bucket['total_liabilities'] += amount
        else:
            bucket['total_assets'] += amount

    # 3. 孤儿货基/逆回购流水：本金净额 + 渠道收益桶（#863 D1）一并计入总资产
    net_map, income_map = orphan_money_fund_totals_by_ledger(db, family_id)
    for _lid in set(net_map) | set(income_map):
        if not ledger_visible(_lid, ledger_ids):
            continue
        _bucket(_lid)['total_assets'] += Money.cents_to_yuan(net_map.get(_lid, 0) + income_map.get(_lid, 0))

    for bucket in totals.values():
        bucket['net_worth'] = bucket['total_assets'] - bucket['total_liabilities']
    return totals


def _round_totals(bucket: dict[str, float]) -> dict[str, float]:
    """出口处统一取整到分（两位小数）。"""
    return {k: round(v, 2) for k, v in bucket.items()}


def ratio_pct(numerator: float | int | None, denominator: float | int | None) -> float | None:
    """占比（%，两位小数）——**全站唯一实现**，禁止再写 `round(a / b * 100, 2)`。

    首页卡片一屏里有三个「占比」：负债率（分母=总资产）、投资类资产占家庭总资产
    （同分母）、股票/基金占投资类资产（分母=投资类资产）。三者只是分子分母不同，
    舍入规则必须同一份——否则同一张卡上会出现 51.83% 与 51.8% 并存。

    **分母 ≤ 0 一律 None，绝不造 0%**：没有资产时「负债率 0%」会被读成
    「一分钱负债都没有」，而真相是「这个比率不存在」。调用方据此隐藏该项，
    与全站「不把不知道画成 0」同一条口径（#1942 / #2733）。

    Args:
        numerator: 分子（与分母同单位，金额一律用元）。
        denominator: 分母；`None` / `0` / 负数 ⇒ 返回 None。

    Returns:
        百分比数值（如 51.83 表示 51.83%），不可计算时为 None。
    """
    if numerator is None or denominator is None:
        return None
    if denominator <= 0:
        return None
    return round(numerator / denominator * 100, 2)


def family_totals(
    db: Session,
    family_id: int,
    positions=None,
    assets=None,
    member_id: int | None = None,
    ledger_ids: Optional[List[int]] = None,
    include_unowned: bool = False,
) -> dict[str, float]:
    """家庭级总资产 / 总负债 / 净资产（元）——**唯一聚合出口**（#2154）。

    调用方可传入已加载的 `positions` / `assets` 复用查询；不传则自行加载
    （`_load_user_assets`，已含 ownership_status='active' 与 family 隔离）。

    返回 ``{'total_assets', 'total_liabilities', 'net_worth'}``，
    三者均为元、已 round(2)。

    ⚠️ **禁止**在别处另写一套 `total_assets += ...`：口径一旦分叉，
    balance 模式持仓会在一处算 0、另一处算实价（#2154 的实测症状）。
    需要**按账户**看同一套口径时用 `get_ledger_distributions`（它同样委托
    `_per_ledger_buckets`），不要自己再写一遍循环。
    """
    buckets = _per_ledger_buckets(
        db,
        family_id,
        positions=positions,
        assets=assets,
        member_id=member_id,
        ledger_ids=ledger_ids,
        include_unowned=include_unowned,
    )
    # 家庭桶 = 各账户桶按位相加：与账户级共用同一份累加实现，故 Σ账户 ≡ 家庭（#2179）
    merged = _empty_bucket()
    for bucket in buckets.values():
        for key in merged:
            merged[key] += bucket[key]
    return _round_totals(merged)


# ---------------------------------------------------------------------------
# 孤儿货基/逆回购流水净额口径（position_service 对 money_fund/reverse_repo
# 只建孤立流水：position_id=None、entry_status='orphan'、amount=净额分，不建持仓）。
# 四处聚合（get_summary_data / get_sankey_data / get_account_groups /
# get_overview_stats）统一经 orphan_money_fund_totals_by_ledger 并入，保证只计一次。
# 判定用 position_id IS NULL 而非 entry_status='orphan'：新建路径两者等价，
# 但历史导入器早期数据的 entry_status 可能不统一，position_id IS NULL 更可靠、更宽松。
# #3089：covered_position_id 非空 = 已由某持仓体现，四处口径一律排除；position_id 仍保持 NULL。
# #863 D1：本金净额口径排除 is_income 收益行——收益只进收益桶，不膨胀本金。
# ---------------------------------------------------------------------------
