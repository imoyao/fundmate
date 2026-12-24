# -*- coding: utf-8 -*-
"""天天基金取数层（ttfund_data）回归：区间二分 / workDay / 缓存与分批续拉。"""

from app.services.connectors import ttfund_data
from app.services.connectors.errors import ConnectorAuthError


class _FakeConnector:
    provider = 'ttfund'

    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def invoke(self, user_id, skill_id, action, *, fields=None):
        self.calls.append((user_id, skill_id, action, fields or {}))
        return self.handler(skill_id, action, fields or {})


def test_detail_body_adds_work_day_only_for_hqb():
    assert ttfund_data.detail_body({'tradeType': 'fund', 'tradeId': 't1'}) == {
        'tradeType': 'fund',
        'tradeId': 't1',
    }
    assert ttfund_data.detail_body({'tradeType': 'hqb', 'tradeId': 't2', 'tradeTime': '2026-06-17'}) == {
        'tradeType': 'hqb',
        'tradeId': 't2',
        'workDay': '2026-06-17',
    }


def test_fetch_trades_splits_range_when_over_page_limit_and_dedupes():
    def handler(skill_id, action, fields):
        body = fields['body']
        lo, hi = body['startDate'], body['endDate']
        assert skill_id == 'TRADE_QUERY' and action == 'trade_list'
        assert body['pageSize'] == ttfund_data.PAGE_SIZE
        if (lo, hi) == ('2024-01-01', '2024-01-04'):
            return {
                'trade_list_result': {
                    'totalCount': 4,
                    'trades': [{'tradeType': 'fund', 'tradeId': 'a'}, {'tradeType': 'fund', 'tradeId': 'b'}],
                }
            }
        if lo == '2024-01-01':
            return {
                'trade_list_result': {
                    'totalCount': 2,
                    'trades': [{'tradeType': 'fund', 'tradeId': 'a'}, {'tradeType': 'fund', 'tradeId': 'c'}],
                }
            }
        return {
            'trade_list_result': {
                'totalCount': 1,
                'trades': [{'tradeType': 'hqb', 'tradeId': 'd'}],
            }
        }

    connector = _FakeConnector(handler)
    trades = ttfund_data.fetch_trades(connector, 1, start_date='2024-01-01', end_date='2024-01-04')
    assert [t['tradeId'] for t in trades] == ['a', 'c', 'd']
    assert len(connector.calls) == 3
    # 第二次调用的区间确实缩小了（二分）
    second_range = connector.calls[1][3]['body']
    assert second_range['startDate'] == '2024-01-01' and second_range['endDate'] < '2024-01-04'


def test_load_details_batches_with_cache_and_pending(db):
    calls = []

    def handler(skill_id, action, fields):
        body = fields['body']
        calls.append(body['tradeId'])
        return {'trade_detail_result': {'tradeId': body['tradeId'], 'confirmed': True, 'confirmVol': '1.00'}}

    connector = _FakeConnector(handler)
    trades = [{'tradeType': 'fund', 'tradeId': f't{i}'} for i in range(3)]
    first = ttfund_data.load_details(connector, 1, trades, limit=2, max_workers=1)
    assert first['fetched'] == 2 and first['pending'] == 1
    assert set(first['details']) == {'t0', 't1'}
    assert calls == ['t0', 't1']

    second = ttfund_data.load_details(connector, 1, trades, limit=2, max_workers=1)
    assert second['fetched'] == 1 and second['pending'] == 0
    assert set(second['details']) == {'t0', 't1', 't2'}
    assert calls == ['t0', 't1', 't2']

    third = ttfund_data.load_details(connector, 1, trades, limit=2, max_workers=1)
    assert third['fetched'] == 0 and third['pending'] == 0
    assert calls == ['t0', 't1', 't2']  # 全部命中缓存，零上游调用


def test_load_details_negative_cache_ttl_and_auth_error(db, monkeypatch):
    calls = []

    def handler(skill_id, action, fields):
        calls.append(fields['body']['tradeId'])
        return {'firstError': '网络不给力，请稍后重试', 'trade_detail_result': None}

    connector = _FakeConnector(handler)
    trades = [{'tradeType': 'hqb', 'tradeId': 'h1', 'tradeTime': '2026-06-17'}]
    first = ttfund_data.load_details(connector, 1, trades, limit=5, max_workers=1)
    assert first['errors'] == {'h1': '网络不给力，请稍后重试'}
    assert calls == ['h1']

    again = ttfund_data.load_details(connector, 1, trades, limit=5, max_workers=1)
    assert again['errors'] == {'h1': '网络不给力，请稍后重试'}
    assert calls == ['h1']  # TTL 内不重复撞失败

    monkeypatch.setattr(ttfund_data, 'DETAIL_ERROR_TTL_HOURS', 0)
    stale = ttfund_data.load_details(connector, 1, trades, limit=5, max_workers=1)
    assert stale['errors'] == {'h1': '网络不给力，请稍后重试'}
    assert calls == ['h1', 'h1']  # TTL 过期后重试一次

    class _AuthConnector(_FakeConnector):
        def invoke(self, *args, **kwargs):
            raise ConnectorAuthError('授权已过期，请重新扫码登录', provider='ttfund')

    try:
        ttfund_data.load_details(_AuthConnector(handler), 1, [{'tradeType': 'fund', 'tradeId': 'x'}], max_workers=1)
    except ConnectorAuthError:
        pass
    else:  # pragma: no cover
        raise AssertionError('认证失效必须原样上抛，不能被当成单笔错误吞掉')


def test_refresh_detail_overwrites_error_cache_and_leaves_failure_untouched(db):
    from app.services.connectors import trade_cache

    # 先制造一条负缓存（上一轮限流失败）
    def fail(skill_id, action, fields):
        return {'firstError': '天天基金查询太频繁，请稍后重试', 'trade_detail_result': None}

    connector = _FakeConnector(fail)
    trade = {'tradeType': 'fund', 'tradeId': 'r1'}
    ttfund_data.load_details(connector, 1, [trade], limit=5, max_workers=1)
    assert trade_cache.load_many(1, 'ttfund', ['r1'])['r1']['error']

    # 手动重拉成功：真实详情覆盖掉错误条目
    def ok(skill_id, action, fields):
        return {'trade_detail_result': {'tradeId': 'r1', 'confirmVol': '2.00', 'nav': '1.5'}}

    connector.handler = ok
    detail, error = ttfund_data.refresh_detail(connector, 1, trade)
    assert error == '' and detail['confirmVol'] == '2.00'
    cached = trade_cache.load_many(1, 'ttfund', ['r1'])['r1']
    assert isinstance(cached['detail'], dict) and cached['detail']['confirmVol'] == '2.00'
    assert cached['error'] == ''

    # 换一笔不存在的交易号：失败时不能写出任何缓存条目
    missing = {'tradeType': 'fund', 'tradeId': 'r2'}
    connector.handler = fail
    detail, error = ttfund_data.refresh_detail(connector, 1, missing)
    assert detail is None and '太频繁' in error
    assert 'r2' not in trade_cache.load_many(1, 'ttfund', ['r2'])


def test_load_details_parallel_workers_preserve_results(db):
    def handler(skill_id, action, fields):
        tid = fields['body']['tradeId']
        return {'trade_detail_result': {'tradeId': tid, 'confirmed': True}}

    connector = _FakeConnector(handler)
    trades = [{'tradeType': 'fund', 'tradeId': f'p{i}'} for i in range(6)]
    result = ttfund_data.load_details(connector, 1, trades, limit=10, max_workers=3)
    assert result['pending'] == 0 and result['fetched'] == 6
    assert len(result['details']) == 6
