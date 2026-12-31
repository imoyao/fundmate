# -*- coding: utf-8 -*-
"""经理事实层 P0 维度扩展（#4165）判据。

覆盖六维度计算 + 缺失处理 + 指纹：
1. 持仓明细与行业集中度（top10 / CR3 / CR5 / HHI / 重合度 / 基准偏离）
2. 规模路径与容量（季度序列 / 增速 / 三条信号）
3. 持有人结构（无源表 → 全 null + unavailable）
4. 财务利润与费用（无财报源 → 利润 null；费率快照可算）
5. 同类参照系分位（同分类池 + 样本量 + 样本不足降级）
6. 季报原文证据锚点（摘句 + 来源标识）
另测：新维度数据源进 `fact_fingerprint`（期次前进 / 口径版本变化都必须失效）。
"""

from datetime import date, timedelta

from app.domains.funds.models import (
    FeeRatio,
    Fund,
    FundCompany,
    FundHolding,
    FundIndustryAlloc,
    FundManager,
    FundPeriodicReportMetrics,
    FundRiskMetrics,
    FundScaleHistory,
    FundType,
    Manager,
    ManagerAnalysisCache,
    ManagerSayDoCache,
)
from app.services.manager import manager_deep_analysis as deep
from app.services.manager.manager_evidence_anchors import build_evidence_anchors
from app.services.manager.manager_fact_dimensions import (
    FACT_DIMENSION_KEYS,
    build_fact_dimensions,
    collect_fact_marks,
)
from app.services.manager.manager_holder_financial import build_holder_structure, build_profit_fees
from app.services.manager.manager_holdings_detail import build_holdings_detail
from app.services.manager.manager_peer_quantile import MIN_POOL_SIZE, build_peer_quantiles
from app.services.manager.manager_scale_capacity import build_scale_capacity

FUND = '100001'
MGR = 'mgr000000001'


def _holding(db, code, period, basis, stock, ratio, rank, report_date=None):
    db.add(
        FundHolding(
            fund_code=code,
            report_period=period,
            report_date=report_date,
            holding_basis=basis,
            stock_code=stock,
            stock_name=f'股{stock}',
            ratio=ratio,
            rank=rank,
            source='eastmoney',
        )
    )


def _industry(db, code, period, scheme, industry, name, ratio, report_date=None):
    db.add(
        FundIndustryAlloc(
            fund_code=code,
            report_period=period,
            report_date=report_date,
            industry_code=industry,
            industry_name=name,
            scheme=scheme,
            ratio=ratio,
            source='eastmoney',
        )
    )


class TestHoldingsDetail:
    def _seed_holdings(self, db):
        # 最新期 top10：S1..S9 + S11；上一期 full：S1..S10 → 重合 9 只
        for i in range(1, 10):
            _holding(db, FUND, '2026Q3', 'top10', f'S{i:02d}', 10.0 - i, i, date(2026, 9, 30))
        _holding(db, FUND, '2026Q3', 'top10', 'S11', 1.0, 10, date(2026, 9, 30))
        for i in range(1, 11):
            _holding(db, FUND, '2026Q2', 'full', f'S{i:02d}', 10.0 - i, i, date(2026, 6, 30))
        _holding(db, FUND, '2026Q2', 'full', 'S99', 0.5, 11, date(2026, 6, 30))
        # 行业：total=100，份额 50/30/10/6/4 → cr3=90, hhi=0.25+0.09+0.01+0.0036+0.0016=0.3552
        for ind, name, ratio in (
            ('A', '制造', 50),
            ('B', '采矿', 30),
            ('C', '信息', 10),
            ('D', '电力', 6),
            ('E', '建筑', 4),
        ):
            _industry(db, FUND, '2026Q3', 'csrc', ind, name, ratio, date(2026, 9, 30))
        db.commit()

    def _penetration(self):
        return {
            'available': True,
            'items': [
                {'stock_code': 'S01', 'ratio_in_nv': 10.0, 'quote': {'available': True, 'excess_pct': 5.0}},
                {'stock_code': 'S02', 'ratio_in_nv': 5.0, 'quote': {'available': True, 'excess_pct': -1.0}},
                {'stock_code': 'S03', 'ratio_in_nv': 1.0, 'quote': {'available': False, 'reason': '无日线'}},
            ],
        }

    def test_computes_holdings_industry_overlap_benchmark(self, db):
        self._seed_holdings(db)
        block = build_holdings_detail(db, FUND, self._penetration())

        assert block['coverage'] == 'available'
        assert block['available'] is True
        holdings = block['holdings']
        assert holdings['period'] == '2026Q3'
        assert len(holdings['top_holdings']) == 10
        assert holdings['top_holdings'][0]['stock_code'] == 'S01'
        assert holdings['top10_ratio'] == round(sum(10.0 - i for i in range(1, 10)) + 1.0, 2)

        industry = block['industry']
        assert industry['scheme'] == 'csrc'
        assert industry['cr3'] == 90.0
        assert industry['cr5'] == 100.0
        assert industry['hhi'] == 0.3552
        assert industry['top_industry']['industry_code'] == 'A'

        overlap = block['overlap']
        assert overlap['prev_period'] == '2026Q2'
        assert overlap['overlap_count'] == 9
        assert overlap['overlap_ratio'] == 90.0

        bench = block['benchmark_deviation']
        # 加权： (10*5 + 5*(-1)) / 15 = 3.0；算术平均 (5-1)/2 = 2.0
        assert bench['weighted_excess_pct'] == 3.0
        assert bench['simple_avg_excess_pct'] == 2.0
        assert bench['covered'] == 2 and bench['total'] == 3

    def test_missing_holdings_is_unavailable_with_nulls(self, db):
        block = build_holdings_detail(db, FUND, None)
        assert block['coverage'] == 'unavailable'
        assert block['available'] is False
        assert block['holdings'] is None
        assert block['industry'] is None
        assert block['overlap'] is None
        assert block['benchmark_deviation'] is None
        assert '无持仓披露' in block['reason']

    def test_gics_used_only_when_csrc_absent(self, db):
        _holding(db, FUND, '2026Q3', 'top10', 'S01', 10.0, 1, date(2026, 9, 30))
        _industry(db, FUND, '2026Q3', 'gics', '10', '能源', 40, date(2026, 9, 30))
        _industry(db, FUND, '2026Q3', 'gics', '15', '材料', 20, date(2026, 9, 30))
        db.commit()
        block = build_holdings_detail(db, FUND, None)
        assert block['industry']['scheme'] == 'gics'
        assert block['industry']['cr3'] == 100.0
        # 只有一期 + 无穿透 → partial
        assert block['coverage'] == 'partial'


class TestScaleCapacity:
    def _seed(self, db):
        for d, assets in (
            (date(2025, 9, 30), 10.0),
            (date(2025, 12, 31), 12.0),
            (date(2026, 3, 31), 15.0),
            (date(2026, 6, 30), 18.0),
            (date(2026, 9, 30), 24.0),
        ):
            db.add(FundScaleHistory(fund_code=FUND, report_date=d, net_assets=assets, total_shares=assets))
        db.commit()

    def _scale_block(self, pct=85.0, redeem=25.0):
        return {
            'scale_percentile': {'available': True, 'percentile': pct, 'pool_size': 30},
            'redeem': {'available': True, 'ratio': redeem},
        }

    def test_series_growth_and_signals(self, db):
        self._seed(db)
        trend = {
            'points': [
                {'report_date': '2026-06-30', 'rolling_alpha_annual': 4.0},
                {'report_date': '2026-09-30', 'rolling_alpha_annual': 2.0},
            ]
        }
        block = build_scale_capacity(db, FUND, self._scale_block(), trend)

        assert block['coverage'] == 'available'
        assert block['latest_period'] == '2026-09-30'
        assert block['latest_net_assets_yi'] == 24.0
        assert len(block['series']) == 5
        assert block['series'][0]['report_date'] == '2025-09-30'  # 升序
        assert block['series'][-1]['qoq_growth_pct'] == 33.33
        assert block['growth']['yoy_pct'] == 140.0
        assert block['growth']['yoy_base_period'] == '2025-09-30'

        triggers = {s['key']: s['triggered'] for s in block['capacity_signals']}
        assert triggers == {
            'scale_percentile_over_limit': True,
            'rapid_growth_yoy': True,
            'net_redeem_feedback': True,
        }
        assert '触发' in block['capacity_note']
        assert block['rolling_alpha']['available'] is True
        assert block['rolling_alpha']['earliest'] == 4.0

    def test_missing_signals_are_none_not_false(self, db):
        self._seed(db)
        block = build_scale_capacity(db, FUND, None, None)
        assert block['coverage'] == 'partial'
        by_key = {s['key']: s for s in block['capacity_signals']}
        assert by_key['scale_percentile_over_limit']['triggered'] is None
        assert by_key['scale_percentile_over_limit']['reason']
        assert by_key['net_redeem_feedback']['triggered'] is None
        assert '不可用' in block['capacity_note']
        assert block['rolling_alpha']['available'] is False
        assert block['rolling_alpha']['latest'] is None

    def test_no_scale_history_unavailable(self, db):
        block = build_scale_capacity(db, FUND, None, None)
        assert block['coverage'] == 'unavailable'
        assert block['available'] is False
        assert block['series'] == []
        assert block['latest_net_assets_yi'] is None


class TestHolderStructure:
    def test_unavailable_all_null(self, db):
        block = build_holder_structure(db, FUND)
        assert block['coverage'] == 'unavailable'
        assert block['available'] is False
        for key in ('institution_ratio', 'retail_ratio', 'manager_holding_ratio', 'employee_holding_ratio'):
            assert block[key] is None
        assert '无持有人结构数据源' in block['reason']


class TestProfitFees:
    def test_without_fees_no_zero_fill(self, db):
        block = build_profit_fees(db, FUND)
        assert block['coverage'] == 'unavailable'
        assert block['period_profit'] is None
        assert block['realized_profit'] is None
        assert block['fair_value_change'] is None
        assert block['trading_fee_ratio'] is None
        assert block['fees']['available'] is False
        assert block['fees']['total_operating_fee_pct'] is None

    def test_reads_fee_ratio_snapshot(self, db):
        db.add(Fund(fund_code=FUND, name='测试基金'))
        db.flush()
        for ftype, rate in (('management', 0.012), ('custody', 0.002), ('sales_service', 0.0)):
            db.add(FeeRatio(fund_code=FUND, fee_type=ftype, rate=rate))
        db.commit()
        block = build_profit_fees(db, FUND)
        assert block['coverage'] == 'partial'
        fees = block['fees']
        assert fees['complete'] is True
        assert fees['management_fee_pct'] == 1.2
        assert fees['custody_fee_pct'] == 0.2
        assert fees['sales_service_fee_pct'] == 0.0
        assert fees['total_operating_fee_pct'] == 1.4
        # 利润类字段仍无源，不得填 0
        assert block['period_profit'] is None


class TestPeerQuantiles:
    def _seed_type_and_pool(self, db, pool_size):
        ftype = FundType(name='混合型')
        db.add(ftype)
        db.flush()
        for i in range(pool_size):
            code = f'30{i:04d}'
            db.add(Fund(fund_code=code, name=f'基金{i}', fund_type_id=ftype.id))
            db.add(
                FundRiskMetrics(
                    fund_code=code,
                    as_of=date(2026, 12, 23),
                    fund_type_id=ftype.id,
                    annual_return=float(i + 1),
                    max_drawdown=-float(i + 1),
                    annual_volatility=float(i + 1),
                    basis='acc_nav',
                    window_label='近3年',
                )
            )
            db.add(FundScaleHistory(fund_code=code, report_date=date(2026, 9, 30), net_assets=float(i + 1)))
        db.commit()
        return f'300{pool_size - 1:03d}'  # 最大值那只作主体

    def test_percentile_and_sample_size(self, db):
        subject = self._seed_type_and_pool(db, MIN_POOL_SIZE)
        block = build_peer_quantiles(db, subject)
        assert block['coverage'] == 'available'
        assert block['peer_definition']['fund_type_name'] == '混合型'
        assert block['peer_definition']['sample_size'] == {
            'annual_return': MIN_POOL_SIZE,
            'max_drawdown': MIN_POOL_SIZE,
            'annual_volatility': MIN_POOL_SIZE,
            'size': MIN_POOL_SIZE,
        }
        # 主体取最大值 → 升序位置分位 = (n-1)/n*100
        expected = round((MIN_POOL_SIZE - 1) / MIN_POOL_SIZE * 100, 2)
        assert block['metrics']['annual_return']['percentile'] == expected
        assert block['metrics']['size']['percentile'] == expected
        assert block['metrics']['annual_return']['value'] == float(MIN_POOL_SIZE)

    def test_small_pool_degrades(self, db):
        subject = self._seed_type_and_pool(db, 3)
        block = build_peer_quantiles(db, subject)
        assert block['coverage'] == 'partial'
        assert block['metrics']['annual_return']['percentile'] is None
        assert block['metrics']['annual_return']['pool_size'] == 3
        assert '样本不足' in block['metrics']['annual_return']['reason']

    def test_untyped_fund_unavailable(self, db):
        db.add(Fund(fund_code=FUND, name='未分类基金'))
        db.commit()
        block = build_peer_quantiles(db, FUND)
        assert block['coverage'] == 'unavailable'
        assert block['metrics'] is None
        assert '暂无类型划分' in block['reason']


class TestEvidenceAnchors:
    def test_extracts_quotes_and_source(self, db):
        db.add(
            ManagerSayDoCache(
                mgr_code=MGR,
                payload_json={
                    'available': True,
                    'label': '一致',
                    'summary': '1 个行业一致',
                    'fund_code': '000828',
                    'fund_name': '测试基金',
                    'report_date': '2026-09-30',
                    'report_type': '季报',
                    'nodes': [
                        {
                            'industry': '半导体',
                            'node_type': '经理提及行业',
                            'statement': '看好先进逻辑',
                            'quote': '先进逻辑及存储扩产拉动',
                            'quote_matched': '先进逻辑及存储扩产拉动',
                            'quote_offset': 16,
                            'statement_verbatim': True,
                            'action_tag': '知行合一',
                            'label': '一致',
                        },
                        {'industry': '无引句行业', 'quote': '   ', 'statement': '摘要'},
                    ],
                },
            )
        )
        db.commit()
        block = build_evidence_anchors(db, MGR)
        assert block['coverage'] == 'available'
        assert len(block['anchors']) == 1
        assert block['anchors'][0]['quote'] == '先进逻辑及存储扩产拉动'
        assert block['anchors'][0]['quote_offset'] == 16
        source = block['source']
        assert source['report_date'] == '2026-09-30'
        assert source['report_type'] == '季报'
        # 公告标题上游未提供 —— 如实 null，不臆造
        assert source['announcement_title'] is None
        assert source['title_note']

    def test_missing_snapshot_unavailable(self, db):
        block = build_evidence_anchors(db, MGR)
        assert block['coverage'] == 'unavailable'
        assert block['available'] is False
        assert block['anchors'] == []
        assert block['source'] is None

    def test_available_but_no_quotes_partial(self, db):
        db.add(ManagerSayDoCache(mgr_code=MGR, payload_json={'available': True, 'nodes': []}))
        db.commit()
        block = build_evidence_anchors(db, MGR)
        assert block['coverage'] == 'partial'
        assert block['anchors'] == []


class TestFactDimensionsAggregateAndFingerprint:
    def _seed_manager(self, db):
        comp = FundCompany(code='T9001', name='测试基金')
        db.add(comp)
        db.flush()
        mgr = Manager(mgr_code=MGR, name='测试经理', company_id=comp.id)
        db.add(mgr)
        db.flush()
        fund = Fund(fund_code=FUND, name='测试成长混合')
        db.add(fund)
        db.flush()
        db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
        db.commit()
        return mgr

    def test_all_six_keys_present(self, db):
        self._seed_manager(db)
        blocks = build_fact_dimensions(db, MGR, FUND, {})
        assert set(blocks) == set(FACT_DIMENSION_KEYS)
        for key, block in blocks.items():
            assert block['coverage'] in ('available', 'partial', 'unavailable'), key

    def test_collect_marks_and_fingerprint_changes(self, db):
        self._seed_manager(db)
        _holding(db, FUND, '2026Q3', 'top10', 'S01', 10.0, 1, date(2026, 9, 30))
        _industry(db, FUND, '2026Q3', 'csrc', 'C', '制造', 50.0)
        db.add(FundScaleHistory(fund_code=FUND, report_date=date(2026, 9, 30), net_assets=5.0))
        db.commit()

        marks = collect_fact_marks(db, MGR, FUND)
        assert marks[f'holdings:{FUND}'] == '2026Q3|2026-09-30'
        assert marks[f'industry:{FUND}'] == '2026Q3|'
        assert marks[f'scale:{FUND}'] == '2026-09-30'
        assert 'peer_risk' in marks and f'saydo:{MGR}' in marks and f'fees:{FUND}' in marks

        base = deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), marks)
        fp1 = deep.build_fingerprint(base)
        # 新一期持仓（期次前进）→ 指纹必须变
        newer = dict(marks, **{f'holdings:{FUND}': '2026Q4|2026-12-31'})
        fp2 = deep.build_fingerprint(deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), newer))
        assert fp1 != fp2
        # 维度口径版本进指纹
        old = deep.FACT_CALIBER_VERSION
        try:
            deep.FACT_CALIBER_VERSION = 'v999'
            fp3 = deep.build_fingerprint(base)
        finally:
            deep.FACT_CALIBER_VERSION = old
        assert fp1 != fp3

    def test_deep_analysis_payload_has_dimensions_and_invalidates(self, db):
        """端到端：事实包含新块；新增持仓期次让缓存失效（新维度进指纹）。"""
        self._seed_manager(db)
        # 让代表作能选出来（窗口内有净值）
        from app.domains.funds.models import DailyWorth

        for i in range(3):
            db.add(DailyWorth(fund_code=FUND, date=date.today() - timedelta(days=i), unit_nav=1.0, acc_nav=1.0))
        db.commit()

        first = deep.build_manager_deep_analysis(db, MGR)
        assert first is not None
        for key in FACT_DIMENSION_KEYS:
            assert key in first
        assert first['cached'] is False

        # 新一期持仓披露 → marks 变 → 指纹变 → 重算
        _holding(db, FUND, '2026Q3', 'top10', 'S01', 10.0, 1, date(2026, 9, 30))
        db.commit()
        second = deep.build_manager_deep_analysis(db, MGR)
        assert second['cached'] is False
        assert db.query(ManagerAnalysisCache).count() == 2
        assert second['fact_fingerprint'] != first['fact_fingerprint']

    def test_periodic_content_mark_invalidates_on_field_fill_same_report_date(self, db):
        """#4211：报告日不变、正文补齐核心字段也必须让指纹前进（含产品矩阵分支）。"""
        self._seed_manager(db)
        db.add(
            FundPeriodicReportMetrics(
                fund_code=FUND,
                report_date=date(2026, 6, 30),
                institution_share_ratio=9.13,
                retail_share_ratio=90.87,
                source='ths_f10_holder',
            )
        )
        db.commit()

        marks = collect_fact_marks(db, MGR, FUND)
        assert marks[f'periodic:{FUND}'] is not None
        assert marks[f'periodic:{FUND}'].startswith('2026-06-30|n=1|')
        base = deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), marks)
        fp1 = deep.build_fingerprint(base)

        # 同报告日、同机构占比，但正文补进经理自持 / 盈利投资者占比 / 加权利润率
        row = db.query(FundPeriodicReportMetrics).one()
        row.manager_holding_range = '10-50万份'
        row.profitable_investor_ratio = 96.65
        row.weighted_avg_nav_profit_rate = 84.86
        row.source = 'em_notice_report'
        row.parse_version = 'em-notice-periodic-v3'
        db.commit()

        marks2 = collect_fact_marks(db, MGR, FUND)
        fp2 = deep.build_fingerprint(deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), marks2))
        assert marks2[f'periodic:{FUND}'] != marks[f'periodic:{FUND}']
        assert marks2[f'matrix:{MGR}'] != marks[f'matrix:{MGR}']
        assert fp2 != fp1

        # 确定性：无字段变化的重复读取不应误失效
        marks3 = collect_fact_marks(db, MGR, FUND)
        fp3 = deep.build_fingerprint(deep.AnalysisInputs(MGR, FUND, date(2024, 1, 1), date(2026, 12, 27), marks3))
        assert fp3 == fp2

    def test_deep_analysis_cache_invalidates_when_periodic_fields_filled(self, db):
        """端到端：同报告日补齐正文核心字段 → 旧缓存自动失效并重算。"""
        self._seed_manager(db)
        from app.domains.funds.models import DailyWorth

        for i in range(3):
            db.add(DailyWorth(fund_code=FUND, date=date.today() - timedelta(days=i), unit_nav=1.0, acc_nav=1.0))
        db.add(
            FundPeriodicReportMetrics(
                fund_code=FUND,
                report_date=date(2026, 6, 30),
                institution_share_ratio=9.13,
                source='ths_f10_holder',
            )
        )
        db.commit()

        first = deep.build_manager_deep_analysis(db, MGR)
        assert first is not None and first['cached'] is False

        row = db.query(FundPeriodicReportMetrics).one()
        row.manager_holding_range = '10-50万份'
        row.profitable_investor_ratio = 96.65
        row.source = 'em_notice_report'
        db.commit()

        second = deep.build_manager_deep_analysis(db, MGR)
        assert second is not None and second['cached'] is False
        assert second['fact_fingerprint'] != first['fact_fingerprint']
        assert db.query(ManagerAnalysisCache).count() == 2
