# -*- coding: utf-8 -*-
"""中欧财富/qiangungun 投资指南接入测试（离线、确定性）。

覆盖：
  - fetcher：行业投资分解析（不反转成温度）/ 空值跳过 / 分档规则 / 周度信号解析
  - 落库：source='qiangungun_guide' 每行业一条 single（按日唯一）+ 信号 composite
  - 读取：get_latest_industry_score 最新快照 + change 计算；get_latest_signal 取回

数据源契约：POST mobile.qiangungun.com/v1/guide/*（空参，零鉴权，2026-12-16 实测）。
"""

from datetime import date, timedelta

from app.services.adapters.qiangungun_guide_fetcher import (
    API_INDUSTRY_PARAM,
    API_LATEST_SIGNAL,
    API_WORTH_INVESTING,
    QiangungunGuideFetcher,
)
from app.services.qiangungun.qiangungun_guide_service import (
    GUIDE_SOURCE,
    SIGNAL_SOURCE,
    get_latest_industry_score,
    get_latest_signal,
)
from app.services.thermometer.service import TemperatureService

_WORTH_RESP = {
    'code': '000000',
    'data': {
        'thisWeekIndustry': [
            {
                'industryViewVo': {
                    'industryName': '国防军工',
                    'totalScore': '64',
                    'investmentAdvice': '中性',
                    'recommendedOperation': '正常买入',
                    'valuationMultiple': '50.2',
                    'riseAndFallType': '02',
                    'tagList': [],
                    'productId': '8100000282',
                    'productName': '中欧带你投国防军工',
                    'issueIndustryView': '军工上周走弱',
                },
                'productId': '8100000282',
            },
            {
                'industryViewVo': {
                    'industryName': '碳中和',
                    'totalScore': '--',
                    'investmentAdvice': '中性',
                },
            },
        ],
        'otherIndustry': [
            {
                'industryViewVo': {
                    'industryName': '医疗健康',
                    'totalScore': '51',
                    'investmentAdvice': '中性',
                    'recommendedOperation': '正常买入',
                    'tagList': ['低估值'],
                },
            },
        ],
    },
}

_PARAM_RESP = {
    'code': '000000',
    'data': {
        'industryParamVoList': [
            {
                'minScore': '45',
                'maxScore': '64',
                'investmentAdvice': '中性',
                'recommendedOperation': '正常买入',
                'investmentRatio': '1.0',
            },
        ],
        'indexParamVoList': [
            {
                'indexTypeCode': '03',
                'indexTypeName': '估值',
                'params': [{'minScore': '80.00', 'maxScore': '100.00', 'title': '低估'}],
            },
        ],
    },
}

_SIGNAL_RESP = {
    'code': '000000',
    'data': {
        'departureDate': '20261216',
        'currentWorkDay': '20261217',
        'endDate': '20261222',
        'title': '算力硬件与高股息红利集中回吐',
        'abstractDesc': '风格上价值优于成长。',
        'issueSynthesizeView': '上周A股窄幅震荡。\r\n结构分化明显。',
    },
}


class FakeFetcher(QiangungunGuideFetcher):
    def __init__(self, responses):
        # 跳过 BaseFetcher.__init__ 的 Session 构造
        self.responses = responses
        self.timeout = 10

    def _post(self, url):
        payload = self.responses.get(url)
        return payload.get('data') if payload else None


# ── fetcher ──


def test_fetch_industry_scores_parses_and_skips_invalid():
    f = FakeFetcher({API_WORTH_INVESTING: _WORTH_RESP})
    rows = f.fetch_industry_scores()
    assert len(rows) == 2  # 碳中和 totalScore='--' 被跳过
    assert rows[0]['name'] == '国防军工'
    assert rows[0]['score'] == 64.0
    assert rows[0]['advice'] == '中性'
    assert rows[0]['product_id'] == '8100000282'
    assert rows[1]['name'] == '医疗健康'


def test_score_not_inverted_to_temperature():
    """语义纪律：totalScore=64 原样返回，不做 100-64=36 反转。"""
    f = FakeFetcher({API_WORTH_INVESTING: _WORTH_RESP})
    rows = f.fetch_industry_scores()
    assert rows[0]['score'] == 64.0  # 投资价值分，不是温度


def test_fetch_empty_on_failure():
    f = FakeFetcher({})
    assert f.fetch_industry_scores() == []
    assert f.fetch_industry_param() == {}
    assert f.fetch_latest_signal() == {}
    assert f.fetch() is None


def test_fetch_param_and_signal():
    f = FakeFetcher({API_INDUSTRY_PARAM: _PARAM_RESP, API_LATEST_SIGNAL: _SIGNAL_RESP})
    param = f.fetch_industry_param()
    assert param['industry'][0]['investmentAdvice'] == '中性'
    assert param['index'][0]['indexTypeName'] == '估值'
    signal = f.fetch_latest_signal()
    assert signal['title'] == '算力硬件与高股息红利集中回吐'
    assert '\r' not in signal['synthesize_view']


# ── 落库 + 读取 ──


def _records(today):
    return [
        {
            'kind': 'single',
            'source': GUIDE_SOURCE,
            'name': '国防军工',
            'value': 64.0,
            'label': '中性',
            'unit': '分',
            'collected_at': today,
            'stale': False,
        },
        {
            'kind': 'single',
            'source': GUIDE_SOURCE,
            'name': '医疗健康',
            'value': 51.0,
            'label': '中性',
            'unit': '分',
            'collected_at': today,
            'stale': False,
        },
    ]


def test_saved_and_read_latest(db):
    today = date(2026, 12, 16)
    assert TemperatureService.save_singles(_records(today)) == 2
    data = get_latest_industry_score(db)
    assert data is not None
    assert data['updated_at'] == str(today)
    assert data['items'][0]['name'] == '国防军工'
    assert data['items'][0]['score'] == 64.0
    assert data['items'][0]['advice'] == '中性'


def test_change_vs_previous(db):
    today = date(2026, 12, 16)
    # 上一次 60（7天前），本次 64 → +4
    TemperatureService.save_singles(
        [
            {
                'kind': 'single',
                'source': GUIDE_SOURCE,
                'name': '国防军工',
                'value': 60.0,
                'label': '中性',
                'unit': '分',
                'collected_at': today - timedelta(days=7),
                'stale': False,
            }
        ]
    )
    TemperatureService.save_singles(
        [
            {
                'kind': 'single',
                'source': GUIDE_SOURCE,
                'name': '国防军工',
                'value': 64.0,
                'label': '中性',
                'unit': '分',
                'collected_at': today,
                'stale': False,
            }
        ]
    )
    data = get_latest_industry_score(db)
    item = next(i for i in data['items'] if i['name'] == '国防军工')
    assert item['change'] == 4.0
    assert item['history_days'] == 2


def test_signal_saved_and_read(db):
    today = date(2026, 12, 16)
    assert (
        TemperatureService.save_composites(
            [
                {
                    'kind': 'composite',
                    'source': SIGNAL_SOURCE,
                    'data': {
                        'signal': {'title': '本周信号', 'abstract': '摘要', 'synthesize_view': '综述'},
                        'param': {'industry': []},
                    },
                    'collected_at': today,
                }
            ]
        )
        == 1
    )
    data = get_latest_signal(db)
    assert data is not None
    assert data['title'] == '本周信号'
    assert data['param'] == {'industry': []}


def test_read_empty_db_returns_none(db):
    assert get_latest_industry_score(db) is None
    assert get_latest_signal(db) is None
