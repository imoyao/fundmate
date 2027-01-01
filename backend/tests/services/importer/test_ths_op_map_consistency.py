# -*- coding: utf-8 -*-
"""同花顺操作名映射归口注册表（M29/P3：#4291，接替原「活表 / 死表不得漂移」守卫）。

背景：`core/constants.THS_OP_TYPE_MAP`（零实例化旧解析器 `TransactionParser` 才用的死表）
与 `services/importer/mappings.THS_OP_MAP`（活表）曾并存漂移。M29 已删除死表，并把活表的
每个中文操作名登记进 `operation_specs` 的别名表（由 `scripts/guard_operation_aliases.py`
阻断孤儿别名）。本用例保留为 pytest 探测：每个活表别名都必须能解析出注册表 code。
"""

from app.core.operation_alias import resolve_operation_code
from app.services.importer.mappings import THS_IGNORED_OPS, THS_OP_MAP


def test_ths_aliases_resolve_to_registry_codes():
    missing = [alias for alias in THS_OP_MAP if resolve_operation_code(alias, THS_OP_MAP[alias], None) is None]
    assert not missing, f'同花顺活表有别名未归口注册表：{missing}'
    assert not (set(THS_OP_MAP) & THS_IGNORED_OPS), '「有意忽略」与「已映射」不得重叠'
