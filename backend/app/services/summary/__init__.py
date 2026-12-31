# -*- coding: utf-8 -*-
"""summary 读模型聚合包（原 services/summary_service.py 拆分，M28 步骤3）。

对外 public 出口在包 __init__ 原样 re-export，调用方 `from app.services.summary import X`
（或经包路径）即可；拆分为 constants / totals / orphan / overview / distributions /
groups / pnl / snapshots / duplicates / valuation 各单一职责模块。
"""

from . import (  # noqa: F401
    constants,
    distributions,
    duplicates,
    groups,
    orphan,
    overview,
    pnl,
    snapshots,
    totals,
    valuation,
)
from .constants import (
    _INVESTMENT_KEY as _INVESTMENT_KEY,
)
from .constants import (
    _INVESTMENT_LABEL as _INVESTMENT_LABEL,
)
from .constants import (  # noqa: F401
    _LIABILITY_KEY as _LIABILITY_KEY,
)
from .constants import (
    _UNKNOWN_TYPE as _UNKNOWN_TYPE,
)
from .distributions import (  # noqa: F401
    get_distributions as get_distributions,
)
from .distributions import (
    get_ledger_distributions as get_ledger_distributions,
)
from .duplicates import (  # noqa: F401
    _nearest_before as _nearest_before,
)
from .duplicates import (
    _net_of as _net_of,
)
from .duplicates import (
    build_ghost_fingerprint as build_ghost_fingerprint,
)
from .duplicates import (
    scan_cross_ledger_duplicates as scan_cross_ledger_duplicates,
)
from .groups import (
    _POS_GROUP_DIMENSIONS as _POS_GROUP_DIMENSIONS,
)
from .groups import (
    _asset_group_payload as _asset_group_payload,
)
from .groups import (  # noqa: F401
    _pos_group_payload as _pos_group_payload,
)
from .groups import (
    get_position_groups as get_position_groups,
)
from .orphan import (
    _ORPHAN_FLOW_ASSET_TYPES as _ORPHAN_FLOW_ASSET_TYPES,
)
from .orphan import (
    _ORPHAN_FLOW_INCOME_TYPES as _ORPHAN_FLOW_INCOME_TYPES,
)
from .orphan import (
    _ORPHAN_FLOW_NEGATIVE_TYPES as _ORPHAN_FLOW_NEGATIVE_TYPES,
)
from .orphan import (
    _ORPHAN_FLOW_POSITIVE_TYPES as _ORPHAN_FLOW_POSITIVE_TYPES,
)
from .orphan import (
    _ORPHAN_FLOW_TAX_TYPES as _ORPHAN_FLOW_TAX_TYPES,
)
from .orphan import (
    _REVERSE_REPO_ASSET_TYPE as _REVERSE_REPO_ASSET_TYPE,
)
from .orphan import (
    ORPHAN_BUCKET_INCOME as ORPHAN_BUCKET_INCOME,
)
from .orphan import (
    ORPHAN_BUCKET_NET as ORPHAN_BUCKET_NET,
)
from .orphan import (
    ORPHAN_FLOW_ASSET_TYPES as ORPHAN_FLOW_ASSET_TYPES,
)
from .orphan import (
    _append_flow as _append_flow,
)
from .orphan import (
    _flow_date as _flow_date,
)
from .orphan import (
    orphan_cash_like_breakdown as orphan_cash_like_breakdown,
)
from .orphan import (
    orphan_cash_like_breakdown_all as orphan_cash_like_breakdown_all,
)
from .orphan import (
    orphan_cash_like_payload as orphan_cash_like_payload,
)
from .orphan import (  # noqa: F401
    orphan_flow_delta as orphan_flow_delta,
)
from .orphan import (
    orphan_money_fund_totals_by_ledger as orphan_money_fund_totals_by_ledger,
)
from .overview import (
    _family_scope_block as _family_scope_block,
)
from .overview import (
    get_account_groups as get_account_groups,
)
from .overview import (  # noqa: F401
    get_summary_data as get_summary_data,
)
from .pnl import (
    _money_fund_daily_income_cents as _money_fund_daily_income_cents,
)
from .pnl import (
    _money_fund_ledgers_with_holdings as _money_fund_ledgers_with_holdings,
)
from .pnl import (  # noqa: F401
    _shift_months as _shift_months,
)
from .pnl import (
    family_pnl_cents as family_pnl_cents,
)
from .pnl import (
    get_ledger_pnl as get_ledger_pnl,
)
from .snapshots import (
    _pct_change as _pct_change,
)
from .snapshots import (
    _snapshot_payload as _snapshot_payload,
)
from .snapshots import (
    get_snapshots as get_snapshots,
)
from .snapshots import (  # noqa: F401
    write_asset_snapshot as write_asset_snapshot,
)
from .totals import (
    _empty_bucket as _empty_bucket,
)
from .totals import (
    _load_user_assets as _load_user_assets,
)
from .totals import (  # noqa: F401
    _member_ledger_ids as _member_ledger_ids,
)
from .totals import (
    _per_ledger_buckets as _per_ledger_buckets,
)
from .totals import (
    _round_totals as _round_totals,
)
from .totals import (
    family_totals as family_totals,
)
from .totals import (
    ratio_pct as ratio_pct,
)
from .valuation import (  # noqa: F401
    list_fund_valuation_rows as list_fund_valuation_rows,
)
