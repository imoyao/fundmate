# -*- coding: utf-8 -*-
"""持仓穿透（#870）：constants（从 penetration.py 拆出，M28 步骤4）。"""

from decimal import Decimal

# 复用 summary_service 的持仓加载器（同一过滤口径：active only）。
# 跨模块引用「私有」函数是刻意的：口径只有一份，比各自查一遍更不容易漂。

# ── 主口径与分类体系 ──
DEFAULT_SCHEME = 'csrc'
SCHEME_LABELS: dict[str, str] = {
    'csrc': '证监会门类',
    'gics': 'GICS 板块',
    # #1981：申万一级（31 个）。**只在 `security_industry_maps` 里有数据**——
    # 基金侧行业配置（`fund_industry_allocs`）只有 csrc / gics 两套，没有申万口径。
    # 故它只覆盖直持腿，与主口径的基金部分互补，绝不并入主口径。
    'sw1': '申万一级',
}

# 可尝试穿透的持仓类型（基金 / ETF）。ETF 目前无底层数据，仍走同一路径，
# 待 B3 补齐 ETF 持仓后自动生效，无需改这里。
_PENETRABLE_TYPES: tuple[str, ...] = ('fund', 'etf')

# ── 未穿透原因（前端 / Agent 按此枚举展示，禁止自由字符串）──
REASON_CASH_EQUIVALENT = 'cash_equivalent'
REASON_FUND_ALLOC_MISSING = 'fund_alloc_missing'
REASON_ETF_HOLDING_MISSING = 'etf_holding_missing'
REASON_INDUSTRY_MAP_MISSING = 'industry_map_missing'

REASON_LABELS: dict[str, str] = {
    REASON_CASH_EQUIVALENT: '现金等价物（货基/逆回购），本质无股票敞口',
    REASON_FUND_ALLOC_MISSING: '基金无行业配置记录（真缺口，待采集）',
    REASON_ETF_HOLDING_MISSING: '场内 ETF 无底层持仓数据（真缺口，待采集）',
    REASON_INDUSTRY_MAP_MISSING: '直持股票/可转债无「个股→行业」映射（真缺口，待补源）',
}

# 个股层持仓依据标签（与 fund_holdings.holding_basis 同源）
BASIS_FULL = 'full'
BASIS_TOP10 = 'top10'

_ZERO = Decimal(0)
_HUNDRED = Decimal(100)
