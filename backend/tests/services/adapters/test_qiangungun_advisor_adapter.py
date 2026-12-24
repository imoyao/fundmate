# -*- coding: utf-8 -*-
"""中欧财富 / qiangungun 适配器单测。

全部走 **mock 响应**，不依赖外网。钉住几类「写错不报错、只会数据悄悄不对」的点：

1. 区间收益是**百分数字符串**（``83.96`` = 83.96%），不得除 100；
2. 风险指标取 ``fofRiskIndexList`` 的 **total（成立以来）** 组，lastYear 只进 extra；
3. ``fund_code`` 取 ``subProductList[].fundId``（六位基金代码）而非平台 productId；
4. 日期 ``YYYYMMDD`` → ISO（落库层只认 ISO）；
5. 调仓是**空数据面**（只有期次观点、无基金级前后占比），不得伪造调仓行；
6. ``benchmark`` 是 canonical 列（本适配器是首个写者），读者=详情页业绩表现表。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.services.adapters.advisor_source import (  # noqa: E402
    CANONICAL_OVERVIEW_COLUMNS,
    get_advisor_source,
    registered_platforms,
)
from app.services.adapters.qiangungun_advisor_adapter import (  # noqa: E402
    QiangungunAdvisorAdapter,
    _to_float,
    _to_iso_date,
)

CODE = '8100000078'

DETAIL = {
    'fofId': 8100000078,
    'fofName': '超级股票全明星',
    'riskDesc': '中风险',
    'riskName': '03',
    'fundTypeDesc': '投顾组合',
    'totalRate': '83.96',
    'dailyRate': '0.15',
    'latestWeekRate': '-0.03',
    'latestMonthRate': '-0.82',
    'latestQuarterRate': '-16.55',
    'latestHalfYearRate': '-24.48',
    'latestYearRate': '-11.91',
    'currentYearRate': '-13.91',
    'latestTwoYearRate': '12.04',
    'latestThreeYearRate': '22.52',
    'fofPublish': '20200522',
    'navDate': '20261215',
    'strategyConcept': '投资目标：优选基金\r\n投资策略：动态调仓  ',
    'recommendDesc': '全市场严选股基',
    'standardDesc': '中证偏股基金指数 (930950.CSI)收益率 *98%+货币基金指数（H11025.CSI）收益率*2%',
    'fofRiskIndexList': [
        {
            'indexIntervalName': 'lastYear',
            'fofRiskIndexInfoVo': {'drawdown': '-31.89', 'waveRate': '25.31', 'sharpeRatio': '-0.47'},
        },
        {
            'indexIntervalName': 'total',
            'fofRiskIndexInfoVo': {'drawdown': '-45.43', 'waveRate': '20.52', 'sharpeRatio': '0.33'},
        },
    ],
    'subProductList': [
        {'fundId': '002980', 'productId': '600894', 'productName': '华夏创新前沿股票A', 'ratio': '7.33'},
        {'fundId': '166005', 'productId': '600748', 'productName': '中欧价值发现混合A', 'ratio': '7.32'},
        {'fundId': '', 'productId': '999999', 'productName': '无基金代码', 'ratio': '1.00'},
    ],
    'pieChartDataList': [
        {'assetTypeDesc': '股票类', 'ratio': '97.94'},
        {'assetTypeDesc': '现金类', 'ratio': '2.06'},
    ],
    'fundRebalanceInfo': {'fundRebalanceList': [{'fundName': '中欧价值发现混合A', 'targetRatio': '7.00'}]},
    'yearRateList': [{'year': '2025', 'rate': '32.83'}],
    'suggestHoldingDay': 1095,
    'publishTimes': '9年104天',
}

NAV = {
    'list': [
        {'navDate': '20261215', 'nav': '1.83958191'},
        {'navDate': '20261214', 'nav': '1.83681007'},
    ]
}


class FakeAdapter(QiangungunAdvisorAdapter):
    """只替换 HTTP 层，其余逻辑保持真实。"""

    def __init__(self, detail=None, nav=None):
        # 不调 super().__init__，避免建真实 Session
        self.logger = __import__('loguru').logger.bind(adapter='test')
        self._detail = detail
        self._nav = nav

    def _post(self, url, payload):
        if url.endswith('/v2/product/detail'):
            return self._detail
        if url.endswith('/v1/fof/queryFofNav'):
            return self._nav
        raise AssertionError(f'未预期的 URL: {url}')


# ── 平台注册 ──


def test_platform_registered():
    assert 'QIANGUNGUN' in registered_platforms()
    src = get_advisor_source('QIANGUNGUN')
    assert isinstance(src, QiangungunAdvisorAdapter)
    assert src.has_official_rebalances is False
    assert src.derive_rebalances_from_snapshots is False


def test_audit_identity_non_empty():
    src = QiangungunAdvisorAdapter()
    assert src.get_name() == 'qiangungun_advisor'
    assert src.get_version()


# ── 纯函数 ──


@pytest.mark.parametrize(
    'raw,expected',
    [('7.50', 7.5), ('', None), (None, None), ('-45.43', -45.43), ('abc', None), ('--', None)],
)
def test_to_float(raw, expected):
    assert _to_float(raw) == expected


@pytest.mark.parametrize(
    'raw,expected',
    [('20200522', '2020-05-22'), ('20261215', '2026-12-15'), ('2026-12-15', '2026-12-15'), ('', None), (None, None)],
)
def test_to_iso_date(raw, expected):
    assert _to_iso_date(raw) == expected


# ── 概览 ──


def test_fetch_overview_maps_percent_rates_without_dividing():
    ov = FakeAdapter(detail=DETAIL).fetch_overview(CODE)
    assert ov['return_since_incep'] == 83.96  # not 0.8396
    assert ov['return_1d'] == 0.15
    assert ov['return_1q'] == -16.55
    assert ov['return_2y'] == 12.04
    assert ov['return_3y'] == 22.52
    assert ov['name'] == '超级股票全明星'
    assert ov['risk_level'] == '中风险'


def test_fetch_overview_uses_total_risk_group():
    ov = FakeAdapter(detail=DETAIL).fetch_overview(CODE)
    assert ov['max_drawdown'] == -45.43  # total, not lastYear -31.89
    assert ov['volatility'] == 20.52
    assert ov['sharpe_ratio'] == 0.33
    assert ov['extra']['risk_lastYear']['max_drawdown'] == -31.89  # 近一组留 extra


def test_fetch_overview_benchmark_is_canonical():
    """benchmark 进 canonical（有读者=详情页），不是塞进 extra。"""
    assert 'benchmark' in CANONICAL_OVERVIEW_COLUMNS
    ov = FakeAdapter(detail=DETAIL).fetch_overview(CODE)
    assert ov['benchmark'].startswith('中证偏股基金指数')


def test_fetch_overview_dates_and_text():
    ov = FakeAdapter(detail=DETAIL).fetch_overview(CODE)
    assert ov['estab_date'] == '2020-05-22'
    assert ov['nav_date'] == '2026-12-15'
    assert '\r' not in ov['strategy_desc'] and '\n' not in ov['strategy_desc']
    assert ov['source_url'].endswith('/product/fof/dynamic/8100000078')


def test_fetch_overview_empty_on_failure():
    assert FakeAdapter(detail=None).fetch_overview(CODE) == {}


# ── 持仓 / 行业 ──


def test_fetch_holdings_uses_fund_id_not_product_id():
    h = FakeAdapter(detail=DETAIL).fetch_holdings(CODE)
    assert h['as_of_date'] == '2026-12-15'
    assert len(h['funds']) == 2  # 无 fundId 的那条被跳过
    assert h['funds'][0]['fund_code'] == '002980'
    assert h['funds'][0]['after_ratio'] == 7.33
    assert h['funds'][0]['pre_ratio'] is None


def test_fetch_industries():
    rows = FakeAdapter(detail=DETAIL).fetch_industries(CODE)
    assert rows == [
        {'industry_name': '股票类', 'ratio': 97.94},
        {'industry_name': '现金类', 'ratio': 2.06},
    ]


# ── 调仓（空面）/ 净值 ──


def test_fetch_rebalances_empty():
    """只有期次观点、无基金级前后占比 → 禁止伪造调仓行。"""
    assert FakeAdapter(detail=DETAIL).fetch_rebalances(CODE) == []


def test_fetch_nav_history_sorted_and_iso():
    rows = FakeAdapter(nav=NAV).fetch_nav_history(CODE)
    assert rows == [
        {'nav_date': '2026-12-14', 'nav': 1.83681007},
        {'nav_date': '2026-12-15', 'nav': 1.83958191},
    ]


def test_fetch_nav_history_raises_on_failure():
    """调不通必须抛错——空列表会被读成「无净值」（Port 契约）。"""
    with pytest.raises(RuntimeError):
        FakeAdapter(nav=None).fetch_nav_history(CODE)
