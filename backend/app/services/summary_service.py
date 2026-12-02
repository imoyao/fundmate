# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/23 12:24
# File : backend/app/services/summary_service.py
"""仪表盘聚合与桑基图数据服务."""

# ⚠️ 体量/复杂度冻结基线（2026-11-10 D94 收缩后写入 scripts/guard_service_size.py）：
# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到独立子模块（见 app/services/sankey_service.py），
# 否则会触发 CI 的「services 层体量/复杂度软闸门」回潮拦截。后端守卫单测
# test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写基线。

import hashlib
from collections import defaultdict
from datetime import date, datetime
from typing import Any, List, Optional, Type

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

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
from app.core.symbol_utils import symbol_identity
from app.domains.assets.models import Asset
from app.domains.funds.models import FundValuationDaily
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.summary.models import AssetSnapshot
from app.domains.transactions.models import Transaction
from app.services.allocation_breakdown import allocation_group_items, allocation_payload

# 成员切片的账户集合唯一出口（#1173）
from app.services.family_member_service import ledger_ids_for_member

# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
from app.services.fund_utils import CASH_EQUIVALENT_ASSET_TYPES, is_cash_equivalent_position
from app.services.ghost_display_name import first_display_name, ghost_display_names
from app.services.ledger_cumulative_pnl import buy_fee_by_ledger, realized_pnl_by_ledger

# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from app.services.nav_service import NavService
from app.services.pnl_fees import family_buy_fee_cents
from app.services.pnl_service import (
    family_realized_pnl_cents,
    net_invested_by_position,
    position_pnl_cents,
    realized_pnl_by_position,
)
from app.services.position_valuation import market_value_cents
from app.services.scope import ensure_portfolio
from app.services.snapshot_scope import apply_snapshot_scope, portfolio_totals, upsert_snapshot
from app.services.summary_scope import apply_scope, effective_scope, family_scope_payload, ledger_visible

# ---------------------------------------------------------------------------
# 业务常量集中定义（消除魔法字符串）
# ---------------------------------------------------------------------------
_LIABILITY_KEY = 'liability'
_INVESTMENT_KEY = 'investment'
_UNKNOWN_TYPE = '其他'
_INVESTMENT_LABEL = CATEGORY_META['investment'][0]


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
_REVERSE_REPO_ASSET_TYPE = 'reverse_repo'
_ORPHAN_FLOW_ASSET_TYPES = ('money_fund', _REVERSE_REPO_ASSET_TYPE)
#: 对外只读别名：归置/对账等读侧复用同一份判据，禁止另抄一份资产类型清单。
ORPHAN_FLOW_ASSET_TYPES = _ORPHAN_FLOW_ASSET_TYPES
_ORPHAN_FLOW_POSITIVE_TYPES = ('buy', 'deposit')
_ORPHAN_FLOW_NEGATIVE_TYPES = ('sell', 'withdraw')
#: 收益发放 / 代扣税：进「收益桶」，**绝不进本金桶**（#2844）
_ORPHAN_FLOW_INCOME_TYPES = ('dividend', 'dividend_cash')
_ORPHAN_FLOW_TAX_TYPES = ('dividend_tax',)

ORPHAN_BUCKET_NET = 'net'
ORPHAN_BUCKET_INCOME = 'income'


def orphan_flow_delta(txn_type: str | None, amount: int | None, is_income: bool | None) -> tuple[str, int] | None:
    """单笔孤儿现金等价物流水 → ``(桶, 增量分)``；``None`` = 不进任何桶。

    这是「哪些流水算本金、哪些算收益」的**唯一判据**。三处消费方
    （`orphan_money_fund_totals_by_ledger` / `orphan_cash_like_breakdown` /
    `orphan_cash_like_breakdown_all`）都调它，别再各写一遍 elif 链——
    原先三份逐字复制，改一处必漏两处（同 #2839 的教训）。

    分桶口径：
    - buy / deposit / sell / withdraw → 本金桶（`is_income=True` 的进收益桶，
      #863 D1：渠道发放的收益不是本金，不能拿它再滚收益）；
    - **dividend / dividend_cash → 收益桶（正）**：这是「钱到账」，不是本金变动；
    - dividend_tax → 收益桶（负）：代扣税是收益的减项，让它从总资产里扣掉；
    - 其余（split / unknown）→ 不进桶。

    ⚠️ 分红进收益桶这条是 #2844 补的。此前它落在 `continue` 里被直接丢弃，
    而本金桶**照收**买入金额 ⇒ 单边排除：买入让总资产增加、收益却凭空消失，
    「累计收益 = 期末资产 − 净投入」被系统性压低（真库实证：12 笔货基分红 81.74 元
    一分钱没进过任何桶）。排除类现金可以，两边都排；只排收益一边是错账。
    """
    amount = amount or 0
    if txn_type in _ORPHAN_FLOW_INCOME_TYPES:
        return ORPHAN_BUCKET_INCOME, amount
    if txn_type in _ORPHAN_FLOW_TAX_TYPES:
        return ORPHAN_BUCKET_INCOME, -amount
    if txn_type in _ORPHAN_FLOW_POSITIVE_TYPES:
        delta = amount
    elif txn_type in _ORPHAN_FLOW_NEGATIVE_TYPES:
        delta = -amount
    else:
        return None
    return (ORPHAN_BUCKET_INCOME if is_income else ORPHAN_BUCKET_NET), delta


def _flow_date(trade_date, confirm_date) -> str | None:
    """单笔孤儿流水的「回购日期」：交易日优先、确认日兜底。

    交易导入普遍只填确认日（真库 `trade_date` 大面积为空），把它当日期展示
    比不展示强；两者都缺失时返回 None，由前端显式标「日期缺失」，不猜。
    """
    moment = trade_date or confirm_date
    return moment.strftime('%Y-%m-%d') if moment else None


def _yuan_flows(bucket: dict) -> list[dict]:
    """分组内累计的逐笔本金流水：分 → 元，按日期升序（缺日期排最后）。"""
    flows = sorted(bucket.get('flows') or [], key=lambda f: f['date'] or '9999-12-31')
    for flow in flows:
        flow['amount'] = round(Money.cents_to_yuan(flow.pop('amount_cents')), 2)
    return flows


def _append_flow(bucket: dict, txn_id: int, txn_type: str, delta: int, trade_date, confirm_date) -> None:
    """把一笔本金流水挂到逆回购分组上，供回款弹窗显示「回购日期」。"""
    bucket.setdefault('flows', []).append(
        {
            'id': txn_id,
            'date': _flow_date(trade_date, confirm_date),
            'type': txn_type,
            'amount_cents': delta,
        }
    )


def orphan_money_fund_totals_by_ledger(db: Session, family_id: int) -> tuple[dict[int, int], dict[int, int]]:
    """一次查询同时产出「本金净额」与「渠道收益」两张表（分），按 ledger_id 归组。

    返回 `(net_map, income_map)`，两者**互补**，合起来正好是全部孤儿现金等价物流水：
    - `net_map`    本金净额：非收益行（is_income 为 NULL / False，见 #863 D1）
    - `income_map` 收益桶：`is_income=True` 的收益发放流水，**加上**孤儿货基的
      现金分红（dividend / dividend_cash）与其代扣税（dividend_tax，记负）。
      只并入总资产；**禁止**进入本金/孤儿净额口径（#2844：分红原先被 continue
      丢掉，而买入照进本金，等于单边排除，累计收益被系统性压低）

    WHY 合并（#1305 #16 / #18）：原来这两个是两个函数，而它们**只有 is_income 一处
    过滤不同**，却要打**两条 SQL**；调用方几乎总是成对取用（summary 里 5 处、
    ledger_service 1 处），等于每次汇总都付两倍查询。`is_income` 是三态
    （NULL / False / True），`bool(is_income)` 恰好把它切成「非收益 / 收益」两组，
    与原两条 SQL **完全等价** —— 这是能合并成一个查询、又不用在 SQL 里做条件聚合的关键。

    共同口径：asset_type IN ('money_fund','reverse_repo')、position_id IS NULL 且未被归置；
    逐笔分桶判据见 `orphan_flow_delta`（本金 / 收益 / 不进桶）。金额为分、全程整数运算，
    禁止裸 float 乘除。为 0 的组直接丢弃，避免产生空分组。
    两张表都把悬空 ledger（None/已删）归 0 键，由各调用方按「游离」处理。
    """
    rows = (
        db.query(
            Transaction.ledger_id,
            Transaction.txn_type,
            Transaction.amount,
            Transaction.is_income,
        )
        .filter(
            Transaction.family_id == family_id,
            Transaction.asset_type.in_(_ORPHAN_FLOW_ASSET_TYPES),
            Transaction.position_id.is_(None),
            Transaction.covered_position_id.is_(None),
        )
        .all()
    )
    net_map: dict[int, int] = {}
    income_map: dict[int, int] = {}
    for lid, txn_type, amount, is_income in rows:
        moved = orphan_flow_delta(txn_type, amount, is_income)
        if moved is None:
            continue  # split / unknown：不动钱
        bucket, delta = moved
        target = income_map if bucket == ORPHAN_BUCKET_INCOME else net_map
        key = lid or 0
        target[key] = target.get(key, 0) + delta
    return (
        {k: v for k, v in net_map.items() if v != 0},
        {k: v for k, v in income_map.items() if v != 0},
    )


def orphan_cash_like_breakdown(db: Session, family_id: int, ledger_id: int) -> tuple[list[dict], int, int]:
    """账外类现金的**逐产品**明细（#2155）：孤儿货基/逆回购流水按产品归组。

    返回 `(items, net_cents, income_cents)`：

    - `items` 逐产品明细，按合计绝对值降序；每项
      `{name, symbol, asset_type, asset_type_label, net_amount, income_amount,
      total_amount, txn_count}`（金额均元、已 round(2)）。
      逆回购项另带 `flows`：逐笔本金流水 `{id, date, type, amount}`（元、带方向），
      回款弹窗据此显示「回购日期」——结清是按标的整笔做的，用户得先能认出卖的是哪笔。
    - `net_cents` / `income_cents` 该账户的**合计**（分），与
      `orphan_money_fund_totals_by_ledger` 的本金桶 / 收益桶**同源同值**。

    WHY 需要它（#2155 验收第 2 条）：账户详情页此前只能给出一个
    `cash_like_amount` 汇总数，用户问「这笔钱是什么、为什么不在持仓里」时
    没有任何可读的构成。只补一个汇总出口等于没答这个问题。

    ⚠️ 口径必须与本模块 `orphan_money_fund_totals_by_ledger` 完全一致
    （资产类型、`position_id IS NULL`、未被归置、buy/deposit 正 / sell/withdraw 负、
    dividend 记收益桶正 / dividend_tax 记收益桶负、`is_income` 三态切分），
    否则汇总与明细会对不上——
    所以本函数**刻意**不复用另一条 SQL 的聚合结果去反推明细，而是同处定义。
    """
    rows = (
        db.query(
            Transaction.id,
            Transaction.txn_type,
            Transaction.amount,
            Transaction.is_income,
            Transaction.symbol,
            Transaction.position_name,
            Transaction.asset_type,
            Transaction.trade_date,
            Transaction.confirm_date,
        )
        .filter(
            Transaction.family_id == family_id,
            Transaction.ledger_id == ledger_id,
            Transaction.asset_type.in_(_ORPHAN_FLOW_ASSET_TYPES),
            Transaction.position_id.is_(None),
            Transaction.covered_position_id.is_(None),
        )
        .all()
    )

    grouped: dict[tuple, dict] = {}
    net_cents = 0
    income_cents = 0
    for txn_id, txn_type, amount, is_income, symbol, name, asset_type, trade_date, confirm_date in rows:
        moved = orphan_flow_delta(txn_type, amount, is_income)
        if moved is None:
            continue
        bucket_name, delta = moved
        if bucket_name == ORPHAN_BUCKET_INCOME:
            income_cents += delta
        else:
            net_cents += delta

        key = (symbol or '', name or '', asset_type or '')
        bucket = grouped.setdefault(
            key,
            {
                'name': name or '未命名',
                'symbol': symbol,
                'asset_type': asset_type,
                'asset_type_label': TYPE_LABELS.get(asset_type, asset_type or _UNKNOWN_TYPE),
                'net_amount_cents': 0,
                'income_amount_cents': 0,
                'txn_count': 0,
            },
        )
        if bucket_name == ORPHAN_BUCKET_INCOME:
            bucket['income_amount_cents'] += delta
        else:
            bucket['net_amount_cents'] += delta
            if asset_type == _REVERSE_REPO_ASSET_TYPE:
                _append_flow(bucket, txn_id, txn_type, delta, trade_date, confirm_date)
        bucket['txn_count'] += 1

    items = []
    for bucket in grouped.values():
        if 'flows' in bucket:
            bucket['flows'] = _yuan_flows(bucket)
        net_yuan = Money.cents_to_yuan(bucket.pop('net_amount_cents'))
        income_yuan = Money.cents_to_yuan(bucket.pop('income_amount_cents'))
        bucket['net_amount'] = round(net_yuan, 2)
        bucket['income_amount'] = round(income_yuan, 2)
        # 「合计」是用户真正关心的那个数，且必须等于本金桶 + 收益桶在该产品上的和
        bucket['total_amount'] = round(net_yuan + income_yuan, 2)
        items.append(bucket)
    # 金额绝对值降序：用户第一眼要看到的是「大头是哪几个产品」
    items.sort(key=lambda x: abs(x['total_amount']), reverse=True)
    return items, net_cents, income_cents


def orphan_cash_like_breakdown_all(db: Session, family_id: int) -> tuple[list[dict], int, int]:
    """**家庭级**账外类现金逐产品明细（持仓页「类现金」分组用）。

    与 :func:`orphan_cash_like_breakdown` 同口径、同过滤条件，唯一区别是**不按
    ledger_id 收窄**，而是把 (账户, 产品) 作为归组键——持仓页是跨账户视图，
    用户要看到「这些不在持仓里的钱分别躺在哪个账户的哪个产品上」。

    返回 `(items, net_cents, income_cents)`；`items` 每项：
    `{ledger_id, ledger_name, name, symbol, asset_type, asset_type_label,
      net_amount, income_amount, total_amount, txn_count}`（金额为元、已 round(2)）。
    逆回购项另带 `flows`（逐笔本金流水，字段同 `orphan_cash_like_breakdown`）：
    回款弹窗要显示「回购日期」，而汇总行只有一个净额，看不出这笔钱是哪天借出去的。

    ⚠️ 口径红线（与 `orphan_money_fund_totals_by_ledger` 完全一致，改一处必改另一处）：
    `asset_type IN ('money_fund','reverse_repo')`、`position_id IS NULL`、未被归置、
    buy/deposit 记正 / sell/withdraw 记负、dividend 记收益桶正 / dividend_tax 记负、
    `is_income` 三态切分——判据本体在 `orphan_flow_delta`，此处不再重复。

    ⚠️ 调用方只做展示，**禁止**把这里的金额再加进总资产：孤儿货基净额已经由
    `orphan_money_fund_totals_by_ledger` 并入 `total_assets`（重复加 = 双计）。
    """
    rows = (
        db.query(
            Transaction.ledger_id,
            Transaction.id,
            Transaction.txn_type,
            Transaction.amount,
            Transaction.is_income,
            Transaction.symbol,
            Transaction.position_name,
            Transaction.asset_type,
            Transaction.trade_date,
            Transaction.confirm_date,
        )
        .filter(
            Transaction.family_id == family_id,
            Transaction.asset_type.in_(_ORPHAN_FLOW_ASSET_TYPES),
            Transaction.position_id.is_(None),
            Transaction.covered_position_id.is_(None),
        )
        .all()
    )

    # 账户名一次查完：持仓页要把「哪个账户」显示出来，逐行反查会变成 N+1
    ledger_names = dict(db.query(Ledger.id, Ledger.name).filter(Ledger.family_id == family_id).all())

    grouped: dict[tuple, dict] = {}
    net_cents = 0
    income_cents = 0
    for ledger_id, txn_id, txn_type, amount, is_income, symbol, name, asset_type, trade_date, confirm_date in rows:
        moved = orphan_flow_delta(txn_type, amount, is_income)
        if moved is None:
            continue
        bucket_name, delta = moved

        if bucket_name == ORPHAN_BUCKET_INCOME:
            income_cents += delta
        else:
            net_cents += delta

        key = (ledger_id or 0, symbol or '', name or '', asset_type or '')
        bucket = grouped.setdefault(
            key,
            {
                'ledger_id': ledger_id,
                'ledger_name': ledger_names.get(ledger_id) or '未归属账户',
                'name': name or '未命名',
                'symbol': symbol,
                'asset_type': asset_type,
                'asset_type_label': TYPE_LABELS.get(asset_type, asset_type or _UNKNOWN_TYPE),
                'net_amount_cents': 0,
                'income_amount_cents': 0,
                'txn_count': 0,
            },
        )
        if bucket_name == ORPHAN_BUCKET_INCOME:
            bucket['income_amount_cents'] += delta
        else:
            bucket['net_amount_cents'] += delta
            if asset_type == _REVERSE_REPO_ASSET_TYPE:
                _append_flow(bucket, txn_id, txn_type, delta, trade_date, confirm_date)
        bucket['txn_count'] += 1

    items = []
    for bucket in grouped.values():
        if 'flows' in bucket:
            bucket['flows'] = _yuan_flows(bucket)
        net_yuan = Money.cents_to_yuan(bucket.pop('net_amount_cents'))
        income_yuan = Money.cents_to_yuan(bucket.pop('income_amount_cents'))
        bucket['net_amount'] = round(net_yuan, 2)
        bucket['income_amount'] = round(income_yuan, 2)
        bucket['total_amount'] = round(net_yuan + income_yuan, 2)
        items.append(bucket)

    # 金额绝对值降序：先看大头；为 0 的组直接丢弃（已清仓的产品不该占一行）
    items = [it for it in items if it['total_amount'] != 0]
    items.sort(key=lambda x: abs(x['total_amount']), reverse=True)
    return items, net_cents, income_cents


def orphan_cash_like_payload(db: Session, family_id: int) -> dict[str, Any]:
    """持仓页「类现金」分组的响应体（金额元、已 round(2)）。

    视图只做「调服务 + 组信封」，换算与合计留在这里（#1606 视图层职责边界）。
    """
    items, net_cents, income_cents = orphan_cash_like_breakdown_all(db, family_id)
    return {
        'items': items,
        'total_net_amount': round(net_cents / 100, 2),
        'total_income_amount': round(income_cents / 100, 2),
        'total_amount': round((net_cents + income_cents) / 100, 2),
    }


def get_summary_data(
    db: Session, family_id: int = 1, member_id: int | None = None, visible_ids: set | None = None
) -> dict[str, Any]:
    """返回仪表盘聚合数据（总资产、总负债、负债率、净资产、盈亏拆分、市场分布）

    口径（D127 双口径）：**顶层 = 当前用户可见账户**；``family_scope`` 是家庭对照块，
    只在金额真的不同时下发（判据与边界见 ``_family_scope_block``）。

    盈亏口径见 `services/pnl_service.py`（#1183）：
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
    from app.services.money_fund_income import calculate_money_fund_income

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


def write_asset_snapshot(db: Session, family_id: int = 1, snapshot_date: str | None = None) -> dict[str, Any]:
    """记录当日资产快照（幂等 upsert）。

    金额从 get_distributions 聚合而来（元），落库转为整数分（Money 精度）。
    snapshot_date 可选，默认上海时区当日；须为 YYYY-MM-DD。
    #863 P1-5：家庭/账户行同批写入当日货基收益（money_fund_income_cents，展示用）。

    ── 关于 snapshot_date 与「回填」（#2132 裁决）──
    本函数记的是「**落库那一刻**的当前状态」，``snapshot_date`` 是**标签**、不是数据时点：
    取数链没有日期过滤，也没有失效/重算钩子。故：

    - **禁止回填**：``snapshot_date`` 传过去某日 = 把今天的值贴到历史日期，
      造出「看起来有历史、实则不可信」的序列。需要「截至某日」的可回溯时点序列，
      请用 ``pnl_snapshot_store``（``PnlDailySnapshot``，#1926）——它按日物化、
      有三道失效机制，改持仓后历史自动跟着变。
    - 本函数留下的四列（``realized_pnl_cents`` / ``unrealized_pnl_cents`` /
      ``total_pnl_cents`` / ``money_fund_income_cents``）读的是**流水
      ``transactions.realized_pnl``**（存量库该列全 0，与真零盈亏不可区分），
      与前端「已落袋表现」用的 **FIFO 配对自算**口径**并存但不等价**，
      故这四列暂不得直接展示给用户（见 docs/spec/tech-debt.md）。

    并发写同一天会撞唯一索引 ``uq_asset_snapshots_scope``：写入者有三个（CI 每日通道
    ``daily-snapshot.yml``、前端进全景页的兜底补写、用户手动点「记录快照」），后到者
    INSERT 违反唯一约束 ⇒ 旧实现直接抛 500 / job failed（#2132）。修法：**回滚后重试
    一次**——那时先到者多半已提交，upsert 走 UPDATE 覆盖；再失败照旧抛出，不假装成功。
    回滚而非 SAVEPOINT：SQLite 的读事务在回滚前看不到对方已提交的行。
    """
    from app.core.time_utils import now_shanghai

    if snapshot_date is None:
        target = now_shanghai().date()
    else:
        target = datetime.strptime(snapshot_date, '%Y-%m-%d').date()

    dist = get_distributions(db, family_id)
    family_pnl = family_pnl_cents(db, family_id)
    mf_ledgers = _money_fund_ledgers_with_holdings(db, family_id)
    # 每个货基账户当日收益只计算一次（避免账户级循环内 N+1 重复调用 calculate_money_fund_income）
    mf_income_by_ledger: dict[int, int] = {
        lid: _money_fund_daily_income_cents(db, family_id, target, lid) for lid in mf_ledgers
    }
    ledger_pnl = get_ledger_pnl(db, family_id)
    ledger_distributions = get_ledger_distributions(db, family_id)

    def _write_rows() -> AssetSnapshot:
        """写入家庭级 + 账户级快照行（不 commit，由调用方决定事务边界）。"""
        # 家庭级快照（ledger_id 为 NULL）：既有行为，支撑总资产走势 + 盈亏序列
        family_row = upsert_snapshot(db, family_id=family_id, snapshot_date=target)
        family_row.total_assets = Money.yuan_to_cents(dist['total_assets'])
        family_row.total_liabilities = Money.yuan_to_cents(dist['total_liabilities'])
        family_row.net_worth = Money.yuan_to_cents(dist['net_worth'])
        # ⚠️ [DEPRECATED TD-011] 以下四列读 transactions.realized_pnl（移动加权平均口径），
        # 已废弃为不可用；已实现盈亏唯一真值源 = FIFO（cleared_cycles）。此处仅保留存量兼容写盘，
        # 不得作为盈亏展示真值（前端「已落袋表现」走 FIFO）。
        family_row.realized_pnl_cents = family_pnl['realized_pnl_cents']
        family_row.unrealized_pnl_cents = family_pnl['unrealized_pnl_cents']
        # 注意：本行三列**不再自洽**——`total = realized + unrealized − buy_fee`，而快照表
        # 没有 buy_fee 列，差的一项等于当时累计买入费。这三列本就标注「暂不得直接展示」
        # （见上文 #2132），故不为一项费用加列/加迁移；还原用 `pnl_fees.family_buy_fee_cents`。
        family_row.total_pnl_cents = family_pnl['total_pnl_cents']
        family_row.money_fund_income_cents = sum(mf_income_by_ledger.values()) if mf_ledgers else None

        # 账户级快照（#1181）：同一天为每个有数据的账户各落一行，支撑账户维度走势
        for ledger_id, totals in ledger_distributions.items():
            if not ledger_id:
                # 哨兵键 0 = 无账户归属（游离资产/持仓）。0 不是合法账户 id，落行会
                # 污染账户维度序列；这部分金额已计入家庭级快照，故跳过不单独立行。
                continue
            row = upsert_snapshot(db, family_id=family_id, ledger_id=ledger_id, snapshot_date=target)
            row.total_assets = Money.yuan_to_cents(totals['total_assets'])
            row.total_liabilities = Money.yuan_to_cents(totals['total_liabilities'])
            row.net_worth = Money.yuan_to_cents(totals['net_worth'])
            lp = ledger_pnl.get(
                ledger_id,
                {'realized_pnl_cents': 0, 'unrealized_pnl_cents': 0, 'total_pnl_cents': 0},
            )
            row.realized_pnl_cents = lp['realized_pnl_cents']
            row.unrealized_pnl_cents = lp['unrealized_pnl_cents']
            row.total_pnl_cents = lp['total_pnl_cents']
            row.money_fund_income_cents = mf_income_by_ledger.get(ledger_id)

        # 组合级快照（D135）：只含持仓市值——通用资产 / 孤儿流水没有组合归属，
        # 故组合行 total_liabilities 恒 0，且 Σ组合 ≤ Σ账户 ≤ 家庭（差额不是漏算）。
        for portfolio_id, cents in portfolio_totals(db, family_id).items():
            row = upsert_snapshot(db, family_id=family_id, portfolio_id=portfolio_id, snapshot_date=target)
            row.total_assets = row.net_worth = cents
            row.total_liabilities = 0  # 持仓没有负债语义，通用资产也不归组合 ⇒ 恒 0
        return family_row

    for attempt in (1, 2):
        try:
            family_row = _write_rows()
            db.commit()
            return _snapshot_payload(family_row)
        except IntegrityError:
            db.rollback()
            if attempt == 2:
                raise
    raise RuntimeError('unreachable: 重试循环已穷尽')  # pragma: no cover


def _snapshot_payload(s: AssetSnapshot) -> dict[str, Any]:
    """快照单条输出：金额转元，同比百分比由读取侧计算填充。"""
    return {
        'id': s.id,
        'ledger_id': s.ledger_id,
        'portfolio_id': s.portfolio_id,
        'snapshot_date': s.snapshot_date.isoformat(),
        'total_assets': round(Money.cents_to_yuan(s.total_assets), 2),
        'total_liabilities': round(Money.cents_to_yuan(s.total_liabilities), 2),
        'net_worth': round(Money.cents_to_yuan(s.net_worth), 2),
        # [DEPRECATED TD-011] 以下三列读 transactions.realized_pnl（移动加权平均），已废弃；
        # 已实现盈亏唯一真值源 = FIFO（cleared_cycles），前端「已落袋表现」走它，不消费这里。
        'realized_pnl': round(Money.cents_to_yuan(s.realized_pnl_cents), 2),
        'unrealized_pnl': round(Money.cents_to_yuan(s.unrealized_pnl_cents), 2),
        'total_pnl': round(Money.cents_to_yuan(s.total_pnl_cents), 2),
        # #863 P1-5：当日货基收益（元，自动预估展示用）；无货基时为 0.0
        'money_fund_income': round(Money.cents_to_yuan(s.money_fund_income_cents or 0), 2),
    }


def _pct_change(current: float, base: float | None) -> float | None:
    """同比百分比；无基准或基准为 0 时返回 None（前端降级展示）。"""
    if base is None or base == 0:
        return None
    return round((current - base) / abs(base) * 100, 2)


def get_snapshots(
    db: Session,
    family_id: int = 1,
    start_date: str | None = None,
    end_date: str | None = None,
    ledger_id: int | None = None,
    portfolio_id: int | None = None,
) -> list[dict[str, Any]]:
    """查询资产快照列表（按日期升序），并计算每条相对上月同期 / 去年同期的同比。

    档位（`ledger_id` #1181 / `portfolio_id` D135，互斥、同传抛 `ValueError`）：
    - 传 `ledger_id` → 该**账户级**序列；传 `portfolio_id` → 该**组合级**序列
    - 都不传 → **家庭级**序列（两个维度皆 NULL），保持既有行为不变
    - 组合行只含持仓市值（通用资产 / 孤儿流水没有组合归属，见 `services/snapshot_scope.py`）

    基准取「对应基准日当天或之前最近一条」快照，找不到则为 None：
    - monthly_change_pct：以上月同日为基准
    - yearly_change_pct：以去年同期为基准

    ── 读这批数据前必读（#2132 裁决）──
    本表记的是「**落库那一刻**的当前状态」，``snapshot_date`` 只是**标签**：
    改持仓后历史**不会**更新，回填还会把今天的值贴到历史日期上。故：

    - 这里的同比/环比是「**两次落库时刻**的账面值之比」，不是「两个时点之间的收益」；
    - 要「截至某日」的可回溯时点序列，改用 ``get_pnl_calendar``（``pnl_snapshot_store``，
      #1926）——前端收益日历走的就是那条链，两者不可混用；
    - 返回体里的 ``realized_pnl`` / ``unrealized_pnl`` / ``total_pnl`` /
      ``money_fund_income`` 读的是**流水 realized_pnl 列**（存量库全 0），
      与前端「已落袋表现」的 FIFO 自算口径**不等价**，故前端至今未消费这四列
      （见 docs/spec/tech-debt.md）。
    """
    if portfolio_id is not None:
        # 非法 / 已删除的组合必须 400（与穿透 / 归因同口径），不能安静返回空序列：
        # 空曲线看起来是「还没记录」，而真因是「这个 id 不存在」。
        ensure_portfolio(db, family_id, portfolio_id)
    # 三级行共存一张表：过滤口径（含「不传时只取家庭级」）收在 snapshot_scope。
    q = apply_snapshot_scope(
        db.query(AssetSnapshot).filter(AssetSnapshot.family_id == family_id), ledger_id, portfolio_id
    )
    if start_date:
        q = q.filter(AssetSnapshot.snapshot_date >= datetime.strptime(start_date, '%Y-%m-%d').date())
    if end_date:
        q = q.filter(AssetSnapshot.snapshot_date <= datetime.strptime(end_date, '%Y-%m-%d').date())
    rows = q.order_by(AssetSnapshot.snapshot_date.asc()).all()

    results: list[dict[str, Any]] = []
    for row in rows:
        month = _shift_months(row.snapshot_date, -1)
        year = _shift_months(row.snapshot_date, -12)
        monthly_base = _nearest_before(db, family_id, month, ledger_id, portfolio_id)
        yearly_base = _nearest_before(db, family_id, year, ledger_id, portfolio_id)
        payload = _snapshot_payload(row)
        payload['monthly_change_pct'] = _pct_change(payload['net_worth'], _net_of(monthly_base))
        payload['yearly_change_pct'] = _pct_change(payload['net_worth'], _net_of(yearly_base))
        results.append(payload)
    return results


def _nearest_before(
    db: Session,
    family_id: int,
    boundary: date,
    ledger_id: int | None = None,
    portfolio_id: int | None = None,
) -> Any | None:
    """取指定日期当天或之前最近的一条快照，作为同比基准。

    同比基准必须与当前序列**同一档位**（家庭 / 账户 / 组合），否则会拿家庭总额
    去比账户走势，同比数字没有意义（#1181）。两个参数皆 None = 家庭级作用域。
    """
    q = db.query(AssetSnapshot).filter(AssetSnapshot.family_id == family_id, AssetSnapshot.snapshot_date <= boundary)
    return apply_snapshot_scope(q, ledger_id, portfolio_id).order_by(AssetSnapshot.snapshot_date.desc()).first()


def _net_of(row: Any | None) -> float | None:
    return None if row is None else round(Money.cents_to_yuan(row.net_worth), 2)


def scan_cross_ledger_duplicates(db: Session, family_id: int) -> list[dict]:
    """#1066 / #1020：family 级「幽灵重复」扫描（非阻断预警）。

    背景：#1065 将导入去重作用域降为 ledger 级后，用户可能无意中对同一份交割单
    在多个账本各导一次，造成交易/收益翻倍。本扫描在 family 级识别「同一笔交易
    疑似出现在多个账本」的组，供前端软提示横幅指名来源账本。

    判定口径（务实近似）：
    - transactions 表未持久化 source，无法反解精确 import_hash，故用内容指纹
      (confirm_date, symbol, txn_type, amount) 作为近似判重键；
    - 同一指纹落在 >=2 个不同 ledger_id 的「成功」交易，视为疑似跨账本重复；
    - 排除 ledger_id 为 NULL 的影子记录与 status != 'success' 的行；
    - 占位历史哈希（legacy|*）天然唯一不会触发，无需特判。
    - 注意：持仓（positions）不做此扫描——同一标的跨账本持有两个持仓可能是
      合法分散持有，误报率高；重复风险主要在交易流水层。

    #2151：返回值扩展 `fingerprint` / `symbol_identity` / `transactions`：
    - `fingerprint`：稳定 id（见 `build_ghost_fingerprint`），供忽略记录定位；
    - `symbol_identity`：**归一身份**，同一个标的的不同写法（`600519` / `SH600519`）从此归为一组，不再因写法差异漏报（此前按字面量 symbol 分组，实测漏报）；
    - `transactions`：组内明细（id / ledger_id / quantity / price / 日期），供对账工作台域 D 直接展示「删掉多余那一份」。

    返回：每组 {fingerprint, symbol, symbol_identity, display_name, confirm_date, txn_type,
              amount_yuan, ledger_ids, ledger_names, count, transactions}；display_name 取 positions.name 优先
    """
    ledger_name_map = {led.id: led.name for led in db.query(Ledger).filter(Ledger.family_id == family_id).all()}

    # #2151：身份归一须在分组前，故从 SQL 聚合退回 Python 分组——`GROUP BY symbol`
    # 按字面量会把 600519 / SH600519 拆成两组、各自不足 2 账本而被静默滤掉。
    # 集合已被 family + 非空 ledger + success 收敛；将来若成瓶颈，正解是持久化身份键
    # （positions.symbol_norm 先例 #1662），而非回到字面量分组。
    rows = (
        db.query(
            Transaction.id,
            Transaction.confirm_date,
            Transaction.symbol,
            Transaction.asset_type,
            Transaction.txn_type,
            Transaction.amount,
            Transaction.quantity,
            Transaction.price,
            Transaction.ledger_id,
            Transaction.position_name,
        )
        .filter(
            Transaction.family_id == family_id,
            Transaction.ledger_id.isnot(None),
            Transaction.status == 'success',
        )
        .all()
    )

    grouped: dict[tuple, list[Any]] = defaultdict(list)
    for row in rows:
        grouped[
            (
                row.confirm_date,
                symbol_identity(row.symbol or '', row.asset_type),
                row.txn_type,
                row.amount,
            )
        ].append(row)

    display_names = ghost_display_names(db, family_id, grouped.values())
    result: list[dict] = []
    for (confirm_date, identity, txn_type, amount), txns in grouped.items():
        ledger_ids = sorted({int(t.ledger_id) for t in txns})
        if len(ledger_ids) < 2:
            continue
        symbol = next((t.symbol for t in txns if t.symbol), None)
        result.append(
            {
                'fingerprint': build_ghost_fingerprint(confirm_date, identity, txn_type, amount, ledger_ids),
                'symbol': symbol,
                'display_name': first_display_name(txns, display_names),
                'symbol_identity': identity,
                'confirm_date': confirm_date.isoformat() if confirm_date else None,
                'txn_type': txn_type,
                'amount_yuan': round(Money.cents_to_yuan(amount), 2),
                'ledger_ids': ledger_ids,
                'ledger_names': [ledger_name_map.get(lid, f'账本{lid}') for lid in ledger_ids],
                'count': len(txns),
                'transactions': [
                    {
                        'id': t.id,
                        'ledger_id': t.ledger_id,
                        'ledger_name': ledger_name_map.get(t.ledger_id, f'账本{t.ledger_id}'),
                        'quantity': round(Money.min_unit_to_shares(t.quantity), 4),
                        'price': round(Money.price_units_to_yuan(t.price), 4),
                        'amount_yuan': round(Money.cents_to_yuan(t.amount), 2),
                    }
                    # 组内按账本、流水 id 升序：展示顺序稳定，便于「留一份、删一份」时对上号
                    for t in sorted(txns, key=lambda t: (t.ledger_id, t.id))
                ],
            }
        )

    # 按涉及账本数、笔数降序，最可疑的排前面
    result.sort(key=lambda x: (len(x['ledger_ids']), x['count']), reverse=True)
    return result


def build_ghost_fingerprint(
    confirm_date: Any, symbol_identity_value: str, txn_type: str, amount: int, ledger_ids: list[int]
) -> str:
    """「幽灵重复」组指纹（#2151）：跨账本重复交易的稳定 id。

    WHY 不含字面量 symbol：同一个标的的写法变体（`600519` / `SH600519`）不应产生两个
    指纹——忽略其一后另一写法又冒出来，正是这次要消灭的形态。
    用调用方传入的**已归一**身份（`core.symbol_utils.symbol_identity`），本函数不自己解析代码。

    WHY 含 ledger_ids：`#2151` 的关键边界——「忽略了 A、B 两家的重复，后来 C 家又导入了一份」
    是一组**新的**问题（三家重复），必须重新露面。若指纹只含内容维度，旧忽略会把新问题
    连同静默吞掉。账本集合升序拼接，保证顺序无关。

    代价（已知假阴性）：同一组「先忽略 → 后来某账本把那份删了」会得到新指纹而重新提示。
    这是**有意的**方向选择——「重新提示一个已解决的组」是可容忍的噪声，
    「静默吞掉一个新的重复」是不可容忍的漏报。
    """
    payload = '|'.join(
        [
            str(confirm_date),
            symbol_identity_value or '',
            txn_type or '',
            str(amount),
            ','.join(str(x) for x in sorted(set(ledger_ids))),
        ]
    )
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def list_fund_valuation_rows(db: Session, query_date: date, fund_code: str | None = None) -> list[dict]:
    """#2141/#2142：某日收盘估值定格清单（只读）。

    返回该日定格行（fund_code / estimated_nav / change_pct /
    source / source_time / status / official_nav / deviation / deviation_pct），
    按 fund_code 升序；`fund_code` 非空时只返回该基金。
    estimated_nav / change_pct / official_nav / deviation / deviation_pct
    是 SafeNumeric（Decimal），API 序列化转 float。

    status='confirmed' 时 official_nav/deviation/deviation_pct 有值
    （官方净值副本与偏差，#2142 对照 job 落库）；status='estimated' 时三列均为 null。
    """
    stmt = db.query(
        FundValuationDaily.fund_code,
        FundValuationDaily.estimated_nav,
        FundValuationDaily.change_pct,
        FundValuationDaily.source,
        FundValuationDaily.source_time,
        FundValuationDaily.status,
        FundValuationDaily.official_nav,
        FundValuationDaily.deviation,
        FundValuationDaily.deviation_pct,
    ).filter(FundValuationDaily.est_date == query_date)
    if fund_code:
        stmt = stmt.filter(FundValuationDaily.fund_code == fund_code.strip())
    rows = stmt.order_by(FundValuationDaily.fund_code).all()
    return [
        {
            'fund_code': r[0],
            'estimated_nav': float(r[1]) if r[1] is not None else None,
            'change_pct': float(r[2]) if r[2] is not None else None,
            'source': r[3],
            'source_time': r[4],
            'status': r[5],
            'official_nav': float(r[6]) if r[6] is not None else None,
            'deviation': float(r[7]) if r[7] is not None else None,
            'deviation_pct': float(r[8]) if r[8] is not None else None,
        }
        for r in rows
    ]
