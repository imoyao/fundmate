# -*- coding: utf-8 -*-
"""万得指数档案适配器：按 Wind 代码精确匹配（真机采样证明问句会重排多行）。

真机 2026-12-20：问「万得偏股混合型基金指数…」同时回 885073（FOF）+ 885001
两行，且顺序随问句变化——取首行会把 A 的基期/成份数写到 B 上。本测试用
「目标在后」的夹具钉住：改成取首行必须红。
"""

import json

from app.services.adapters import wind_index_profile


class _StubTransport:
    def __init__(self, payload):
        self._text = json.dumps(payload, ensure_ascii=False)
        self.calls = []

    def call_tool(self, tool, arguments, token=None):
        self.calls.append({'tool': tool, 'arguments': arguments})
        return self._text


class _StubProvider:
    name = 'wind'

    def __init__(self, payload):
        self.transport = _StubTransport(payload)

    def scope_of(self, capability):
        return 'public_market'

    def build_transport(self, post):
        return self.transport

    def tool_for(self, capability):
        return 'get_index_basicinfo'

    def map_args(self, capability, **kwargs):
        return dict(kwargs)

    def extract(self, text, columns=None):
        payload = json.loads(text)
        tables = payload['data']['data']
        out = []
        for table in tables:
            names = [c['name'] for c in table['columns']]
            out.extend(dict(zip(names, row)) for row in table['rows'])
        return out


def _payload(rows):
    return {
        'data': {
            'data': [
                {
                    'columns': [
                        {'name': 'Wind代码'},
                        {'name': '证券简称'},
                        {'name': '发布机构'},
                        {'name': '基期'},
                        {'name': '基点'},
                        {'name': '成份个数'},
                    ],
                    'rows': rows,
                }
            ]
        },
        'error': None,
    }


def test_exact_code_match_when_upstream_reorders():
    """目标 885001 在返回第二行；必须精确命中而不是取首行（885073）。"""
    payload = _payload(
        [
            ['885073.WI', '万得偏股混合型FOF指数', '万得信息技术股份有限公司', '2017-11-06', 1000, 212],
            ['885001.WI', '万得偏股混合型基金指数', '万得信息技术股份有限公司', '2003-12-31', 1000, 5537],
        ]
    )
    provider = _StubProvider(payload)
    row = wind_index_profile.fetch_index_profile(
        '885001', '万得偏股混合型基金指数', provider=provider, transport=provider.transport
    )
    assert row is not None
    assert row['index_code'] == '885001'
    assert row['base_date'] == '2003-12-31'
    assert row['constituent_count'] == 5537
    assert row['publisher_full_name'] == '万得信息技术股份有限公司'


def test_no_match_returns_none_not_first_row():
    """目标不在返回里：返回 None，绝不拿别行的档案顶替（防串指数）。"""
    payload = _payload([['885073.WI', '万得偏股混合型FOF指数', '万得信息技术', '2017-11-06', 1000, 212]])
    provider = _StubProvider(payload)
    row = wind_index_profile.fetch_index_profile(
        '885001', '万得偏股混合型基金指数', provider=provider, transport=provider.transport
    )
    assert row is None


def test_bare_code_matches_wi_suffix():
    """请求侧裸码 881001，返回带 .WI：归一后精确匹配仍成立。"""
    payload = _payload([['881001.WI', '万得全A', '万得信息技术股份有限公司', '1999-12-30', 1000, 5580]])
    provider = _StubProvider(payload)
    row = wind_index_profile.fetch_index_profile('881001', '万得全A', provider=provider, transport=provider.transport)
    assert row is not None
    assert row['base_date'] == '1999-12-30'
    assert row['base_point'] == 1000.0
    assert row['constituent_count'] == 5580


def test_missing_optional_column_is_none_not_zero():
    """采样中 881001 无「基期」列：缺列补 None，不当 0 也不猜。"""
    payload = {
        'data': {
            'data': [
                {
                    'columns': [
                        {'name': 'Wind代码'},
                        {'name': '发布机构'},
                        {'name': '基点'},
                        {'name': '成份个数'},
                    ],
                    'rows': [['881001.WI', '万得信息技术股份有限公司', 1000, 5580]],
                }
            ]
        },
        'error': None,
    }
    provider = _StubProvider(payload)
    row = wind_index_profile.fetch_index_profile('881001', '万得全A', provider=provider, transport=provider.transport)
    assert row is not None
    assert row['base_date'] is None
    assert row['base_point'] == 1000.0
