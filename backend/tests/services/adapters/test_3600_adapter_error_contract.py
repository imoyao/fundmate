# -*- coding: utf-8 -*-
"""#3600 真实 adapter 的「合法空 vs 真失败」契约。

``test_target_fetch_errors_visible.py`` 全用桩 adapter（桩自己 raise），
不经过真实 adapter 的 ``except → return [] / raise SBException`` 分支，
因此把真实 adapter 的修复整个回退，那 12 条用例仍然全绿——这是 #3600
验收标准「变异探针②：把 adapter 抛错改回 return []」要钉住的盲区。

本文件 monkeypatch akshare / requests，直接驱动 #3600 改动的三个真实 adapter，
钉死每条取数路径的边界：合法空 → ``[]``，真失败 → ``SBException``。
"""

from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest
from pandas.errors import EmptyDataError

from app.core.exceptions import ErrorCode, SBException
from app.services.adapters import manager_tenure
from app.services.adapters.akshare_adapter import AkshareAdapter

CODE = '000300'


@pytest.fixture
def adapter():
    return AkshareAdapter()


def _ak(**methods):
    """造一个只暴露指定 akshare 方法的假 ak 对象。"""
    return SimpleNamespace(**methods)


def _assert_fetch_error(exc_info, source):
    exc = exc_info.value
    assert isinstance(exc, SBException)
    assert exc.code == ErrorCode.DATA_SOURCE_ERROR.code
    assert exc.status_code == 503
    assert source in exc.message


# ── fetch_index_constituents_csindex ─────────────────────────────────────────


@pytest.mark.parametrize(
    'outcome',
    [
        RuntimeError('HTTP 404 Not Found'),
        EmptyDataError('No columns to parse from file'),
        None,
        pd.DataFrame(),
    ],
    ids=['404', 'empty-excel', 'none-df', 'empty-df'],
)
def test_csindex_no_coverage_is_legal_empty(adapter, outcome):
    def fake_call(symbol):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(index_stock_cons_csindex=fake_call)):
        assert adapter.fetch_index_constituents_csindex(CODE) == []


@pytest.mark.parametrize(
    'exc',
    [ConnectionError('connection reset'), RuntimeError('列名变更: 成分券代码')],
    ids=['network', 'schema-drift'],
)
def test_csindex_real_failure_raises_sb_exception(adapter, exc):
    def fake_call(symbol):
        raise exc

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(index_stock_cons_csindex=fake_call)):
        with pytest.raises(SBException) as ei:
            adapter.fetch_index_constituents_csindex(CODE)
    _assert_fetch_error(ei, 'csindex 成分')


# ── fetch_index_constituents_sina ────────────────────────────────────────────


def test_sina_failure_raises_sb_exception(adapter):
    def fake_call(symbol):
        raise ConnectionError('sina down')

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(index_stock_cons=fake_call)):
        with pytest.raises(SBException) as ei:
            adapter.fetch_index_constituents_sina(CODE)
    _assert_fetch_error(ei, 'sina 成分')


# ── fetch_index_valuation_csindex ────────────────────────────────────────────


@pytest.mark.parametrize(
    'outcome',
    [
        RuntimeError('404 file not found'),
        EmptyDataError('empty'),
        None,
        pd.DataFrame(),
    ],
    ids=['404', 'empty-excel', 'none-df', 'empty-df'],
)
def test_index_valuation_no_file_is_legal_empty(adapter, outcome):
    def fake_call(symbol):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(stock_zh_index_value_csindex=fake_call)):
        assert adapter.fetch_index_valuation_csindex(CODE) == []


def test_index_valuation_real_failure_raises_sb_exception(adapter):
    def fake_call(symbol):
        raise ConnectionError('oss timeout')

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(stock_zh_index_value_csindex=fake_call)):
        with pytest.raises(SBException) as ei:
            adapter.fetch_index_valuation_csindex(CODE)
    _assert_fetch_error(ei, '中证指数估值')


# ── fetch_index_pe_lg ────────────────────────────────────────────────────────


def test_index_pe_lg_unknown_code_is_legal_empty(adapter):
    """不在 LG_INDEX_NAMES 的指数直接合法空，不触网。"""
    assert adapter.fetch_index_pe_lg('999999') == []


@pytest.mark.parametrize(
    'outcome',
    [KeyError('滚动市盈率'), None, pd.DataFrame()],
    ids=['no-coverage-keyerror', 'none-df', 'empty-df'],
)
def test_index_pe_lg_no_coverage_is_legal_empty(adapter, outcome):
    def fake_call(symbol):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(stock_index_pe_lg=fake_call)):
        assert adapter.fetch_index_pe_lg(CODE) == []


def test_index_pe_lg_real_failure_raises_sb_exception(adapter):
    def fake_call(symbol):
        raise ConnectionError('lg timeout')

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(stock_index_pe_lg=fake_call)):
        with pytest.raises(SBException) as ei:
            adapter.fetch_index_pe_lg(CODE)
    _assert_fetch_error(ei, '乐咕乐股指数 PE')


# ── convertible_bond 三源 ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    'method,ak_attr,source',
    [
        ('fetch_convertible_bond_redeem', 'bond_cb_redeem_jsl', '可转债强赎数据'),
        ('fetch_convertible_bond_basic', 'bond_zh_cov', '可转债基本信息'),
    ],
)
def test_convertible_bond_ak_sources_raise_on_failure(adapter, method, ak_attr, source):
    def fake_call():
        raise ConnectionError('upstream down')

    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(**{ak_attr: fake_call})):
        with pytest.raises(SBException) as ei:
            getattr(adapter, method)()
    _assert_fetch_error(ei, source)


@pytest.mark.parametrize(
    'method,ak_attr',
    [
        ('fetch_convertible_bond_redeem', 'bond_cb_redeem_jsl'),
        ('fetch_convertible_bond_basic', 'bond_zh_cov'),
    ],
)
def test_convertible_bond_ak_sources_empty_df_is_legal_empty(adapter, method, ak_attr):
    with patch('app.core.akshare_lazy.get_akshare', return_value=_ak(**{ak_attr: lambda: pd.DataFrame()})):
        assert getattr(adapter, method)() == []


def test_convertible_bond_terms_raise_on_failure(adapter):
    with patch(
        'app.services.adapters.akshare_adapter.convertible_bond.requests.get',
        side_effect=ConnectionError('eastmoney down'),
    ):
        with pytest.raises(SBException) as ei:
            adapter.fetch_convertible_bond_terms()
    _assert_fetch_error(ei, '可转债条款增强数据')


# ── manager_tenure ───────────────────────────────────────────────────────────


def test_manager_tenure_retry_exhausted_raises_sb_exception(monkeypatch):
    """HTTP 非 200 重试耗尽后必须抛 SBException（不再返回 []）。"""
    monkeypatch.setattr(manager_tenure.time, 'sleep', lambda _: None)
    resp = SimpleNamespace(status_code=503, content=b'')

    with patch.object(manager_tenure.requests, 'get', return_value=resp) as get:
        with pytest.raises(SBException) as ei:
            manager_tenure.fetch_manager_tenures('005827')
    assert get.call_count == manager_tenure._RETRIES + 1
    assert ei.value.code == ErrorCode.DATA_SOURCE_ERROR.code
    assert 'HTTP 503' in ei.value.message


def test_manager_tenure_http200_no_segments_is_legal_empty():
    """200 但页面无 5 列任期表 = 上游明确无任期分段，返回 []。"""
    resp = SimpleNamespace(
        status_code=200, content='<html><table><tr><td>无数据</td></tr></table></html>'.encode('utf-8')
    )
    with patch.object(manager_tenure.requests, 'get', return_value=resp):
        assert manager_tenure.fetch_manager_tenures('005827') == []
