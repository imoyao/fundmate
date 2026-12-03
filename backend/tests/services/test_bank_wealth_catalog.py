# -*- coding: utf-8 -*-
"""金牛全市场理财目录搜索（#3407）回归网。

为什么值得单测：这是**唯一一条会给外部数据源计费**的搜索路径（0.1 分/次），
且它的三个判据都在「静默出错」的方向上——

1. **编码为空必须丢弃**：``symbol`` 是身份键，空串会让所有无编码产品合并成一条持仓
   （D121 明确要避开的形态），而且这种错不会报错，只会让两笔钱变一笔。
2. **状态只排序不过滤**：过滤掉「已到期」会让补记历史搜不到自己买过的产品。
3. **凭据缺失 / 上游失败必须静默缺席**：搜索链路的单源失败不许把整条搜索拖垮，
   更不许因为「没配 key」就每次敲字都打一次必然失败的请求。
"""

import json

import pytest

from app.services import bank_wealth_catalog as catalog

_ROW_ACTIVE = {
    '金牛代码': 80031586,
    '产品登记编码': 'C3209321000192',
    '产品名称': '嘉善农商银行"善嘉·天天利"3号净值型开放式理财产品',
    '产品状态(在售、存续、终止等)': '存续',
    '产品发行机构名称': '浙江嘉善农村商业银行股份有限公司',
    '产品风险等级': '中低',
    '产品到期日': '20271231',
    '投资类型': '固定收益类',
}

_ROW_MATURED = {
    **_ROW_ACTIVE,
    '产品登记编码': 'C3209321000193',
    '产品名称': '已到期的另一只',
    '产品状态(在售、存续、终止等)': '已到期',
    '产品到期日': '20220104',
}

_ROW_NO_CODE = {**_ROW_ACTIVE, '产品登记编码': None}

#: 开放式产品用 2099-12-31 表示「无固定期限」（实测招银理财 A/B 款）
_ROW_OPEN_ENDED = {**_ROW_ACTIVE, '产品登记编码': 'Z7001620000047', '产品到期日': '20991231'}

#: 同登记编码的另一个份额类别：实测招银 002 号 A/B/C 款共用 Z7001620000047
_ROW_SHARE_CLASS = {
    **_ROW_ACTIVE,
    '产品登记编码': 'Z7001620000047',
    '产品名称': '招银理财招睿青葵系列一年定开002号固定收益类理财计划B款',
    '金牛代码': 80039022,
}


class _FakeTransport:
    def __init__(self, payload=None, error=None):
        self.calls = []
        self.payload = payload
        self.error = error

    def call_tool(self, tool, args, token):
        self.calls.append({'tool': tool, 'args': args, 'token': token})
        if self.error:
            raise self.error
        return json.dumps(self.payload, ensure_ascii=False)


@pytest.fixture(autouse=True)
def clean_state():
    catalog.reset_state()
    yield
    catalog.reset_state()


@pytest.fixture
def wired(monkeypatch):
    """默认装配：凭据可用、无本地基金命中、上游返回给定行。"""

    def _wire(rows, error=None):
        transport = _FakeTransport({'产品列表': rows}, error=error)
        monkeypatch.setattr(catalog, 'is_configured', lambda _p: True)
        monkeypatch.setattr(catalog, '_token', lambda: 'test-token')
        monkeypatch.setattr(catalog, '_get_transport', lambda: transport)
        monkeypatch.setattr(catalog, '_local_fund_hit', lambda _db, _q: False)
        return transport

    return _wire


def test_maps_chinese_fields_to_envelope(wired):
    wired([_ROW_ACTIVE])

    got = catalog.search_catalog('天天利')

    assert len(got) == 1
    item = got[0]
    assert item['code'] == 'C3209321000192'
    assert item['name'] == '嘉善农商银行"善嘉·天天利"3号净值型开放式理财产品'
    assert item['asset_type'] == 'bank_wealth'
    # 理财无市场归属（core/venues 的 NO_VENUE）
    assert item['market'] == ''
    assert item['venue'] == ''
    assert item['extra']['status'] == '存续'
    assert item['extra']['maturity_date'] == '2027-12-31'
    assert item['extra']['issuer'].startswith('浙江嘉善')


def test_drops_rows_without_registration_code(wired):
    wired([_ROW_NO_CODE, _ROW_ACTIVE])

    got = catalog.search_catalog('天天利')

    # 空编码会让所有无编码产品合并成一条持仓，必须丢弃而不是回落成名称
    assert [g['code'] for g in got] == ['C3209321000192']


def test_active_products_sort_before_matured(wired):
    wired([_ROW_MATURED, _ROW_ACTIVE])

    got = catalog.search_catalog('天天利')

    # 只排序不过滤：补记历史时「已到期」正是用户要找的
    assert [g['extra']['status'] for g in got] == ['存续', '已到期']


def test_running_status_counts_as_active(wired):
    """「运行期」不在白名单（存续/在售/开放）里，用黑名单才不会把它排到已到期之后。"""
    running = {**_ROW_ACTIVE, '产品登记编码': 'Z7001121000163', '产品状态(在售、存续、终止等)': '运行期'}
    wired([_ROW_MATURED, running])

    got = catalog.search_catalog('天天利')

    assert [g['extra']['status'] for g in got] == ['运行期', '已到期']


def test_maturity_sentinel_becomes_none(wired):
    """2099-12-31 是「无固定期限」哨兵，落库会让「距到期」变成两万多天。"""
    wired([_ROW_OPEN_ENDED])

    got = catalog.search_catalog('招银')

    assert got[0]['extra']['maturity_date'] is None
    # 原始值留档，便于追溯上游到底给了什么
    assert got[0]['extra']['maturity_raw'] == '20991231'


def test_share_classes_of_same_reg_code_are_deduped(wired):
    """同登记编码的 A/B 款落库是同一个 symbol，下拉里不该出现两条。"""
    wired([_ROW_OPEN_ENDED, _ROW_SHARE_CLASS])

    got = catalog.search_catalog('招银')

    assert len(got) == 1
    assert got[0]['code'] == 'Z7001620000047'


def test_short_keyword_does_not_call_upstream(wired):
    transport = wired([_ROW_ACTIVE])

    assert catalog.search_catalog('利') == []
    assert transport.calls == []


def test_unavailable_credential_is_silent(monkeypatch):
    monkeypatch.setattr(catalog, 'is_configured', lambda _p: False)
    called = []
    monkeypatch.setattr(catalog, '_get_transport', lambda: called.append(1))

    assert catalog.search_catalog_provider(None, '天天利') == []
    assert called == []


def test_upstream_failure_returns_empty_and_negative_caches(wired):
    transport = wired([], error=RuntimeError('boom'))

    assert catalog.search_catalog('天天利') == []
    # 负缓存期内不再打上游（否则外部源故障时每次敲字都各打一次）
    assert catalog.search_catalog('天天利') == []
    assert len(transport.calls) == 1


def test_cache_hit_skips_second_call(wired):
    transport = wired([_ROW_ACTIVE])

    first = catalog.search_catalog('天天利')
    second = catalog.search_catalog('天天利')

    assert first == second
    assert len(transport.calls) == 1


def test_local_fund_hit_skips_upstream(monkeypatch):
    transport = _FakeTransport({'产品列表': [_ROW_ACTIVE]})
    monkeypatch.setattr(catalog, 'is_configured', lambda _p: True)
    monkeypatch.setattr(catalog, '_get_transport', lambda: transport)
    monkeypatch.setattr(catalog, '_local_fund_hit', lambda _db, _q: True)

    assert catalog.search_catalog_provider(None, '易方达') == []
    assert transport.calls == []


def test_provider_passes_keyword_to_upstream(wired):
    transport = wired([_ROW_ACTIVE])

    catalog.search_catalog_provider(None, '天天利')

    assert transport.calls[0]['tool'] == 'query_product'
    args = transport.calls[0]['args']
    # 用 keyword 而不是 product_name：它同时覆盖编码精确与名称模糊两种输入
    assert args['keyword'] == '天天利'
    # 候选列表不要净值序列（净值走 query_product_nav）
    assert args['include_performance'] is False
