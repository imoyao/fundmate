# -*- coding: utf-8 -*-
"""产品对比统一组装器包（#1969）：`funds` / `indices` / `managers` 三份 + 公共件。

对外只暴露一个入口 :func:`build_product_compare`（视图层只调它），
口径纪律见 :mod:`app.services.product_compare`。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

from sqlalchemy.orm import Session

from app.services.compare.common import (
    CLOSE_RATIO,
    DISCLAIMER,
    LIMITS,
    RANGE_KEYS,
    check_gate,
    normalize_range,
    parse_symbols,
)

__all__ = [
    'CLOSE_RATIO',
    'DISCLAIMER',
    'LIMITS',
    'RANGE_KEYS',
    'build_product_compare',
    'check_gate',
    'normalize_range',
    'parse_symbols',
]


def build_product_compare(
    db: Session,
    kind: str,
    raw_symbols: Sequence[str],
    *,
    range_key: Optional[str] = None,
) -> Dict[str, Any]:
    """三品类对比统一入口（视图只调用本函数，口径全部在服务层）。

    Args:
        db: **market 域**会话。
        kind: ``fund`` / ``index`` / ``manager``（其它 → ``ValueError``）。
        raw_symbols: 原始 symbols 片段（逗号分隔或多值参数）。
        range_key: 走势区间档位（``1M``~``ALL``，非法值回落 1Y）。

    Raises:
        ValueError: 品类非法 / 人数不在区间（视图转 400）。
        LookupError: 任一标的不存在（视图转 404）。
    """
    if kind not in LIMITS:
        raise ValueError(f'type 仅支持 {"/".join(LIMITS)}，收到 {kind or "(空)"}')
    codes = parse_symbols(raw_symbols)
    check_gate(kind, codes)
    resolved = normalize_range(range_key)

    if kind == 'fund':
        from app.services.compare.funds import build_fund_compare as build

        payload = build(db, codes, resolved)
    elif kind == 'index':
        from app.services.compare.indices import build_index_compare as build

        payload = build(db, codes, resolved)
    else:
        from app.services.compare.managers import build_manager_compare as build

        payload = build(db, codes, resolved)

    low, high = LIMITS[kind]
    return {
        'kind': kind,
        'limits': {'min': low, 'max': high, 'type': kind},
        'disclaimer': DISCLAIMER,
        **payload,
    }
