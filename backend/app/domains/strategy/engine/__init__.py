# -*- coding: utf-8 -*-
"""策略引擎接口子包。

WHY 独立子包
    本包与 `allocation/` 各自独立：「策略引擎（诊断 / 行为反推）」与「目标配比」不是
    同一件事，分开更符合单一职责。原先同目录的 `views.py`（持仓标签 CRUD）已于
    2026-12-01 随 `/asset/tags` 下线删除，此处不再需要在「冻结基线」下让位。

放在 `domains/strategy/engine/views.py` 而非 `engine_views.py`，是为了让
`scripts/check_api_conventions.py` 的 `domains/**/views.py` 扫描仍能覆盖到，
新增端点不会从 api.md 里漏登记。
"""
