# -*- coding: utf-8 -*-
"""持仓穿透包（原 services/penetration.py 拆分，M28 步骤4）。

对外出口在包 __init__ 原样 re-export：constants / types / loaders / aggregation / builder。
"""

from . import aggregation, builder, constants, loaders, types  # noqa: F401
from .aggregation import (  # noqa: F401
    _accumulate_fund_industries as _accumulate_fund_industries,
)
from .aggregation import (
    _accumulate_mapped_direct_and_build_industries as _accumulate_mapped_direct_and_build_industries,
)
from .aggregation import (
    _accumulate_stock_coverage as _accumulate_stock_coverage,
)
from .aggregation import (
    _Amounts as _Amounts,
)
from .aggregation import (
    _coverage_block as _coverage_block,
)
from .aggregation import (
    _direct_view_block as _direct_view_block,
)
from .aggregation import (
    _industry_sections as _industry_sections,
)
from .aggregation import (
    _notes as _notes,
)
from .aggregation import (
    _other_scheme_notes as _other_scheme_notes,
)
from .aggregation import (
    _rank_and_truncate_stocks as _rank_and_truncate_stocks,
)
from .aggregation import (
    _unpenetrated_rows as _unpenetrated_rows,
)
from .builder import (  # noqa: F401
    build_penetration as build_penetration,
)
from .constants import (
    _HUNDRED as _HUNDRED,
)
from .constants import (
    _PENETRABLE_TYPES as _PENETRABLE_TYPES,
)
from .constants import (
    _ZERO as _ZERO,
)
from .constants import (
    BASIS_FULL as BASIS_FULL,
)
from .constants import (
    BASIS_TOP10 as BASIS_TOP10,
)
from .constants import (  # noqa: F401
    DEFAULT_SCHEME as DEFAULT_SCHEME,
)
from .constants import (
    REASON_CASH_EQUIVALENT as REASON_CASH_EQUIVALENT,
)
from .constants import (
    REASON_ETF_HOLDING_MISSING as REASON_ETF_HOLDING_MISSING,
)
from .constants import (
    REASON_FUND_ALLOC_MISSING as REASON_FUND_ALLOC_MISSING,
)
from .constants import (
    REASON_INDUSTRY_MAP_MISSING as REASON_INDUSTRY_MAP_MISSING,
)
from .constants import (
    REASON_LABELS as REASON_LABELS,
)
from .constants import (
    SCHEME_LABELS as SCHEME_LABELS,
)
from .loaders import (
    _direct_view_unmapped_reason as _direct_view_unmapped_reason,
)
from .loaders import (
    _load_and_classify_positions as _load_and_classify_positions,
)
from .loaders import (
    _load_holding_map as _load_holding_map,
)
from .loaders import (  # noqa: F401
    _load_industry_map as _load_industry_map,
)
from .loaders import (
    _load_primary_allocations as _load_primary_allocations,
)
from .loaders import (
    _load_security_industry_map as _load_security_industry_map,
)
from .loaders import (
    _map_direct_legs as _map_direct_legs,
)
from .loaders import (
    _other_scheme_note as _other_scheme_note,
)
from .types import (
    _AllocRecord as _AllocRecord,
)
from .types import (
    _business_code as _business_code,
)
from .types import (
    _cny as _cny,
)
from .types import (
    _HoldingRecord as _HoldingRecord,
)
from .types import (  # noqa: F401
    _Leg as _Leg,
)
from .types import (
    _ratio as _ratio,
)
from .types import (
    _share as _share,
)
