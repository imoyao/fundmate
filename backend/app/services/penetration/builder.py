# -*- coding: utf-8 -*-
"""持仓穿透（#870）：builder（从 penetration.py 拆出，M28 步骤4）。"""

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.time_utils import today_shanghai
from app.services.common.scope import resolve_scope_label

# 复用 summary_service 的持仓加载器（同一过滤口径：active only）。
# 跨模块引用「私有」函数是刻意的：口径只有一份，比各自查一遍更不容易漂。
from .aggregation import (
    _accumulate_stock_coverage,
    _coverage_block,
    _direct_view_block,
    _industry_sections,
    _notes,
    _other_scheme_notes,
    _rank_and_truncate_stocks,
    _unpenetrated_rows,
)
from .constants import DEFAULT_SCHEME, SCHEME_LABELS
from .loaders import _load_and_classify_positions, _load_primary_allocations, _map_direct_legs
from .types import _cny


def build_penetration(
    db: Session,
    family_id: int = 1,
    *,
    scheme: str = DEFAULT_SCHEME,
    top_n: int = 20,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
) -> dict[str, Any]:
    """构建基金穿透视图（家庭 / 账户 / 组合三级口径，#2595）。

    Args:
        db: 数据库会话。
        family_id: 家庭 ID（数据隔离维度）。
        scheme: 主聚合口径（`csrc` / `gics`），默认证监会门类。其余体系单列透传。
        top_n: 个股分布截断条数，超出部分合并为一条 `其他`（`top_n <= 0` 表示不截断）。
        ledger_id: 账户级口径；与 `portfolio_id` 互斥（冲突抛 `ValueError`）。
        portfolio_id: 组合级口径（显式归属 + 成员账本继承，解析唯一出口
            `services/common/scope.py`）；不存在 / 非本家庭抛 `ValueError`。

    Returns:
        分层穿透结果，见模块头注释与 `docs/working-notes/fund-penetration-design-2026-10-01.md`。
        金额字段统一 `*_cny`（元，2 位小数）；比率为 `ratio_*`（4 位小数）。
        出参带 `scope` / `ledger_id` / `portfolio_id` 标明本次口径。
    """
    fund_legs, direct_legs, total_cents = _load_and_classify_positions(db, family_id, ledger_id, portfolio_id)

    fund_cents, fund_codes, primary_map = _load_primary_allocations(db, fund_legs, scheme)

    mappable, direct_map, mapped_direct = _map_direct_legs(db, direct_legs, scheme)

    (
        unpenetrated,
        penetrated_cents,
        industries,
        direct_industry_cents,
        direct_industry_names,
        residual_cents,
        period_funds,
    ) = _industry_sections(
        fund_legs=fund_legs,
        direct_legs=direct_legs,
        primary_map=primary_map,
        direct_map=direct_map,
        mapped_direct=mapped_direct,
        total_cents=total_cents,
    )

    other_schemes = _other_scheme_notes(
        db,
        scheme=scheme,
        fund_codes=fund_codes,
        fund_legs=fund_legs,
        mappable=mappable,
        fund_cents=fund_cents,
        total_cents=total_cents,
    )

    (
        stock_cents,
        stock_names,
        stock_funds,
        stock_coverage_cents,
        basis_counter,
        basis_periods,
    ) = _accumulate_stock_coverage(db, fund_codes, fund_legs)

    stocks = _rank_and_truncate_stocks(stock_cents, stock_names, stock_funds, total_cents, top_n)

    # ── 5. 分层汇总（三层守恒为硬口径）─────────────────────────────────
    coverage, amounts = _coverage_block(
        direct_legs=direct_legs,
        mapped_direct=mapped_direct,
        unpenetrated=unpenetrated,
        total_cents=total_cents,
        fund_cents=fund_cents,
        penetrated_cents=penetrated_cents,
    )

    return {
        'as_of': today_shanghai().isoformat(),
        'scheme': scheme,
        'scheme_label': SCHEME_LABELS.get(scheme, scheme),
        # #2595 三级口径出参：本次穿透统计的作用域（family / ledger / portfolio）
        'scope': resolve_scope_label(ledger_id, portfolio_id),
        'ledger_id': ledger_id,
        'portfolio_id': portfolio_id,
        'total_value_cny': _cny(total_cents),
        'coverage': coverage,
        'industries': industries,
        # #2617 直接持有口径（图 A）：基金整块不拆底层。各项合计 = 持仓总市值，
        # 与「穿透后」`industries` 对照即可看出「基金把敞口带到了哪些行业」。
        'direct_view': _direct_view_block(
            direct_industry_cents=direct_industry_cents,
            direct_industry_names=direct_industry_names,
            amounts=amounts,
            fund_cents=fund_cents,
            total_cents=total_cents,
            scheme=scheme,
        ),
        'industry_non_equity_cny': _cny(residual_cents),
        'other_schemes': other_schemes,
        'stocks': stocks,
        'stocks_coverage': {
            'covered_cny': _cny(stock_coverage_cents),
            'fund_count_by_basis': dict(basis_counter),
            'report_period_by_basis': basis_periods,
        },
        'unpenetrated': _unpenetrated_rows(unpenetrated, total_cents),
        'report_periods': {period: len(codes) for period, codes in sorted(period_funds.items())},
        'notes': _notes(scheme),
    }
