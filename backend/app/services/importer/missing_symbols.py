"""「缺码」判据的唯一真相源。

「缺码」有两种形态：空串（多数解析器）与字面量 ``UNKNOWN``（通用 CSV
parser 的「无代码」分支，见 ``app/domains/importers/parser.py``）。

凡按「代码有没有」分支的判据都必须走 :func:`is_missing_symbol`。只写
``not symbol`` 会漏掉 ``UNKNOWN``——它是 truthy，于是「按名称自动反查
基金代码」这类补偿逻辑对这些行静默不生效（2026-12-14 实测：券商 CSV
的缺码行每次重新导入都要用户从零匹配一遍）。前端同一处口径早先也踩过
（#3614 的 ``isMissingCode``），两侧约定一致。
"""

from typing import Optional

MISSING_SYMBOLS = frozenset({'', 'UNKNOWN'})


def is_missing_symbol(symbol: Optional[str]) -> bool:
    """这段代码是否算「没有代码」（空串 / ``UNKNOWN`` / 纯空白）。"""
    return not symbol or str(symbol).strip().upper() in MISSING_SYMBOLS
