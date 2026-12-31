# -*- coding: utf-8 -*-
"""持仓穿透（#870）：aggregation（从 penetration.py 拆出，M28 步骤4）。"""

# 复用 summary_service 的持仓加载器（同一过滤口径：active only）。
# 跨模块引用「私有」函数是刻意的：口径只有一份，比各自查一遍更不容易漂。
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy.orm import Session

from .constants import (
    REASON_CASH_EQUIVALENT,
    REASON_ETF_HOLDING_MISSING,
    REASON_FUND_ALLOC_MISSING,
    REASON_INDUSTRY_MAP_MISSING,
    REASON_LABELS,
    SCHEME_LABELS,
)
from .loaders import (
    _direct_view_unmapped_reason,
    _load_holding_map,
    _load_industry_map,
    _load_security_industry_map,
    _other_scheme_note,
)
from .types import _AllocRecord, _cny, _Leg, _ratio, _share


def _accumulate_fund_industries(fund_legs: list[_Leg], primary_map: dict[str, _AllocRecord], direct_legs: list[_Leg]):
    penetrated_cents = 0
    industry_cents: dict[str, int] = defaultdict(int)
    industry_names: dict[str, str] = {}
    industry_funds: dict[str, set[str]] = defaultdict(set)
    residual_cents = 0
    # 按**基金码**去重（同一基金可能在多个账本各有一条持仓，那是同一份报告期口径），
    # 出参语义是「多少只基金用的哪一期」，不是「多少条持仓」。
    period_funds: dict[str, set[str]] = defaultdict(set)
    # 只收「仍带 reason」的腿：命中映射的直持腿已转入行业分布，不再是缺口（#1981）
    unpenetrated: list[_Leg] = [leg for leg in direct_legs if leg.reason is not None]

    for leg in fund_legs:
        rec = primary_map.get(leg.code)
        # ratio <= 0 的行是脏数据（表上唯一键挡不住 0 值行）。若某基金的行全为 0，
        # 必须按未穿透处理 —— 否则它会被计进 `penetrated_cny` 却贡献不出任何行业，
        # 让用户看到「已穿透 60%」但行业列表是空的。
        usable = [(c, n, r) for c, n, r in (rec.items if rec else []) if r > 0]
        if not usable:
            # ETF 与无行业记录的基金分开报因：前者缺底层持仓，后者缺行业配置
            leg.reason = REASON_ETF_HOLDING_MISSING if leg.asset_type == 'etf' else REASON_FUND_ALLOC_MISSING
            unpenetrated.append(leg)
            continue

        penetrated_cents += leg.value_cents
        period_funds[rec.report_period].add(leg.code)
        allocated = 0
        for industry_code, industry_name, ratio_pct in usable:
            part = _share(leg.value_cents, ratio_pct)
            industry_cents[industry_code] += part
            allocated += part
            industry_funds[industry_code].add(leg.code)
            if industry_code not in industry_names and industry_name:
                industry_names[industry_code] = industry_name
        # ratio 合计不足 100% 的差额 = 该基金的**债券 / 现金 / 其他**资产。
        # 实测这不是误差：99 只 csrc 基金里 34 只合计 90~100、32 只 70~90、20 只 40~70、
        # 13 只 <40（债基 / 指数联接基金的股票仓位本就极低）。故不摊进行业、不归一化。
        residual_cents += leg.value_cents - allocated
    return (
        unpenetrated,
        penetrated_cents,
        industry_cents,
        industry_names,
        industry_funds,
        residual_cents,
        period_funds,
    )


def _accumulate_mapped_direct_and_build_industries(
    mapped_direct: list[_Leg],
    direct_map: dict[str, tuple[str, str]],
    industry_cents: dict[str, int],
    industry_names: dict[str, str],
    industry_funds: dict[str, set[str]],
    penetrated_cents: int,
    total_cents: int,
):
    # ── 直持腿并入行业分布（#1981）──────────────────────────────────────
    # 直持股票没有 report_period / ratio 可摊：**全额**归到它自己的行业。
    # 它不进 period_funds（那是「多少只基金用的哪一期报告」的语义，直持腿不是基金、
    # 也没有报告期），改用 direct_counts 单独计数。
    direct_counts: dict[str, int] = defaultdict(int)
    # #2617 直接持有口径（图 A）：直持腿按行业聚合的**金额**，只服务展示层，
    # 不参与主口径任何比率计算——主口径的行业分布已在上面合并完成。
    direct_industry_cents: dict[str, int] = defaultdict(int)
    direct_industry_names: dict[str, str] = {}
    for leg in mapped_direct:
        industry_code, industry_name = direct_map[leg.code]
        industry_cents[industry_code] += leg.value_cents
        penetrated_cents += leg.value_cents
        direct_industry_cents[industry_code] += leg.value_cents
        if industry_name and industry_code not in direct_industry_names:
            direct_industry_names[industry_code] = industry_name
        direct_counts[industry_code] += 1
        if industry_name and industry_code not in industry_names:
            industry_names[industry_code] = industry_name

    industries = [
        {
            'code': code,
            'name': industry_names.get(code) or code,
            'value_cny': _cny(value),
            'ratio_of_total': _ratio(value, total_cents),
            'ratio_of_penetrated': _ratio(value, penetrated_cents),
            'fund_count': len(industry_funds[code]),
            # 直持腿命中数（#1981）：与 fund_count 分开，因为两者语义不同——
            # 前者是「多少只基金的行业配置里有它」，后者是「多少只直持证券归它」。
            'direct_count': direct_counts.get(code, 0),
        }
        for code, value in sorted(industry_cents.items(), key=lambda kv: -kv[1])
    ]
    return penetrated_cents, industries, direct_industry_cents, direct_industry_names


def _direct_other_industries(
    db: Session, mappable: list[_Leg], scheme: str
) -> tuple[dict[str, int], dict[str, str]]:
    """直持腿在其他分类体系下的行业分布（不与主口径 agg 混算）。"""
    direct_other_map = _load_security_industry_map(db, [leg.code for leg in mappable], scheme)
    direct_agg: dict[str, int] = defaultdict(int)
    direct_names: dict[str, str] = {}
    for leg in mappable:
        hit = direct_other_map.get(leg.code)
        if hit is None:
            continue
        direct_code, direct_name = hit
        direct_agg[direct_code] += leg.value_cents
        if direct_name and direct_code not in direct_names:
            direct_names[direct_code] = direct_name
    return direct_agg, direct_names


def _other_scheme_notes(
    db: Session,
    *,
    scheme: str,
    fund_codes: list[str],
    fund_legs: list[_Leg],
    mappable: list[_Leg],
    fund_cents: int,
    total_cents: int,
):
    # ── 3. 其它分类体系单列（禁止并入主口径）────────────────────────────
    # 注意语义：非主口径**不是**「另一套等价分类」，而是「同一批基金里另一块敞口」。
    # 实测 GICS 只标注基金持仓中的港股部分（44 只基金有 gics 行，行业合计仅占参与
    # 基金市值的个位数百分比，residual 高达 90%），故必须带 `covered_ratio_of_fund`
    # 与 `note`，否则前端会把它当独立穿透率并列展示。
    other_schemes: dict[str, Any] = {}
    for other in sorted(set(SCHEME_LABELS) - {scheme}):
        other_map = _load_industry_map(db, fund_codes, other)
        agg: dict[str, int] = defaultdict(int)
        names: dict[str, str] = {}
        covered_cents = 0
        for leg in fund_legs:
            rec = other_map.get(leg.code)
            if rec is None:
                continue
            usable_other = [(c, n, r) for c, n, r in rec.items if r > 0]
            if not usable_other:
                continue
            covered_cents += leg.value_cents
            for industry_code, industry_name, ratio_pct in usable_other:
                agg[industry_code] += _share(leg.value_cents, ratio_pct)
                if industry_code not in names and industry_name:
                    names[industry_code] = industry_name

        # 直持腿在该体系下的分布（#1981），**单列**而不是并进 agg：
        # `covered_cny` / `covered_ratio_of_fund` 的分母是「参与基金市值」，把直持腿
        # 混进分子会让这个比值失真（甚至 > 1）。单列后前端可自行把两者相加，
        # 而 `industries` 仍是纯基金口径、`covered_ratio` 语义不变。
        direct_agg, direct_names = _direct_other_industries(db, mappable, other)

        # 两侧都空才算这一体系没有数据。**不能只看 agg**：申万一级在基金侧
        # 没有对应记录（`fund_industry_allocs` 只有 csrc / gics），只有直持腿有，
        # 若沿用旧的 `if not agg: continue`，sw1 会被整条跳过、白采一遍。
        if not agg and not direct_agg:
            continue
        industry_total = sum(agg.values())
        label = SCHEME_LABELS.get(other, other)
        other_schemes[other] = {
            'label': label,
            'covered_cny': _cny(covered_cents),
            'covered_ratio_of_fund': _ratio(covered_cents, fund_cents),
            'industry_total_cny': _cny(industry_total),
            'industry_ratio_of_covered': _ratio(industry_total, covered_cents),
            'note': _other_scheme_note(other, label),
            'industries': [
                {
                    'code': code,
                    'name': names.get(code) or code,
                    'value_cny': _cny(value),
                    'ratio_of_total': _ratio(value, total_cents),
                }
                for code, value in sorted(agg.items(), key=lambda kv: -kv[1])
            ],
            # 直持腿在该体系下的行业分布（#1981），与上面 `industries`（基金部分）
            # 互补不重叠，相加才是该体系的完整分布
            'direct_industries': [
                {
                    'code': code,
                    'name': direct_names.get(code) or code,
                    'value_cny': _cny(value),
                    'ratio_of_total': _ratio(value, total_cents),
                }
                for code, value in sorted(direct_agg.items(), key=lambda kv: -kv[1])
            ],
        }
    return other_schemes


def _accumulate_stock_coverage(db: Session, fund_codes: list[str], fund_legs: list[_Leg]):
    # ── 4. 个股层（basis 打标；季报仅前十大，不可与行业层混看）────────────
    holding_map = _load_holding_map(db, fund_codes)
    stock_cents: dict[str, int] = defaultdict(int)
    stock_names: dict[str, str] = {}
    stock_funds: dict[str, set[str]] = defaultdict(set)
    stock_coverage_cents = 0
    basis_counter: Counter[str] = Counter()
    basis_periods: dict[str, str] = {}

    for leg in fund_legs:
        rec = holding_map.get(leg.code)
        if rec is None or not rec.rows:
            continue
        stock_coverage_cents += leg.value_cents
        basis_counter[rec.basis] += 1
        basis_periods.setdefault(rec.basis, rec.report_period)
        for row in rec.rows:
            stock_code = row.stock_code or ''
            ratio_pct = float(row.ratio or 0)
            if not stock_code or ratio_pct <= 0:
                continue
            stock_cents[stock_code] += _share(leg.value_cents, ratio_pct)
            stock_funds[stock_code].add(leg.code)
            if stock_code not in stock_names and row.stock_name:
                stock_names[stock_code] = row.stock_name
    return (
        stock_cents,
        stock_names,
        stock_funds,
        stock_coverage_cents,
        basis_counter,
        basis_periods,
    )


def _rank_and_truncate_stocks(
    stock_cents: dict[str, int],
    stock_names: dict[str, str],
    stock_funds: dict[str, set[str]],
    total_cents: int,
    top_n: int,
):
    ranked = sorted(stock_cents.items(), key=lambda kv: -kv[1])
    truncated = 0
    if top_n > 0 and len(ranked) > top_n:
        truncated = sum(value for _, value in ranked[top_n:])
        ranked = ranked[:top_n]

    stocks = [
        {
            'code': code,
            'name': stock_names.get(code) or code,
            'value_cny': _cny(value),
            'ratio_of_total': _ratio(value, total_cents),
            'holder_fund_count': len(stock_funds[code]),
        }
        for code, value in ranked
    ]
    if truncated:
        stocks.append(
            {
                'code': '__other__',
                'name': '其他',
                'value_cny': _cny(truncated),
                'ratio_of_total': _ratio(truncated, total_cents),
                'holder_fund_count': 0,
            }
        )
    return stocks


def _industry_sections(
    *,
    fund_legs: list[_Leg],
    direct_legs: list[_Leg],
    primary_map: dict[str, list[tuple[str, str, Decimal]]],
    direct_map: dict[str, tuple[str, str]],
    mapped_direct: list[_Leg],
    total_cents: int,
):
    """基金行业聚合 → 直持腿并入 → `industries` 段（#1981 的守恒口径在此落地）。

    Returns:
        `(unpenetrated, penetrated_cents, industries, direct_industry_cents,
        direct_industry_names, residual_cents, period_funds)`——后半段还要用中间量，
        故一起返回，避免调用方再拼一次累加器。
    """
    (
        unpenetrated,
        penetrated_cents,
        industry_cents,
        industry_names,
        industry_funds,
        residual_cents,
        period_funds,
    ) = _accumulate_fund_industries(fund_legs, primary_map, direct_legs)

    penetrated_cents, industries, direct_industry_cents, direct_industry_names = (
        _accumulate_mapped_direct_and_build_industries(
            mapped_direct,
            direct_map,
            industry_cents,
            industry_names,
            industry_funds,
            penetrated_cents,
            total_cents,
        )
    )
    return (
        unpenetrated,
        penetrated_cents,
        industries,
        direct_industry_cents,
        direct_industry_names,
        residual_cents,
        period_funds,
    )


class _Amounts(NamedTuple):
    """各段汇总都要用到的三个金额（元分），一次算出避免重复求和。"""

    direct: int
    cash_equiv: int
    mapped_direct: int


def _coverage_block(
    *,
    direct_legs: list[_Leg],
    mapped_direct: list[_Leg],
    unpenetrated: list[_Leg],
    total_cents: int,
    fund_cents: int,
    penetrated_cents: int,
) -> tuple[dict[str, Any], _Amounts]:
    """覆盖汇总：`(coverage 段, 后续段共用的三个金额)`。

    三层守恒是硬口径：`penetrated_cny + unpenetrated_cny == total_value_cny`。
    """
    direct_cents = sum(leg.value_cents for leg in direct_legs if leg.reason == REASON_INDUSTRY_MAP_MISSING)
    cash_equiv_cents = sum(leg.value_cents for leg in direct_legs if leg.reason == REASON_CASH_EQUIVALENT)
    # #1981：命中映射的直持腿**已并入 penetrated_cents**，故这里只是把它单列出来做
    # 透明度（用户能看到「直持有多少已按行业归类」），**绝不能再计入 direct_cny**，
    # 否则同一笔钱会被算两次、守恒立刻破。
    mapped_direct_cents = sum(leg.value_cents for leg in mapped_direct)
    unpenetrated_fund_cents = sum(
        leg.value_cents for leg in unpenetrated if leg.reason in (REASON_FUND_ALLOC_MISSING, REASON_ETF_HOLDING_MISSING)
    )
    coverage = {
        'penetrated_cny': _cny(penetrated_cents),
        'unpenetrated_cny': _cny(total_cents - penetrated_cents),
        'penetrated_ratio': _ratio(penetrated_cents, total_cents),
        'fund_cny': _cny(fund_cents),
        'direct_cny': _cny(direct_cents),
        # #1981：直持腿已按行业归类的金额（**已含在 penetrated_cny 内**，此处仅作拆分展示）
        'mapped_direct_cny': _cny(mapped_direct_cents),
        'cash_equivalent_cny': _cny(cash_equiv_cents),
        'unpenetrated_fund_cny': _cny(unpenetrated_fund_cents),
    }
    return coverage, _Amounts(
        direct=direct_cents,
        cash_equiv=cash_equiv_cents,
        mapped_direct=mapped_direct_cents,
    )


def _direct_view_block(
    *,
    direct_industry_cents: dict[str, int],
    direct_industry_names: dict[str, str],
    amounts: _Amounts,
    fund_cents: int,
    total_cents: int,
    scheme: str,
) -> dict[str, Any]:
    """直接持有口径（图 A）：基金整块不拆底层，各项合计 = 持仓总市值。"""
    return {
        'industries': [
            {
                'code': code,
                'name': direct_industry_names.get(code) or code,
                'value_cny': _cny(value),
                'ratio_of_total': _ratio(value, total_cents),
            }
            for code, value in sorted(direct_industry_cents.items(), key=lambda kv: -kv[1])
        ],
        'mapped_cny': _cny(amounts.mapped_direct),
        'mapped_ratio': _ratio(amounts.mapped_direct, total_cents),
        'fund_cny': _cny(fund_cents),
        'fund_ratio': _ratio(fund_cents, total_cents),
        # 现金等价物**从 unmapped 里拆出来单列**：货基/逆回购本质无股票敞口，
        # 与「有待补数据源的映射缺口」不是一回事，混在一起会让缺口看起来更大。
        'cash_equivalent_cny': _cny(amounts.cash_equiv),
        'cash_equivalent_ratio': _ratio(amounts.cash_equiv, total_cents),
        'unmapped_cny': _cny(amounts.direct),
        'unmapped_ratio': _ratio(amounts.direct, total_cents),
        # #2617 诚实降级：主口径没有「个股→行业」映射时，直持图必然为空。
        # 这不是计算缺陷，把原因显式带出去，避免用户把空图读成 bug。
        'mapping_available': amounts.mapped_direct > 0,
        'unmapped_reason': _direct_view_unmapped_reason(
            SCHEME_LABELS.get(scheme, scheme), amounts.mapped_direct, amounts.direct
        ),
        'total_cny': _cny(total_cents),
        'note': '持仓结构口径：基金整块显示为「基金」不拆底层；各项合计 = 持仓总市值，'
        '与穿透持仓图对照才看得出基金的行业敞口',
    }


def _unpenetrated_rows(unpenetrated: list[_Leg], total_cents: int) -> list[dict[str, Any]]:
    """未穿透逐条：金额降序，每条带 `reason` / `reason_label`（前端按枚举展示）。"""
    return [
        {
            'symbol': leg.symbol,
            'name': leg.name,
            'asset_type': leg.asset_type,
            'value_cny': _cny(leg.value_cents),
            'ratio_of_total': _ratio(leg.value_cents, total_cents),
            'reason': leg.reason,
            'reason_label': REASON_LABELS.get(leg.reason or '', ''),
        }
        for leg in sorted(unpenetrated, key=lambda x: -x.value_cents)
    ]


def _notes(scheme: str) -> list[str]:
    """口径说明（随出参下发，前端与 Agent 直接透传）。"""
    return [
        '穿透仅覆盖持仓（positions），不含通用资产（assets 表：房产/现金/应收款等）。',
        '行业金额来自基金「行业配置占净值比例」，剩余部分是该基金的债券/现金/其他资产'
        '（见 industry_non_equity_cny），**不是缺失数据**，故未归一化到 100%。'
        '实测基金间差异极大：股票型多在 90% 以上，债基/指数联接基金可低至个位数。',
        f'行业分类体系为 {SCHEME_LABELS.get(scheme, scheme)}，与其它体系不可相加，'
        '非主口径结果在 other_schemes 单列（各体系的覆盖范围见其 note 字段）。',
        '直持股票/可转债按「代码→行业」映射**全额**并入主口径行业分布（#1981）：'
        '命中的计入 penetrated_cny，并在 industries[].direct_count 可见来源；'
        '未命中的仍带 industry_map_missing，**绝不凭空补出一个 0 值行业**。',
        '申万一级（sw1）只覆盖直持腿（基金侧行业配置只有证监会门类，没有申万口径），'
        '故其 direct_industries 与主口径 industries 的基金部分互补而不重叠。',
        '个股层季报只披露前十大（basis=top10），与半年报全量（full）口径强度不同，'
        'stocks_coverage.fund_count_by_basis 标明各口径基金数。',
        '未穿透逐条带 reason：cash_equivalent 是本质无股票敞口（非缺口），其余三项才是待补的真缺口。',
    ]
