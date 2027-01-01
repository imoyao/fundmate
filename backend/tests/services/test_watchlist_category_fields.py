# -*- coding: utf-8 -*-
"""品类视图统一表展示字段测试（#4022）。

覆盖：
- 经理：华泰综合评分 / 天天任职年化 / 在管规模 / 权威代表作；
- 基金：经理关联（在任标记）/ 规模 / 公司 / 区间与年化收益（复用净值）；
- 可转债：价格 / 转股价值 / 剩余规模 / 正股 / 双低；
- 缺失降级：无数据字段保持 None（不写 0）；
- 批量 ctx 路径与逐行回退路径口径一致。
"""

from datetime import date, timedelta

from app.core.time_utils import today_shanghai
from app.domains.funds.models import (
    DailyWorth,
    Fund,
    FundCompany,
    FundHolding,
    FundIndustryAlloc,
    FundManager,
    FundRiskMetrics,
    Manager,
    ManagerScore,
    ManagerTenure,
)
from app.domains.indices.models import IndexConstituent
from app.domains.securities.models import ConvertibleBondTerm
from app.domains.stocks.models import StockValuation
from app.domains.watchlist.models import WatchlistItem
from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION
from app.services.watchlist_display import BatchContext, apply_deferred_display_fields
from app.services.watchlist_display.category_fields import compute_fund_return_fields

MGR_SYMBOL = 'MGR_4202A53A90FB'
MGR_CODE = '4202a53a90fb'
FUND_CODE = '000001'
BOND_SYMBOL = 'SZ127116'


def _seed(db):
    today = today_shanghai()
    company = FundCompany(code='80000229', name='易方达基金')
    db.add(company)
    db.flush()

    fund = Fund(
        fund_code=FUND_CODE,
        name='测试成长混合',
        company_id=company.id,
        scale=12.5,
        dominant_style='大盘成长',
        equity_position=88.8,
        morningstar_rating=4,
    )
    db.add(fund)
    db.flush()

    mgr = Manager(
        mgr_code=MGR_CODE,
        name='张坤',
        company_id=company.id,
        appointment_date=date(2012, 9, 28),
        sum_scale=307.94,
        best_return=297.54,
    )
    db.add(mgr)
    db.flush()

    db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id, is_classic=False))
    db.add(ManagerTenure(fund_id=fund.id, mgr_id=mgr.id, start_date=today - timedelta(days=800), current=True))

    db.add(
        ManagerScore(
            mgr_code=MGR_CODE,
            provider='htbr',
            as_of='2026-12-18',
            payload_json={
                'dimensions': [
                    {'key': 'overall', 'label': '综合评分', 'percent': 44.49, 'rank': 1950, 'peer_count': 3513},
                ]
            },
        )
    )
    db.add(
        ManagerScore(
            mgr_code=MGR_CODE,
            provider='ttfund',
            as_of='2026-12-04',
            payload_json={
                'performance': {'annualized_return': 5.9978},
                'profile': {'current_fund_count': 4, 'experience_years': 14.24},
                'risk_metrics': {
                    'max_drawdown': {'year_3': {'value': 36.2603}},
                    'sharpe': {'year_3': {'value': 0.2971}},
                    'volatility': {'year_3': {'value': 19.1187}},
                },
            },
        )
    )

    for days_ago, nav in ((800, 1.0), (365, 1.1), (30, 1.2), (0, 1.32)):
        db.add(
            DailyWorth(
                fund_code=FUND_CODE,
                date=today - timedelta(days=days_ago),
                unit_nav=nav,
                acc_nav=nav,
            )
        )

    # BatchContext 的基金净值预取按 watchlist/positions 的 asset_type 反查基金码
    db.add(WatchlistItem(symbol=FUND_CODE, market='OF', asset_type='FUND', status='WATCHING', family_id=1))

    # 代表作风格标签源数据（#4024）：10 只 top10 重仓，占比合计 70%（≥66 高集中）；
    # csrc 第一大行业 40%（<60 行业分散）；前 9 只属沪深300 成分（覆盖 90%、大盘占比 90% ≥67.4 偏大盘）
    for i in range(10):
        stock = f'600{i:03d}'
        db.add(
            FundHolding(
                fund_code=FUND_CODE,
                report_period='2026Q2',
                holding_basis='top10',
                stock_code=stock,
                ratio=7.0,
                rank=i + 1,
                source='eastmoney',
            )
        )
    db.add(
        FundIndustryAlloc(
            fund_code=FUND_CODE,
            report_period='2026Q2',
            industry_code='C',
            industry_name='制造业',
            scheme='csrc',
            ratio=40.0,
            source='eastmoney',
        )
    )
    for i in range(9):
        db.add(IndexConstituent(index_code='000300', symbol=f'600{i:03d}'))

    db.add(
        ConvertibleBondTerm(
            symbol=BOND_SYMBOL,
            bond_code='127116',
            name='瑞鹄转02',
            price=129.019,
            convert_value=84.5785,
            premium_rate=52.54,
            remain_size=6.86,
            stock_name='瑞鹄模具',
            rating='AA',
        )
    )
    db.commit()


def test_manager_category_fields(db):
    _seed(db)
    out = {}
    apply_deferred_display_fields(out, MGR_SYMBOL, 'manager', db)

    assert out['manager_score_percent'] == 44.49
    assert out['manager_score_rank'] == 1950
    assert out['manager_score_peer_count'] == 3513
    assert out['manager_score_as_of'] == '2026-12-18'
    assert out['manager_annualized_return'] == 5.9978
    assert out['manager_fund_count'] == 4
    assert out['manager_max_drawdown_3y'] == 36.2603
    assert out['manager_sharpe_3y'] == 0.2971
    assert out['manager_volatility_3y'] == 19.1187
    assert out['manager_scale'] == 307.94
    assert out['manager_tenure_display']
    assert out['manager_best_return_display']
    rep = out['manager_representative']
    assert rep and rep['fund_code'] == FUND_CODE
    assert rep['fund_name'] == '测试成长混合'
    assert rep['annualized_return'] is not None
    # 代表作风格标签（#4024）：维度顺序与判据 key 稳定，data 不足维度缺席
    labels = out['manager_style_labels']
    assert [x['dim'] for x in labels] == ['concentration', 'industry', 'size']
    assert [x['key'] for x in labels] == [
        'concentration_high',
        'industry_low',
        'size_large',
    ]
    assert all(x['basis'] for x in labels)


def test_fund_category_fields(db):
    _seed(db)
    out = {}
    apply_deferred_display_fields(out, FUND_CODE, 'fund', db)

    assert out['fund_managers'] == [{'code': MGR_CODE, 'name': '张坤', 'is_current': True}]
    assert out['fund_scale'] == 12.5
    assert out['fund_company'] == '易方达基金'
    assert out['fund_morningstar_rating'] == 4
    assert out['fund_dominant_style'] == '大盘成长'
    assert out['fund_equity_position'] == 88.8
    # 未种 fund_risk_metrics 时同类分位诚实为 None（不写 0）
    assert out['fund_sharpe_peer_percentile'] is None
    # 现任经理任期年化（两点口径，800 天 1.0→1.32）：(1.32)^(365/800)-1 ≈ 13.50%
    assert out['fund_manager_tenure_return'] == round((1.32 ** (365 / 800) - 1) * 100, 2)
    assert out['fund_return_1m'] == 10.0
    assert out['fund_return_1y'] == 20.0
    assert out['fund_return_3y'] == 32.0
    assert out['fund_annualized_3y'] is not None


def test_bond_category_fields_and_double_low(db):
    _seed(db)
    out = {}
    apply_deferred_display_fields(out, BOND_SYMBOL, 'bond', db)

    assert out['bond_price'] == 129.019
    assert out['bond_convert_value'] == 84.5785
    assert out['bond_remain_size'] == 6.86
    assert out['bond_stock_name'] == '瑞鹄模具'
    assert out['bond_double_low'] == 181.56


def test_missing_data_stays_none(db):
    db.add(
        ConvertibleBondTerm(
            symbol='SZ000001',
            bond_code='000001',
            name='缺价转债',
            rating='AA',
        )
    )
    db.commit()
    out = {}
    apply_deferred_display_fields(out, 'SZ000001', 'bond', db)
    assert out['bond_price'] is None
    assert out['bond_double_low'] is None


def test_batch_context_matches_uncached(db):
    _seed(db)
    ctx = BatchContext(db, 1, [MGR_SYMBOL, FUND_CODE], need_display_fields=True, need_base_fields=False)

    mgr_out = {}
    apply_deferred_display_fields(mgr_out, MGR_SYMBOL, 'manager', db, ctx)
    assert mgr_out['manager_score_percent'] == 44.49
    assert mgr_out['manager_max_drawdown_3y'] == 36.2603
    assert mgr_out['manager_sharpe_3y'] == 0.2971
    assert mgr_out['manager_volatility_3y'] == 19.1187
    assert mgr_out['manager_representative']['fund_code'] == FUND_CODE
    assert [x['key'] for x in mgr_out['manager_style_labels']] == [
        'concentration_high',
        'industry_low',
        'size_large',
    ]

    fund_out = {}
    apply_deferred_display_fields(fund_out, FUND_CODE, 'fund', db, ctx)
    assert fund_out['fund_managers'] == [{'code': MGR_CODE, 'name': '张坤', 'is_current': True}]
    assert fund_out['fund_return_1y'] == 20.0
    assert fund_out['fund_annualized_3y'] is not None
    assert fund_out['fund_sharpe_peer_percentile'] is None
    assert fund_out['fund_manager_tenure_return'] == round((1.32 ** (365 / 800) - 1) * 100, 2)


def test_manager_risk_metrics_missing_stays_none(db):
    _seed(db)
    row = db.query(ManagerScore).filter_by(mgr_code=MGR_CODE, provider='ttfund').one()
    row.payload_json = {'performance': {'annualized_return': 5.0}}
    db.commit()
    out = {}
    apply_deferred_display_fields(out, MGR_SYMBOL, 'manager', db)
    assert out['manager_max_drawdown_3y'] is None
    assert out['manager_sharpe_3y'] is None
    assert out['manager_volatility_3y'] is None


def test_fund_sharpe_peer_percentile(db):
    from app.services.fund.fund_risk_ranking import peer_percentiles_for

    _seed(db)
    today = today_shanghai()
    # 同一 fund_type_id 下放满 5 只当前口径快照（达到 MIN_PEER_SAMPLE=5 门槛）
    peers = [(FUND_CODE, 0.9)] + [(f'00010{i}', 0.1 * i) for i in range(1, 5)]
    for code, sharpe in peers:
        db.add(
            FundRiskMetrics(
                fund_code=code,
                as_of=today,
                fund_type_id=77,
                sharpe=sharpe,
                sample_points=100,
                basis='acc_nav',
                window_label='近3年',
                caliber_version=CALIBER_VERSION,
            )
        )
    db.commit()

    uncached = {}
    apply_deferred_display_fields(uncached, FUND_CODE, 'fund', db)
    # 5 只里高于 4 只 → 经验分位 4/5*100 = 80.0（分位越大越好）
    assert uncached['fund_sharpe_peer_percentile'] == 80.0
    assert peer_percentiles_for(db, [FUND_CODE])[FUND_CODE]['sharpe'] == 80.0

    ctx = BatchContext(db, 1, [FUND_CODE], need_display_fields=True, need_base_fields=False)
    cached = {}
    apply_deferred_display_fields(cached, FUND_CODE, 'fund', db, ctx)
    assert cached['fund_sharpe_peer_percentile'] == 80.0

    # 改成分布在 4 只小类样本（<5）的类别：同类样本不足不出分位
    for row in db.query(FundRiskMetrics).filter(FundRiskMetrics.fund_type_id == 77).all():
        if row.fund_code != FUND_CODE:
            row.fund_type_id = 78
    db.commit()
    out_small = {}
    apply_deferred_display_fields(out_small, FUND_CODE, 'fund', db)
    assert out_small['fund_sharpe_peer_percentile'] is None


def test_compute_fund_return_fields_insufficient():
    today = today_shanghai()
    rows = [DailyWorth(fund_code='X', date=today - timedelta(days=10), acc_nav=1.0)]
    assert compute_fund_return_fields(rows) == {}


def test_compute_fund_return_fields_anchor_to_last_nav():
    """数据陈旧时窗口锚定序列末点：不再按 today 切窗后退化首点导致整屏同值。"""
    rows = [
        DailyWorth(fund_code='X', date=date(2025, 1, 1), acc_nav=1.0),
        DailyWorth(fund_code='X', date=date(2025, 11, 1), acc_nav=1.2),
        DailyWorth(fund_code='X', date=date(2025, 12, 1), acc_nav=1.32),
    ]
    out = compute_fund_return_fields(rows)
    assert out['fund_return_1m'] == 10.0  # 锚 2025-12-01 回看 30 天 → 2025-11-01 的 1.2
    assert out['fund_return_1y'] == 32.0
    assert out['fund_return_ytd'] == 32.0


def test_interval_return_start_after_last_point_is_none():
    """窗口起点晚于末点 ⇒ None，不退化到首点（与 fund_performance 同修）。"""
    from app.services.watchlist_display.category_fields import _interval_return

    points = [(date(2025, 1, 1), 1.0), (date(2025, 12, 1), 1.32)]
    assert _interval_return(points, date(2026, 1, 1)) is None
    # 起点早于首点 → 取首点（首点 ≥ 起点）
    assert _interval_return(points, date(2024, 12, 1)) == 32.0


def test_manager_style_labels_and_tenure_return_missing_stay_empty(db):
    """无重仓披露 / 任期覆盖不足一年时，风格标签为空列表、任期年化为 None（不编数）。"""
    _seed(db)
    db.query(FundHolding).delete()
    db.query(FundIndustryAlloc).delete()
    db.query(IndexConstituent).delete()
    # 任期缩短到 100 天（<365），且净值只覆盖 ~30 天
    today = today_shanghai()
    tenure = db.query(ManagerTenure).one()
    tenure.start_date = today - timedelta(days=100)
    db.query(DailyWorth).delete()
    db.add(
        DailyWorth(
            fund_code=FUND_CODE,
            date=today - timedelta(days=30),
            unit_nav=1.0,
            acc_nav=1.0,
        )
    )
    db.add(DailyWorth(fund_code=FUND_CODE, date=today, unit_nav=1.05, acc_nav=1.05))
    db.commit()

    mgr_out = {}
    apply_deferred_display_fields(mgr_out, MGR_SYMBOL, 'manager', db)
    assert mgr_out['manager_style_labels'] == []
    fund_out = {}
    apply_deferred_display_fields(fund_out, FUND_CODE, 'fund', db)
    assert fund_out['fund_manager_tenure_return'] is None


def test_stock_valuation_fields_cached_and_uncached(db):
    """个股估值（#4035）：按 Wind 代码取最新交易日一行，批量 ctx 与逐行回退口径一致。"""
    today = today_shanghai()
    db.add(
        StockValuation(
            wind_code='600519.SH',
            trade_date=today - timedelta(days=1),
            name='贵州茅台',
            pe=22.0,
            pb=7.5,
            pe_percentile=40.0,
            pb_percentile=28.0,
            source='wind_stock_valuation',
            window='5y',
        )
    )
    db.add(
        StockValuation(
            wind_code='600519.SH',
            trade_date=today,
            name='贵州茅台',
            pe=23.26,
            pb=8.03,
            pe_percentile=43.52,
            pb_percentile=31.30,
            source='wind_stock_valuation',
            window='5y',
        )
    )
    db.commit()

    uncached = {}
    apply_deferred_display_fields(uncached, 'SH600519', 'stock', db)
    assert uncached['stock_pe'] == 23.26
    assert uncached['stock_pb'] == 8.03
    assert uncached['stock_pe_percentile'] == 43.52
    assert uncached['stock_pb_percentile'] == 31.30
    assert uncached['stock_valuation_date'] == str(today)

    ctx = BatchContext(db, 1, ['SH600519'], need_display_fields=True, need_base_fields=False)
    cached = {}
    apply_deferred_display_fields(cached, 'SH600519', 'stock', db, ctx)
    assert cached == uncached


def test_stock_valuation_fields_missing_stay_none(db):
    """无落库估值 / 负 PE 被适配器丢弃为 None 时，前端显 —（不写 0）。"""
    db.add(
        StockValuation(
            wind_code='000001.SZ',
            trade_date=today_shanghai(),
            name='平安银行',
            pe=None,  # 亏损股负 PE 被丢弃
            pb=0.55,
            pe_percentile=None,
            pb_percentile=20.0,
            source='wind_stock_valuation',
            window='5y',
        )
    )
    db.commit()

    out = {}
    apply_deferred_display_fields(out, 'SZ000001', 'stock', db)
    assert out['stock_pe'] is None
    assert out['stock_pb'] == 0.55
    assert out['stock_pe_percentile'] is None
    assert out['stock_pb_percentile'] == 20.0

    # 完全无落库估值：不写字段（schema 默认 None → 前端 —）
    miss = {}
    apply_deferred_display_fields(miss, 'SH600999', 'stock', db)
    assert miss.get('stock_pe') is None
    assert miss.get('stock_valuation_date') is None
