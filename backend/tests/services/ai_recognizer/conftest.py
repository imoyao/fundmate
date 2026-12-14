# -*- coding: utf-8 -*-
"""ai_recognizer 测试目录级钉子：MCP 工具面在此目录默认**钉空**。

为什么需要：``tool_budget`` 的既有判据（fail-open 逐字可比、窄域压缩比、集合相等）
都是「自有工具」口径；``tools_mcp.ensure_mcp_tools`` 是懒加载 + TTL 缓存，若不钉住，
开发库采样表里真有数据（且慢 71 个工具）时会漏进这些测试，让测试结果变得
**环境相关**（本地绿、CI 红或反之）。

需要真装载链路的用例（``test_tools_mcp.py``）在自己的测试体内覆盖
``_build_surface`` —— 用例内 monkeypatch 发生在 autouse fixture 之后，覆盖生效。
"""

import time

import pytest


@pytest.fixture(autouse=True)
def _pin_mcp_surface_empty(monkeypatch):
    from app.services.ai_recognizer import tools_mcp

    monkeypatch.setattr(tools_mcp, '_surface', [])
    # TTL 永不过期：monotonic() - 未来时刻 < SURFACE_TTL 恒成立 → 始终命中缓存，
    # ensure_mcp_tools 直接短路返回空面（不触发 _build_surface / 不读库）。
    # 刻意不 patch _build_surface 本身：需要真装载链路的用例（test_tools_mcp）
    # 只要把 _surface/_surface_at 重置为未装载态，就能走真实的 _build_surface。
    monkeypatch.setattr(tools_mcp, '_surface_at', time.monotonic() + 1e6)
    yield
