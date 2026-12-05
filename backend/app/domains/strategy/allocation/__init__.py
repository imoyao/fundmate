# -*- coding: utf-8 -*-
"""目标配比子域（#2237）。

独立成子包：配比与策略标签原本同处一个 `views.py`，而后者的「持仓标签」部分已于
2026-12-01 随 `/asset/tags` 整页下线（视图文件一并删除），配比与引擎各自独立成包，
职责边界更清楚。子包内仍是 `views.py`，故 `scripts/check_api_conventions.py` 的
`**/views.py` 扫描照旧能扫到。
"""
