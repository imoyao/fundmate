# -*- coding: utf-8 -*-
"""中欧财富（qiangungun）股债性价比打分接入测试（离线、确定性）。

覆盖：
  - fetcher：当前打分解析（不反转成温度）/ 业务日期解析 / 档位匹配 / 历史序列 / 失败降级
  - 采集编排：业务日期落 single（非采集当天）+ 详情落 composite
  - 读取：当前分 + 历史序列 + 新鲜度 stale 判定；空库返回 None

数据源契约：POST mobile.qiangungun.com/v1/stockBondRatio/*（空参，零鉴权，2026-12-20 实测）。
"""

from datetime import date, timedelta

from app.services.adapters.qiangungun_stockbond_fetcher import (
    API_CONTENT,
    API_HISTORY,
    QiangungunStockBondFetcher,
)
from app.services.qiangungun.qiangungun_stockbond_service import (
    DETAIL_SOURCE,
    SCORE_NAME,
    SCORE_SOURCE,
    get_latest_stockbond,
)
from app.services.thermometer.service import TemperatureService

_CONTENT_RESP = {
    'code': '000000',
    'data': {
        'source': '43',
        'trend': 'DOWN',
        'latestDate': '20261211',
        'latestWeekScore': '50',
        'latestMonthScore': '62',
        'latestThreeMonthScore': '42',
        'latestYearScore': '47',
        'starLevelVoList': [
            {'minScore': '0', 'maxScore': '20', 'desc': '很低', 'advise': '低配股票类资产'},
            {
                'minScore': '40',
                'maxScore': '60',
                'desc': '适中',
                'advise': '均衡配置',
                'steadyRecommend': '可以选择均衡搭配',
                'advRecommend': '可以保持平配',
            },
            {'minScore': '80', 'maxScore': '100', 'desc': '很高', 'advise': '高配股票类资产'},
        ],
        'strategicPositions': [{'investorType': 'STEADY_INVESTOR', 'lowPositions': '5.00'}],
        'investmentStrategy': '均衡配置',
        'signalGuide': '3星内持续1周震荡，继续定投',
    },
}

_HISTORY_RESP = {
    'code': '000000',
    'data': {
        'historicalTrendVoList': [
            {'dataDate': '20261204', 'score': '50'},
            {'dataDate': '20261211', 'score': '43'},
            {'dataDate': 'BAD', 'score': '99'},  # 非法日期跳过
        ]
    },
}


class FakeFetcher(QiangungunStockBondFetcher):
    def __init__(self, responses):
        self.responses = responses
        self.timeout = 10

    def _post(self, url):
        payload = self.responses.get(url)
        return payload.get('data') if payload else None


# ── fetcher ──


def test_fetch_detail_parses_and_matches_level():
    f = FakeFetcher({API_CONTENT: _CONTENT_RESP})
    d = f.fetch_detail()
    assert d['score'] == 43.0
    assert d['data_date'] == date(2026, 12, 11)
    assert d['level'] == '适中'
    assert d['advice'] == '均衡配置'
    assert d['strategy'] == '均衡配置'
    assert d['signal_guide'] == '3星内持续1周震荡，继续定投'
    assert len(d['star_levels']) == 3


def test_score_not_inverted_to_temperature():
    """语义纪律：score=43 原样返回，不做 100-43=57 反转。"""
    f = FakeFetcher({API_CONTENT: _CONTENT_RESP})
    assert f.fetch_detail()['score'] == 43.0


def test_fetch_history_parses_and_skips_invalid_date():
    f = FakeFetcher({API_HISTORY: _HISTORY_RESP})
    rows = f.fetch_history()
    assert rows == [
        {'data_date': date(2026, 12, 4), 'score': 50.0},
        {'data_date': date(2026, 12, 11), 'score': 43.0},
    ]


def test_fetch_empty_on_failure():
    f = FakeFetcher({})
    assert f.fetch_detail() == {}
    assert f.fetch_history() == []
    assert f.fetch() is None


def test_fetch_detail_requires_valid_date_and_score():
    bad = {'code': '000000', 'data': {'source': '43', 'latestDate': 'BAD'}}
    assert FakeFetcher({API_CONTENT: bad}).fetch_detail() == {}


# ── 采集编排 ──


def test_collection_uses_business_date_not_collection_time():
    """关键纪律：collected_at 用上游业务日期，不是采集当天。"""
    from app.services.thermometer.qiangungun_stockbond_collection import collect_records

    records, errors = [], []
    fake = FakeFetcher({API_CONTENT: _CONTENT_RESP, API_HISTORY: _HISTORY_RESP})
    collect_records(records, errors, collected_at=date(2026, 12, 20), fetcher=fake)

    assert errors == []
    singles = [r for r in records if r['kind'] == 'single']
    composites = [r for r in records if r['kind'] == 'composite']
    # 历史两个点 + 业务日期（不是采集当天 12-20）
    assert len(singles) == 2
    assert {r['collected_at'] for r in singles} == {date(2026, 12, 4), date(2026, 12, 11)}
    assert all(r['source'] == SCORE_SOURCE and r['name'] == SCORE_NAME for r in singles)
    assert len(composites) == 1
    assert composites[0]['source'] == DETAIL_SOURCE
    assert composites[0]['collected_at'] == date(2026, 12, 11)
    assert composites[0]['data']['score'] == 43.0


# ── 落库 + 读取 ──


def _save_fixture(today):
    TemperatureService.save_singles(
        [
            {
                'kind': 'single',
                'source': SCORE_SOURCE,
                'name': SCORE_NAME,
                'value': 50.0,
                'label': '',
                'unit': '分',
                'collected_at': today - timedelta(days=7),
                'stale': False,
            },
            {
                'kind': 'single',
                'source': SCORE_SOURCE,
                'name': SCORE_NAME,
                'value': 43.0,
                'label': '适中',
                'unit': '分',
                'collected_at': today,
                'stale': False,
            },
        ]
    )
    TemperatureService.save_composites(
        [
            {
                'kind': 'composite',
                'source': DETAIL_SOURCE,
                'data': {'score': 43.0, 'level': '适中', 'strategy': '均衡配置', 'star_levels': []},
                'collected_at': today,
            },
        ]
    )


def test_read_latest_with_history_and_detail(db, monkeypatch):
    today = date.today() - timedelta(days=3)  # 新鲜（≤14 天）
    _save_fixture(today)
    data = get_latest_stockbond(db)
    assert data is not None
    assert data['score'] == 43.0
    assert data['level'] == '适中'
    assert data['updated_at'] == str(today)
    assert data['stale'] is False
    assert len(data['series']) == 2
    assert data['series'][-1] == {'date': str(today), 'score': 43.0}


def test_read_stale_when_upstream_stalled(db):
    old = date.today() - timedelta(days=20)  # 超 14 天容差
    _save_fixture(old)
    data = get_latest_stockbond(db)
    assert data['stale'] is True
    assert data['age_days'] >= 20


def test_read_empty_db_returns_none(db):
    assert get_latest_stockbond(db) is None
