# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2027/01/01
# File : api.py
# app/services/common/api.py
"""``services/common`` 的公开出口（R9：跨包只能走 ``__init__`` 绑定名或 ``api.py``）。

## 为什么需要这个文件

``scripts/guard_layer_direction.py`` 的 R9 只放行两种跨包引用：

- ``from app.services.B import 公开名``（目标包 ``__init__.py`` 绑定的名字）；
- ``from app.services.B.api import ...``（本文件）。

直连内部模块（``from app.services.common.manager_symbol import ...``）会被判红，且
``scripts/guard_cross_package_imports.baseline.json`` **只减不增**——所以「新调用方要引用
common 的某个模块」时，正确做法是把名字挂到本文件，而不是往基线里加一条。

## 边界

- 本文件**只做重导出**，不写实现、不新增依赖：实现仍住在各模块里，口径单一来源不变；
- 只导出 ``common`` 自己的模块（R8 要求 common 不得反向依赖单域服务包），因此这里
  只允许出现 ``app.services.common.*`` 的 import。
"""

from app.services.common.manager_symbol import (
    find_watchlist_duplicate,
    is_manager_symbol,
    manager_symbol,
    manager_symbol_variants,
    normalize_resolve_symbol,
    variant_conditions,
    watchlist_symbol_condition,
)

__all__ = [
    'find_watchlist_duplicate',
    'is_manager_symbol',
    'manager_symbol',
    'manager_symbol_variants',
    'normalize_resolve_symbol',
    'variant_conditions',
    'watchlist_symbol_condition',
]
