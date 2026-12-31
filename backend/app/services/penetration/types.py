# -*- coding: utf-8 -*-
"""持仓穿透（#870）：types（从 penetration.py 拆出，M28 步骤4）。"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional

from app.core.money import Money
from app.services.fund.fund_utils import (
    normalize_business_code,
)

# 复用 summary_service 的持仓加载器（同一过滤口径：active only）。
# 跨模块引用「私有」函数是刻意的：口径只有一份，比各自查一遍更不容易漂。
from .constants import _HUNDRED


@dataclass
class _Leg:
    """一条持仓在穿透视角下的展开单元。"""

    symbol: str
    name: str
    asset_type: Optional[str]
    value_cents: int
    code: str = ''
    reason: Optional[str] = None


@dataclass
class _AllocRecord:
    """某只基金在其自身最新报告期的行业配置。"""

    report_period: str
    items: list[tuple[str, Optional[str], float]] = field(default_factory=list)


@dataclass
class _HoldingRecord:
    """某只基金在其自身最新报告期的个股持仓（同期内优先全量口径）。"""

    report_period: str
    basis: str
    rows: list[Any] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------


def _cny(cents: int) -> float:
    """分 → 元（2 位小数）。出参统一用元，与 `summary_service` 的 `*_cny` 风格一致。"""
    return round(Money.cents_to_yuan(cents), 2)


def _ratio(part_cents: int, whole_cents: int) -> float:
    """占比（4 位小数）。分母为 0 时返回 0.0，不抛异常。"""
    if whole_cents <= 0:
        return 0.0
    return round(part_cents / whole_cents, 4)


def _share(value_cents: int, ratio_pct: float) -> int:
    """按「占净值比例(%)」把市值分摊到某一行业/个股，四舍五入到分。

    用 Decimal 而非 float 直接乘，避免 0.1+0.2 类累积误差渗进金额。
    """
    if value_cents <= 0 or ratio_pct <= 0:
        return 0
    exact = Decimal(value_cents) * Decimal(str(ratio_pct)) / _HUNDRED
    return int(exact.to_integral_value(rounding='ROUND_HALF_UP'))


def _business_code(symbol_norm: str, symbol: str) -> str:
    """从归一身份键取业务码（薄封装，口径与理由见 `fund_utils.normalize_business_code`）。

    #1981 起不再自持一份解析：写侧的行业映射采集要用**同一个**键，两处各写一遍必然漂。
    """
    return normalize_business_code(symbol_norm, symbol)
