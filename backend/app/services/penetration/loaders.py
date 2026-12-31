# -*- coding: utf-8 -*-
"""持仓穿透（#870）：loaders（从 penetration.py 拆出，M28 步骤4）。"""

from collections import defaultdict
from typing import Any, Iterable, Optional

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.core.constants import EXCHANGE_RATES
from app.domains.funds.models import FundHolding, FundIndustryAlloc
from app.domains.securities.models import SecurityIndustryMap
from app.services.common.scope import filter_positions_by_scope
from app.services.fund.fund_utils import (
    is_cash_equivalent_position,
    resolve_money_fund_flags_strict,
)
from app.services.position.position_valuation import market_value_cents

# 复用 summary_service 的持仓加载器（同一过滤口径：active only）。
# 跨模块引用「私有」函数是刻意的：口径只有一份，比各自查一遍更不容易漂。
from app.services.summary import _load_user_assets

from .constants import _PENETRABLE_TYPES, BASIS_FULL, REASON_CASH_EQUIVALENT, REASON_INDUSTRY_MAP_MISSING
from .types import _AllocRecord, _business_code, _HoldingRecord, _Leg


def _load_industry_map(db: Session, codes: Iterable[str], scheme: str) -> dict[str, _AllocRecord]:
    """加载各基金**自身最新报告期**的行业配置：`{fund_code: _AllocRecord}`。

    刻意不做全局 `max(report_period)`——见模块头口径 5。
    """
    code_list = [c for c in {c for c in codes if c}]
    if not code_list:
        return {}

    latest = (
        db.query(
            FundIndustryAlloc.fund_code.label('fund_code'),
            func.max(FundIndustryAlloc.report_period).label('rp'),
        )
        .filter(FundIndustryAlloc.fund_code.in_(code_list), FundIndustryAlloc.scheme == scheme)
        .group_by(FundIndustryAlloc.fund_code)
        .subquery()
    )
    rows = (
        db.query(FundIndustryAlloc)
        .join(
            latest,
            and_(
                FundIndustryAlloc.fund_code == latest.c.fund_code,
                FundIndustryAlloc.report_period == latest.c.rp,
            ),
        )
        .filter(FundIndustryAlloc.scheme == scheme)
        .all()
    )

    out: dict[str, _AllocRecord] = {}
    for row in rows:
        rec = out.get(row.fund_code)
        if rec is None:
            rec = _AllocRecord(report_period=row.report_period)
            out[row.fund_code] = rec
        rec.items.append((row.industry_code, row.industry_name, float(row.ratio or 0)))
    return out


def _load_security_industry_map(db: Session, codes: Iterable[str], scheme: str) -> dict[str, tuple[str, str]]:
    """直持证券的「代码 → (行业代码, 行业名)」映射（#1981）。

    **刻意与 :func:`_load_industry_map` 分开两张表读**：那张是**基金**的报告期行业配置
    （带 `report_period` 与 `ratio`，要按「各自最新报告期」去重），本表是**证券**的行业
    归属（无期间、无比例，一码一条）。混用会让「按报告期去重」的逻辑把证券映射也按期
    切一遍，或者反之——两套口径的键根本不同。

    ``scheme`` 显式入参：证监会门类（``csrc``，与基金侧同口径、**主口径**）与申万一级
    （``sw1``，细粒度、只进 ``other_schemes`` 单列）各自取，互不混用。
    """
    code_list = sorted({c for c in codes if c})
    if not code_list:
        return {}

    rows = (
        db.query(SecurityIndustryMap.symbol, SecurityIndustryMap.industry_code, SecurityIndustryMap.industry_name)
        .filter(SecurityIndustryMap.scheme == scheme, SecurityIndustryMap.symbol.in_(code_list))
        .all()
    )
    return {sym: (code, name or '') for sym, code, name in rows}


def _other_scheme_note(scheme_key: str, label: str) -> str:
    """非主口径的覆盖范围说明（#1981 起**按体系分述**）。

    原先是一句写死的「GICS 只标注港股」。加入申万一级后这句话对 ``sw1`` 不成立——
    ``sw1`` 恰恰**只**覆盖直持腿（基金侧没有申万口径），两者互补而非重叠，
    用同一句话会把一个高覆盖率的体系描述成残缺的，前端也会照着错误地降级展示。
    """
    if scheme_key == 'gics':
        return (
            f'{label} 仅覆盖基金持仓的一部分（实测 GICS 只标注港股），'
            '行业合计远低于参与基金市值，不可当作独立穿透口径与主口径并列展示。'
        )
    if scheme_key == 'sw1':
        return (
            f'{label} 只覆盖**直持**股票 / 可转债——基金侧行业配置只有证监会门类、没有申万口径。'
            '故它与主口径的基金部分**互补而不重叠**；`direct_industries` 即其全部覆盖范围，'
            '与主口径 `industries`（基金部分）相加才是申万一级的完整分布。'
        )
    return f'{label} 覆盖范围有限，不可当作独立穿透口径与主口径并列展示。'


def _direct_view_unmapped_reason(label: str, mapped_cents: int, unmapped_cents: int) -> str | None:
    """直持视图的「未映射」成因说明（#2617）。

    真实库上 ``security_industry_maps`` 只有申万一级、没有证监会门类，于是默认
    ``csrc`` 口径下**所有**直持腿都落进未映射，行业列表为空。此时若只给一个
    空列表 + 一笔「未映射」金额，用户会误判成计算缺陷；故把成因如实带出。
    """
    if unmapped_cents <= 0:
        return None
    if mapped_cents <= 0:
        return (
            f'当前口径（{label}）下没有直持标的的「个股→行业」映射，直持部分全部计入未映射。'
            '这是映射数据源缺口、不是计算缺陷——可切换到有直持映射的口径查看（见「非主口径」）。'
        )
    return f'部分直持标的在 {label} 口径下无「个股→行业」映射，已计入未映射。'


def _load_holding_map(db: Session, codes: Iterable[str]) -> dict[str, _HoldingRecord]:
    """加载各基金**自身最新报告期**的个股持仓：`{fund_code: _HoldingRecord}`。

    同一报告期内 `full` 与 `top10` 可能并存（实测：季报只有 top10、半年报全量），
    组内**优先 full**，无 full 才用 top10 并据此打标。
    """
    code_list = [c for c in {c for c in codes if c}]
    if not code_list:
        return {}

    latest = (
        db.query(
            FundHolding.fund_code.label('fund_code'),
            func.max(FundHolding.report_period).label('rp'),
        )
        .filter(FundHolding.fund_code.in_(code_list))
        .group_by(FundHolding.fund_code)
        .subquery()
    )
    rows = (
        db.query(FundHolding)
        .join(
            latest,
            and_(
                FundHolding.fund_code == latest.c.fund_code,
                FundHolding.report_period == latest.c.rp,
            ),
        )
        .all()
    )

    grouped: dict[str, list[Any]] = defaultdict(list)
    for row in rows:
        grouped[row.fund_code].append(row)

    out: dict[str, _HoldingRecord] = {}
    for code, group in grouped.items():
        full = [r for r in group if r.holding_basis == BASIS_FULL]
        chosen = full or group
        basis = BASIS_FULL if full else (chosen[0].holding_basis or 'unknown')
        out[code] = _HoldingRecord(report_period=chosen[0].report_period, basis=basis, rows=chosen)
    return out


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def _load_and_classify_positions(db: Session, family_id: int, ledger_id: Optional[int], portfolio_id: Optional[int]):
    positions, _assets = _load_user_assets(db, family_id)
    # 三级口径唯一解析出口（#2595）：与归因 / 超额同一条组合语义（显式归属 +
    # 成员账本继承），禁止在本模块内手写成员账本查询——口径漂移会破坏「Σ 账户 ≡ 家庭」。
    positions = filter_positions_by_scope(db, family_id, positions, ledger_id=ledger_id, portfolio_id=portfolio_id)

    # 场内货币 ETF（如 511990 华宝添益）以 asset_type='etf' 录入时 is_money_fund
    # 为 False（写路径 #1661：显式 etf 类型一律 False，绝不落回名录），分流只看
    # 类型会把它当普通 ETF → 永远报 etf_holding_missing（假缺口：它本质无股票
    # 敞口）。这里只在**读侧**补判：仅对 etf 持仓批量查一次名录，取 strict
    # 明确确认为货币型（True）的归一代码进豁免集。
    # 键一致性：返回值键 = normalize_fund_code(symbol)，leg.code =
    # _business_code(...) 最终同样 normalize_fund_code，对 SH511990 /
    # EXCHANGE:SH511990 / 裸 511990 三种形态产出一致，可直接比较。
    # 为什么不动写侧置 is_money_fund=True：position_price_job 见
    # money_fund / is_money_fund 会按面值 1.0000 回写 current_price，而场内
    # 货基 ETF 每份约 100 元，市值会塌约 100 倍（#1661 同型事故）。
    etf_symbols = [getattr(p, 'symbol', '') or '' for p in positions if (getattr(p, 'asset_type', None) or '') == 'etf']
    money_fund_etf_codes: set[str] = set()
    if etf_symbols:
        # strict 内部已捕获 market 域不可达异常并全返 None，无需再包 try；
        # None（名录没说话）不进豁免集——维持现状走 fund_leg，不猜。
        flags = resolve_money_fund_flags_strict(etf_symbols)
        money_fund_etf_codes = {code for code, is_money in flags.items() if is_money is True}

    # ── 1. 逐持仓定值 + 分流 ──────────────────────────────────────────────
    fund_legs: list[_Leg] = []
    direct_legs: list[_Leg] = []
    total_cents = 0

    for p in positions:
        rate = EXCHANGE_RATES.get(getattr(p, 'currency', None), 1.0)
        cents = market_value_cents(p, rate=rate)
        if cents <= 0:
            continue

        leg = _Leg(
            symbol=getattr(p, 'symbol', '') or '',
            name=getattr(p, 'name', '') or '',
            asset_type=getattr(p, 'asset_type', None),
            value_cents=cents,
            code=_business_code(getattr(p, 'symbol_norm', '') or '', getattr(p, 'symbol', '') or ''),
        )
        total_cents += cents

        if is_cash_equivalent_position(p) or ((leg.asset_type or '') == 'etf' and leg.code in money_fund_etf_codes):
            # 货基 / 逆回购：本质无股票敞口，归未穿透但**不是**数据缺口。
            # 场内货币 ETF（511990 类）同理：名录（strict）明确货币型即归此桶。
            leg.reason = REASON_CASH_EQUIVALENT
            direct_legs.append(leg)
        elif (leg.asset_type or '') in _PENETRABLE_TYPES:
            fund_legs.append(leg)
        else:
            # 直持股票 / 可转债：有行业属性，但缺「个股→行业」映射
            leg.reason = REASON_INDUSTRY_MAP_MISSING
            direct_legs.append(leg)
    return fund_legs, direct_legs, total_cents


def _load_primary_allocations(db: Session, fund_legs: list[_Leg], scheme: str):
    # ── 2. 行业层穿透（主口径 + 其它体系单列）────────────────────────────
    fund_cents = sum(leg.value_cents for leg in fund_legs)
    fund_codes = [leg.code for leg in fund_legs if leg.code]
    primary_map = _load_industry_map(db, fund_codes, scheme)
    return fund_cents, fund_codes, primary_map


def _map_direct_legs(db: Session, direct_legs: list[_Leg], scheme: str):
    # ── 直持腿的行业映射（#1981）────────────────────────────────────────
    # 只对「因缺映射而未穿透」的直持腿生效：**现金等价物（货基 / 逆回购）不参与映射**
    # ——它本质无股票敞口，即便代码碰巧撞上某行业也不该被归类，那等于把现金算成
    # 某个行业的暴露。
    #
    # 命中即把 ``reason`` 清空：它不再是缺口，下面的行业层会把它全额并进去。
    # 未命中的**保持原样**，仍在 ``unpenetrated`` 里带 ``industry_map_missing`` ——
    # 这正是验收第 2 条要求的「不得凭空调出 0 值行业」。
    mappable = [leg for leg in direct_legs if leg.reason == REASON_INDUSTRY_MAP_MISSING and leg.code]
    direct_map = _load_security_industry_map(db, [leg.code for leg in mappable], scheme)
    mapped_direct = [leg for leg in mappable if leg.code in direct_map]
    for leg in mapped_direct:
        leg.reason = None
    return mappable, direct_map, mapped_direct
