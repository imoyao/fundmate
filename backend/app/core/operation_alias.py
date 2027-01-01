# -*- coding: utf-8 -*-
"""导入操作名 → canonical 操作码（M29/P2）。

独立模块而非塞进 asset_operations：后者体量基线已冻结（只减不增），而别名索引是
纯派生的查询函数、与注册表声明本身职责不同。候选来源仍是唯一真相源
``asset_operations.OPERATIONS``（函数内惰性导入，避免循环依赖）。
"""

from typing import Dict, Optional, Tuple

#: alias → ((code, asset_classes), ...)；惰性构建一次。
_ALIAS_INDEX: Optional[Dict[str, Tuple[Tuple[str, Tuple[str, ...]], ...]]] = None


def _alias_index() -> Dict[str, Tuple[Tuple[str, Tuple[str, ...]], ...]]:
    global _ALIAS_INDEX
    if _ALIAS_INDEX is None:
        from app.core.asset_operations import OPERATIONS  # noqa: PLC0415

        index: Dict[str, list] = {}
        for spec in OPERATIONS.values():
            for alias in spec.aliases:
                key = str(alias or '').strip()
                if key:
                    index.setdefault(key, []).append((spec.code, spec.asset_classes))
        _ALIAS_INDEX = {alias: tuple(items) for alias, items in index.items()}
    return _ALIAS_INDEX


def resolve_operation_code(
    raw_op: Optional[str] = None,
    txn_type: Optional[str] = None,
    asset_type: Optional[str] = None,
) -> Optional[str]:
    """原始操作名 + 资产类型 → canonical code；认不出则回退 txn_type（须在注册表）。

    同一别名多候选时按 asset_type 消歧（如「配售缴款」股票→stock_rights / 转债→bond_allot）；
    仍多候选就不猜，回退 txn_type 或 None。
    """
    raw = str(raw_op or '').strip()
    if raw:
        candidates = _alias_index().get(raw, ())
        if candidates and asset_type:
            narrowed = tuple(c for c in candidates if asset_type in c[1])
            if narrowed:
                candidates = narrowed
        codes = {c[0] for c in candidates}
        if len(codes) == 1:
            return next(iter(codes))
    code = str(txn_type or '').strip()
    if code:
        from app.core.asset_operations import OPERATIONS  # noqa: PLC0415

        if code in OPERATIONS:
            return code
    return None


__all__ = ['resolve_operation_code']
