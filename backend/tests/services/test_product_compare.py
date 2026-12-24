# -*- coding: utf-8 -*-
"""产品对比统一组装器（#1969 · PR #1971 信封）。

钉住的都是「写错了不报错、只会显示成另一个结论」的几件事：

1. 人数闸门（2–5 / 经理 2–4）与品类校验 → ``ValueError``（视图 400），**不静默截断**；
2. 逐项「优 / 接近」（``verdicts_for``）：按方向判、相对差 < 5% 标 close，
   **全部值都接近时全标 close**（没有赢家不硬造），缺数不参与 → 绝不给总分；
3. 块级降级：单块取数失败只让这一块给 ``reason``，其它块与列照常输出；
4. 内容契约：三品类信封形状一致（``columns`` / ``basis`` / ``blocks[]`` / ``caveats``），
   ``limits`` 与后端闸门同一数字，``disclaimer`` 固定；
5. 404：任一标的不存在 → ``LookupError``（不是空列也不是 200）。
"""

from __future__ import annotations

from contextlib import closing
from datetime import date

import pytest

from app.core.db_factory import market_session_factory
from app.services.compare import build_product_compare, check_gate, normalize_range, parse_symbols
from app.services.compare.common import CLOSE_RATIO, LIMITS, downsample, verdicts_for

BASE = date(2026, 12, 23)


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """用例一律不联网：关掉按需回补，指数取数两路都返回空（走降级分支）。"""
    monkeypatch.setenv('FUND_NAV_ON_DEMAND_ENABLED', '0')
    monkeypatch.setattr('app.services.index_local_daily.fetch_daily_series', lambda *_a, **_kw: ([], None))
    monkeypatch.setattr('app.services.adapters.index_weights.fetch_weights_cni', lambda *_a, **_kw: None)
    monkeypatch.setattr(
        'app.services.index_valuation_lookup.latest_official_valuation', lambda *_a, **_kw: (None, None, None)
    )
    monkeypatch.setattr('app.services.index_valuation_lookup.latest_wind_valuation', lambda *_a, **_kw: None)
    monkeypatch.setattr('app.services.index_valuation_lookup._baseline_percentile', lambda *_a, **_kw: (None, None))
    monkeypatch.setattr('app.services.index_valuation_lookup.latest_wind_profile', lambda *_a, **_kw: None)


# ── 入参归一与闸门 ─────────────────────────────────────────────────────


def test_parse_symbols_dedupes_and_keeps_order():
    assert parse_symbols(['021179, 017960', '021179', '']) == ['021179', '017960']


def test_gate_boundaries_per_kind():
    assert LIMITS == {'fund': (2, 5), 'index': (2, 5), 'manager': (2, 4)}
    for kind, (low, high) in LIMITS.items():
        with pytest.raises(ValueError):
            check_gate(kind, [f'c{i}' for i in range(low - 1)])
        with pytest.raises(ValueError):
            check_gate(kind, [f'c{i}' for i in range(high + 1)])
        check_gate(kind, [f'c{i}' for i in range(low)])
        check_gate(kind, [f'c{i}' for i in range(high)])


def test_unknown_kind_rejected():
    with closing(market_session_factory()()) as db:
        with pytest.raises(ValueError):
            build_product_compare(db, 'stock', ['a', 'b'])


def test_normalize_range_falls_back_to_1y():
    assert normalize_range('3m') == '3M'
    assert normalize_range('ALL') == 'ALL'
    assert normalize_range('bogus') == '1Y'
    assert normalize_range(None) == '1Y'


# ── 逐项「优 / 接近」 ──────────────────────────────────────────────────


def test_close_ratio_is_five_percent():
    assert CLOSE_RATIO == 0.05


def test_verdicts_follow_direction_not_magnitude():
    higher = verdicts_for([1.0, 0.5, 0.97], 'higher')
    assert higher == ['best', None, 'close']
    lower = verdicts_for([18.0, 20.0, 18.6], 'lower')
    assert lower == ['best', None, 'close']


def test_verdicts_all_close_when_no_real_winner():
    # 全部落在 5% 相对差内 → 全标 close，不硬选边
    assert verdicts_for([100.0, 98.0, 101.0], 'higher') == ['close', 'close', 'close']


def test_verdicts_skip_missing_and_unknown_direction():
    # 有效值只有 1.95 与 2.0（都算「接近」）→ 全 close，缺数位保持 None
    assert verdicts_for([1.95, None, 2.0], 'higher') == ['close', None, 'close']
    assert verdicts_for([1.0, 2.0], None) == [None, None]
    assert verdicts_for([1.0, None], 'higher') == [None, None]


def test_verdicts_negative_drawdown_higher_is_better():
    # 回撤存负数：「−8 优于 −25」⇒ 方向 higher 时 −8 是 best
    assert verdicts_for([-25.0, -8.0], 'higher') == [None, 'best']


# ── 种子数据 ───────────────────────────────────────────────────────────


def _seed_fund(code, name):
    from app.domains.funds.models import Fund

    with closing(market_session_factory()()) as db:
        row = db.query(Fund).filter(Fund.fund_code == code).first()
        if row is None:
            db.add(Fund(fund_code=code, name=name))
            db.commit()


def _seed_index(code, name):
    from app.domains.indices.models import IndexCatalog

    with closing(market_session_factory()()) as db:
        row = db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first()
        if row is None:
            db.add(IndexCatalog(index_code=code, name=name, exchange='SH', source='test'))
            db.commit()


def _seed_manager(code, name):
    from app.domains.funds.models import Manager

    with closing(market_session_factory()()) as db:
        row = db.query(Manager).filter(Manager.mgr_code == code).first()
        if row is None:
            db.add(Manager(mgr_code=code, name=name))
            db.commit()


# ── 信封形状与降级 ─────────────────────────────────────────────────────


def _assert_envelope(data, kind):
    assert data['kind'] == kind
    assert data['limits'] == {'min': LIMITS[kind][0], 'max': LIMITS[kind][1], 'type': kind}
    assert data['disclaimer']
    assert data['columns']
    assert data['basis'] in ('absolute', 'percentile')
    assert isinstance(data['blocks'], list) and data['blocks']
    assert isinstance(data['caveats'], list) and data['caveats']
    for block in data['blocks']:
        assert block['key'] and block['title']
        assert block['layout'] in ('table', 'matrix')


def test_fund_envelope_shape():
    _seed_fund('900101', '对比甲')
    _seed_fund('900102', '对比乙')
    with closing(market_session_factory()()) as db:
        data = build_product_compare(db, 'fund', ['900101,900102'])
    _assert_envelope(data, 'fund')
    assert [c['key'] for c in data['columns']] == ['900101', '900102']
    keys = {b['key'] for b in data['blocks']}
    assert {'returns', 'risk', 'fee', 'profile', 'overlap'} <= keys


def test_index_envelope_shape():
    _seed_index('900201', '对比指数甲')
    _seed_index('900202', '对比指数乙')
    with closing(market_session_factory()()) as db:
        data = build_product_compare(db, 'index', ['900201', '900202'])
    _assert_envelope(data, 'index')
    assert {b['key'] for b in data['blocks']} >= {'returns', 'risk', 'valuation', 'constituent', 'overlap'}


def test_manager_envelope_shape():
    _seed_manager('mgr900301', '对比经理甲')
    _seed_manager('mgr900302', '对比经理乙')
    with closing(market_session_factory()()) as db:
        data = build_product_compare(db, 'manager', ['mgr900301', 'mgr900302'])
    _assert_envelope(data, 'manager')
    assert [c['key'] for c in data['columns']] == ['mgr900301', 'mgr900302']


def test_missing_symbol_raises_lookup_error():
    with closing(market_session_factory()()) as db:
        with pytest.raises(LookupError):
            build_product_compare(db, 'fund', ['900101', 'no_such_fund'])
        with pytest.raises(LookupError):
            build_product_compare(db, 'index', ['no_such_index', 'no_such_index2'])
        with pytest.raises(LookupError):
            build_product_compare(db, 'manager', ['no_mgr_a', 'no_mgr_b'])


def test_block_level_degradation_keeps_other_blocks(monkeypatch):
    """单块取数炸掉 → 该块给 reason、降到空行；其它块照常出数据。"""
    _seed_fund('900111', '降级甲')
    _seed_fund('900112', '降级乙')
    from app.services.compare import funds as funds_mod

    def boom(*_args, **_kwargs):
        raise RuntimeError('boom')

    monkeypatch.setattr(funds_mod, 'fee_block', boom)
    with closing(market_session_factory()()) as db:
        data = build_product_compare(db, 'fund', ['900111,900112'])
    fee = next(b for b in data['blocks'] if b['key'] == 'fee')
    assert fee['reason'] and fee['rows'] == []
    # 其它块不受影响
    assert next(b for b in data['blocks'] if b['key'] == 'risk')['key'] == 'risk'


def test_downsample_keeps_endpoints_and_caps_length():
    points = [[f'2026-01-{i:02d}', float(i)] for i in range(1, 501)]
    picked = downsample(points, cap=10)
    assert len(picked) == 10
    assert picked[0] == points[0] and picked[-1] == points[-1]
    assert downsample(points[:5], cap=10) == points[:5]


def test_no_total_score_or_winner_count_in_payload():
    """合规边界 D112：信封里不得出现总分 / 胜出项数 / 排序这类字段。"""
    _seed_fund('900121', '合规甲')
    _seed_fund('900122', '合规乙')
    with closing(market_session_factory()()) as db:
        data = build_product_compare(db, 'fund', ['900121,900122'])
    banned = {'total_score', 'score', 'winner', 'wins', 'rank', 'ranking', 'best_index'}
    flat = set(data) | {k for b in data['blocks'] for k in b}
    assert not (banned & flat)


def test_verdict_present_and_length_matches_values():
    _seed_fund('900131', '标记甲')
    _seed_fund('900132', '标记乙')
    with closing(market_session_factory()()) as db:
        data = build_product_compare(db, 'fund', ['900131,900132'])
    for block in data['blocks']:
        for row in block.get('rows') or []:
            assert len(row['verdict']) == len(row['values']), block['key']


def test_manager_limits_are_four():
    """经理上限 4（与既有 manager_compare 契约一致），第 5 位进 400。"""
    for i in range(5):
        _seed_manager(f'mgr9004{i}', f'上限经理{i}')
    with closing(market_session_factory()()) as db:
        with pytest.raises(ValueError):
            build_product_compare(db, 'manager', [f'mgr9004{i}' for i in range(5)])
        build_product_compare(db, 'manager', [f'mgr9004{i}' for i in range(4)])
