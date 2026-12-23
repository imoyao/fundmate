# -*- coding: utf-8 -*-
"""基金经理横向对比 + 经理级风格漂移（#1945 · #1941 P1）。

钉住的都是「写错了不会报错、只会显示成另一个结论」的几件事：

1. 入参归一（``MGR_`` 前缀 / 大写 / 去重）与人数闸门（<2 或 >4 → 400 而非静默截断）；
2. 经理不存在 → ``LookupError`` → 404（不是空列也不是 200）；
3. 重仓重叠沿用 ``holding_overlap`` 口径：**同口径才算**，口径不同给 ``available=False`` + ``reason``
   （季报前十大与半年报全量混算会系统性低估）；
4. 风格漂移取代表作基金的月度序列，按时间升序算「相邻时点换过主导风格」；
5. 合规边界：不输出排序 / 「胜出项数」/「谁更好」这类字段；``metric_directions`` 只表达
   指标含义（波动率越小越好 = False）。
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.db_factory import market_session_factory
from app.domains.funds.models import (
    Fund,
    FundCompany,
    FundHolding,
    FundManager,
    FundRiskMetrics,
    FundStyleExposure,
    Manager,
    ManagerTenure,
)
from app.services.manager.manager_compare import MAX_MANAGERS, MIN_MANAGERS, build_manager_compare, normalize_codes

BASE = date(2026, 12, 23)


# ── 归一与人数闸门 ───────────────────────────────────────────────


def test_normalize_strips_prefix_dedupes_and_keeps_order():
    codes = normalize_codes('MGR_AAA111, bbb222 ,AAA111')
    assert codes == ['aaa111', 'bbb222']


def test_normalize_rejects_too_few_and_too_many():
    with pytest.raises(ValueError):
        normalize_codes('onlyone')
    with pytest.raises(ValueError):
        normalize_codes(','.join(f'code{i}' for i in range(MAX_MANAGERS + 1)))
    with pytest.raises(ValueError):
        normalize_codes(None)


def test_boundaries_are_two_and_four():
    assert MIN_MANAGERS == 2
    assert MAX_MANAGERS == 4


# ── 种子数据 ─────────────────────────────────────────────────────


def _seed_company():
    with closing(market_session_factory()()) as db:
        row = db.query(FundCompany).filter(FundCompany.name == '横向对比公司').first()
        if row is None:
            row = FundCompany(code='MC0001', name='横向对比公司')
            db.add(row)
            db.commit()
        return row.id


def _seed_manager(code, name, company_id):
    with closing(market_session_factory()()) as db:
        row = db.query(Manager).filter(Manager.mgr_code == code).first()
        if row is None:
            db.add(Manager(mgr_code=code, name=name, company_id=company_id))
            db.commit()


def _seed_fund(code, name):
    with closing(market_session_factory()()) as db:
        row = db.query(Fund).filter(Fund.fund_code == code).first()
        if row is None:
            row = Fund(fund_code=code, name=name)
            db.add(row)
            db.commit()
        return row.id


def _link_representative(mgr_code, fund_code):
    """结一段在任满两年以上的任期 + 关联（代表作挑选的两条前提）。"""
    with closing(market_session_factory()()) as db:
        m = db.query(Manager).filter(Manager.mgr_code == mgr_code).first()
        f = db.query(Fund).filter(Fund.fund_code == fund_code).first()
        if db.query(FundManager).filter(FundManager.mgr_id == m.id, FundManager.fund_id == f.id).first() is None:
            db.add(FundManager(mgr_id=m.id, fund_id=f.id, is_classic=False))
        start = BASE - timedelta(days=800)
        if (
            db.query(ManagerTenure)
            .filter(ManagerTenure.mgr_id == m.id, ManagerTenure.fund_id == f.id, ManagerTenure.start_date == start)
            .first()
            is None
        ):
            db.add(
                ManagerTenure(fund_id=f.id, mgr_id=m.id, start_date=start, end_date=None, current=True, source='test')
            )
        db.commit()


def _seed_holding(fund_code, stock_code, ratio, rank, period='2026Q3', basis='full'):
    with closing(market_session_factory()()) as db:
        exists = (
            db.query(FundHolding)
            .filter(
                FundHolding.fund_code == fund_code,
                FundHolding.report_period == period,
                FundHolding.holding_basis == basis,
                FundHolding.stock_code == stock_code,
            )
            .first()
        )
        if exists is not None:
            exists.ratio = ratio
            exists.rank = rank
            return
        db.add(
            FundHolding(
                fund_code=fund_code,
                report_period=period,
                report_date=date(2026, 9, 30),
                holding_basis=basis,
                stock_code=stock_code,
                stock_name=f'股票{stock_code}',
                ratio=ratio,
                rank=rank,
                market_value=1000.0,
                source='eastmoney',
            )
        )
        db.commit()


def _seed_style(fund_code, stat_date, dominant, others=('大盘价值', '固收风格')):
    box = {dominant: 60.0}
    for name in others:
        box[name] = 20.0
    with closing(market_session_factory()()) as db:
        for name, value in box.items():
            exists = (
                db.query(FundStyleExposure)
                .filter(
                    FundStyleExposure.fund_code == fund_code,
                    FundStyleExposure.style_name == name,
                    FundStyleExposure.stat_date == stat_date,
                )
                .first()
            )
            if exists is not None:
                exists.value = Decimal(str(value))
                continue
            db.add(
                FundStyleExposure(
                    fund_code=fund_code,
                    stat_date=stat_date,
                    style_name=name,
                    value=Decimal(str(value)),
                    source='jiucaishuo_style',
                )
            )
        db.commit()


def _seed_risk(fund_code, fund_type_id=7700):
    from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION

    with closing(market_session_factory()()) as db:
        exists = (
            db.query(FundRiskMetrics)
            .filter(FundRiskMetrics.fund_code == fund_code, FundRiskMetrics.as_of == BASE)
            .first()
        )
        if exists is not None:
            exists.fund_type_id = fund_type_id
            db.commit()
            return
        db.add(
            FundRiskMetrics(
                fund_code=fund_code,
                as_of=BASE,
                fund_type_id=fund_type_id,
                annual_return=Decimal('12.5'),
                annual_volatility=Decimal('18.0'),
                max_drawdown=Decimal('-20.0'),
                sharpe=Decimal('0.68'),
                basis='acc_nav',
                window_label='近3年',
                sample_points=700,
                caliber_version=CALIBER_VERSION,
            )
        )
        db.commit()


def _two_managers():
    cid = _seed_company()
    _seed_manager('cmp001', '对比经理甲', cid)
    _seed_manager('cmp002', '对比经理乙', cid)
    _seed_fund('6C0001', '甲代表作')
    _seed_fund('6C0002', '乙代表作')
    _link_representative('cmp001', '6C0001')
    _link_representative('cmp002', '6C0002')
    return cid


# ── 对比本体 ────────────────────────────────────────────────────


def test_unknown_manager_raises_lookup_error():
    _two_managers()
    with closing(market_session_factory()()) as db:
        with pytest.raises(LookupError):
            build_manager_compare(db, 'cmp001,no_such_mgr')


def test_columns_carry_identity_and_representative():
    _two_managers()
    _seed_holding('6C0001', '000001', 8.0, 1)
    _seed_holding('6C0002', '000002', 7.0, 1)

    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'MGR_CMP001,CMP002')

    assert [m['mgr_code'] for m in data['managers']] == ['cmp001', 'cmp002']
    assert data['managers'][0]['representative']['fund_code'] == '6C0001'
    assert data['managers'][1]['representative']['fund_code'] == '6C0002'
    assert data['disclaimer'] == '客观参考，非投资建议'
    assert data['source']


def test_risk_snapshot_comes_from_same_calibre_filter():
    """风险快照与 fund_compare 同口径：非 acc_nav / 旧口径版本不参与。"""
    _two_managers()
    _seed_risk('6C0001')
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')
    risk = data['managers'][0]['risk']
    assert risk is not None
    assert risk['basis'] == 'acc_nav'
    assert risk['metrics']['sharpe'] == 0.68
    # 没落快照的第二位不拿 0 冒充
    assert data['managers'][1]['risk'] is None


def test_same_type_is_absolute_otherwise_percentile():
    _two_managers()
    _seed_risk('6C0001', fund_type_id=7700)
    _seed_risk('6C0002', fund_type_id=7700)
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')
    assert data['same_type'] is True
    assert data['comparison_basis'] == 'absolute'

    _seed_risk('6C0002', fund_type_id=8800)
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')
    assert data['same_type'] is False
    assert data['comparison_basis'] == 'percentile'


def test_metric_directions_read_from_authoritative_table():
    _two_managers()
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')
    assert data['metric_directions']['annual_volatility'] is False
    assert data['metric_directions']['sharpe'] is True
    assert data['metric_directions']['max_drawdown'] is True


def test_no_ranking_or_winner_fields_leak():
    """合规：只有事实，不排「谁更好」。"""
    _two_managers()
    _seed_holding('6C0001', '000001', 8.0, 1)
    _seed_holding('6C0002', '000001', 6.0, 1)
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')
    blob = repr(data)
    for banned in ('winner', 'wins', 'rank_order', 'recommend'):
        assert banned not in blob


# ── 重仓重叠 ────────────────────────────────────────────────────


def test_overlap_computed_when_basis_matches():
    _two_managers()
    _seed_holding('6C0001', '000001', 8.0, 1, basis='top10')
    _seed_holding('6C0001', '000002', 2.0, 2, basis='top10')
    _seed_holding('6C0002', '000001', 5.0, 1, basis='top10')
    _seed_holding('6C0002', '000003', 1.0, 2, basis='top10')

    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')

    row = data['overlaps'][0]
    assert row['available'] is True
    assert row['common_count'] == 1
    assert row['weighted_overlap'] == 5.0  # min(8, 5)
    assert round(row['jaccard'], 4) == round(1 / 3, 4)


def test_overlap_unavailable_when_basis_mismatch():
    """季报前十大 vs 半年报全量：不混算，给原因。"""
    _two_managers()
    _seed_holding('6C0001', '000001', 8.0, 1, basis='top10')
    _seed_holding('6C0002', '000001', 5.0, 1, basis='full')

    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')

    row = data['overlaps'][0]
    assert row['available'] is False
    assert '口径' in row['reason']
    assert row['weighted_overlap'] is None


def test_overlap_unavailable_when_no_representative():
    cid = _seed_company()
    _seed_manager('cmp003', '无代表作甲', cid)
    _seed_manager('cmp004', '无代表作乙', cid)
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp003,cmp004')
    row = data['overlaps'][0]
    assert row['available'] is False
    assert row['reason']


# ── 风格漂移 ────────────────────────────────────────────────────


def test_style_drift_reports_switch_and_orders_ascending():
    _two_managers()
    _seed_style('6C0001', date(2026, 8, 31), '大盘成长')
    _seed_style('6C0001', date(2026, 9, 30), '大盘成长')
    _seed_style('6C0001', date(2026, 10, 31), '小盘价值')

    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')

    drift = data['managers'][0]['style_drift']
    assert drift['available'] is True
    assert drift['point_count'] == 3
    assert drift['first_dominant'] == '大盘成长'
    assert drift['latest_dominant'] == '小盘价值'
    assert drift['switch_count'] == 1
    assert drift['switched'] is True
    assert [p['stat_date'] for p in drift['series']] == sorted(p['stat_date'] for p in drift['series'])


def test_style_drift_unavailable_without_series():
    _two_managers()
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')
    drift = data['managers'][0]['style_drift']
    assert drift['available'] is False
    assert drift['reason']
    assert drift['series'] == []


def test_style_drift_not_switched_when_dominant_stable():
    _two_managers()
    _seed_style('6C0001', date(2026, 8, 31), '大盘成长')
    _seed_style('6C0001', date(2026, 9, 30), '大盘成长')
    with closing(market_session_factory()()) as db:
        data = build_manager_compare(db, 'cmp001,cmp002')
    drift = data['managers'][0]['style_drift']
    assert drift['switch_count'] == 0
    assert drift['switched'] is False


# ── 端点契约 ────────────────────────────────────────────────────


def test_endpoint_missing_param_returns_422(client):
    resp = client.get('/api/products/manager-compare/')
    assert resp.status_code == 422


def test_endpoint_too_few_returns_400(client):
    resp = client.get('/api/products/manager-compare/', query_string={'mgr_codes': 'onlyone'})
    assert resp.status_code == 400


def test_endpoint_unknown_manager_returns_404(client):
    _two_managers()
    resp = client.get('/api/products/manager-compare/', query_string={'mgr_codes': 'cmp001,no_such_mgr'})
    assert resp.status_code == 404


def test_endpoint_ok_returns_managers_and_overlaps(client):
    _two_managers()
    _seed_holding('6C0001', '000001', 8.0, 1, basis='top10')
    _seed_holding('6C0002', '000001', 5.0, 1, basis='top10')
    resp = client.get('/api/products/manager-compare/', query_string={'mgr_codes': 'MGR_CMP001,cmp002'})
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert len(data['managers']) == 2
    assert data['overlaps'][0]['available'] is True
