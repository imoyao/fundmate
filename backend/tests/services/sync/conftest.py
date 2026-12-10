# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/30 12:29
# File : conftest.py
# tests/services/sync/conftest.py
from unittest.mock import patch

import pytest

import app.models.sync_log  # noqa: F401
from app.domains.funds.models import FeeRatio, PurchaseRule, RedeemRule  # noqa: F401


@pytest.fixture(autouse=True)
def mock_xalpha_backend(monkeypatch):
    import xalpha as xa

    monkeypatch.setattr(xa, 'set_backend', lambda **kw: None)


@pytest.fixture(autouse=True)
def skip_lock(monkeypatch):
    """绕过文件锁，避免测试时锁文件冲突"""
    monkeypatch.setattr('app.services.sync.orchestrator.acquire_lock', lambda x: True)


@pytest.fixture
def mock_xalpha():
    with patch('app.services.adapters.xalpha_adapter.xa') as mock:
        yield mock


@pytest.fixture
def mock_akshare():
    # 适配器在方法体内 `from app.core.akshare_lazy import get_akshare`，打桩点是惰性加载器；
    # 按域拆成 Mixin 后更不存在模块级 `ak` 属性。
    with patch('app.core.akshare_lazy.get_akshare') as mock:
        yield mock
