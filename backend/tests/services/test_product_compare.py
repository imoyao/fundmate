# -*- coding: utf-8 -*-
"""统一产品对比服务的契约测试（#1969）。

钉住的是「写错了不会报错、只会显示成另一个结论」的几件事：

1. 人数闸门：基金/指数 2–5、经理 2–4，越界抛 ``ValueError``（不静默截断）；
2. 品类闸门：非法 ``type`` / 非法 ``range`` 抛 ``ValueError``；符号查无此码抛 ``LookupError``；
3. ``verdict`` 只按指标方向逐项判（波动率越小越好），**不出现**总分 / 胜出项数 / 排序；
4. 跨基金类型 → ``basis='percentile'``，此时按同类分位判优、绝对值仅作参考（拿绝对值跨类比是假结论）；
5. 块级降级：某块组装炸了只让该块空，整页照常返回；
6. 「我的持有」块只在有家庭作用域且算得出 XIRR 时出现。
"""

from __future__ import annotations

import datetime as dt
from contextlib import closing

import pytest

from app.core.db_factory import market_session_factory
from app.domains.funds.models import Fund, FundType
from app.domains.indices.models import IndexCatalog
from app.services.manager import manager_compare as mc
from app.services.product import product_compare as pc


@pytest.fixture
def market():
    """market 域会话（与种子同一库；db 夹具绑的是另一套 engine，两者不互通）。"""
    with closing(market_session_factory()()) as session:
        yield session


def _seed_fund(code: str, name: str, type_id: int | None = None):
    with closing(market_session_factory()()) as db:
        if db.query(Fund).filter(Fund.fund_code == code).first() is None:
            db.add(Fund(fund_code=code, name=name, fund_type_id=type_id))
            db.commit()


def _seed_type(name: str) -> int:
    with closing(market_session_factory()()) as db:
        row = db.query(FundType).filter(FundType.name == name).first()
        if row is None:
            row = FundType(name=name)
            db.add(row)
            db.commit()
        return row.id


def _seed_index(code: str, name: str):
    with closing(market_session_factory()()) as db:
        if db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first() is None:
            db.add(IndexCatalog(index_code=code, name=name, source='csindex'))
            db.commit()


# ── 入参闸门 ───────────────────────────────────────────────────────────


def test_limits_are_five_for_fund_and_index_four_for_manager():
    assert pc.LIMITS['fund'] == (2, 5)
    assert pc.LIMITS['index'] == (2, 5)
    assert pc.LIMITS['manager'] == (2, 4)


def test_too_few_symbols_raises_value_error(market):
    with pytest.raises(ValueError):
        pc.build_compare(market, 'fund', '000001')


def test_too_many_symbols_raises_value_error(market):
    codes = ','.join(f'00000{i}' for i in range(6))
    with pytest.raises(ValueError):
        pc.build_compare(market, 'fund', codes)


def test_unknown_kind_and_range_raise_value_error(market):
    with pytest.raises(ValueError):
        pc.build_compare(market, 'stock', '000001,000002')
    with pytest.raises(ValueError):
        pc.build_compare(market, 'fund', '000001,000002', range_key='10Y')


def test_missing_symbol_raises_lookup_error(market):
    _seed_fund('110001', '甲基金')
    with pytest.raises(LookupError):
        pc.build_compare(market, 'fund', '110001,999999')


def test_duplicate_symbols_are_deduped(market):
    _seed_fund('110002', '乙基金')
    _seed_fund('110003', '丙基金')
    data = pc.build_compare(market, 'fund', '110002, 110002 ,110003')
    assert [c['key'] for c in data['columns']] == ['110002', '110003']


# ── verdict：逐项、按方向、不汇总 ──────────────────────────────────────


def test_verdict_follows_direction_and_finds_close():
    # 夏普越大越好：1.00 / 0.99 差 1% → close；0.40 明显落后
    higher = pc._verdicts([1.00, 0.99, 0.40], 'higher')
    assert higher == ['best', 'close', None]
    # 波动率越小越好：12 最优；13 与 12 差 1.1%（相对本行最大 30）→ close；30 明显落后
    lower = pc._verdicts([12.0, 13.0, 30.0], 'lower')
    assert lower == ['best', 'close', None]


def test_verdict_is_empty_when_less_than_two_values_or_no_direction():
    assert pc._verdicts([None, 1.0], 'higher') == [None, None]
    assert pc._verdicts([1.0, 2.0], None) == [None, None]


def test_verdict_ties_are_close_not_best():
    assert pc._verdicts([2.0, 2.0], 'higher') == ['close', 'close']


def test_no_total_score_or_winner_count_fields(market):
    _seed_fund('110004', '丁基金')
    _seed_fund('110005', '戊基金')
    data = pc.build_compare(market, 'fund', '110004,110005')
    flat = repr(data)
    for banned in ('total_score', 'winner', 'winner_count', 'rank'):
        assert banned not in flat
    for block in data['blocks']:
        for row in block.get('rows', []) or []:
            assert set(row['verdict']) <= {'best', 'close', None}


# ── 口径与块级降级 ──────────────────────────────────────────────────────


def test_cross_type_fund_compare_downgrades_to_percentile(market):
    type_a = _seed_type('契约测试股票型')
    type_b = _seed_type('契约测试债券型')
    _seed_fund('110006', '股票基金', type_a)
    _seed_fund('110007', '债券基金', type_b)
    data = pc.build_compare(market, 'fund', '110006,110007')
    assert data['basis'] == 'percentile'
    risk = next(b for b in data['blocks'] if b['key'] == 'risk')
    for row in risk['rows']:
        assert row['verdict'] == [None, None]
    assert any('同一类型' in c or '同类型' in c for c in data['caveats'])


def test_same_type_fund_compare_keeps_absolute(market):
    type_id = _seed_type('契约测试混合型')
    _seed_fund('110008', '混合一', type_id)
    _seed_fund('110009', '混合二', type_id)
    data = pc.build_compare(market, 'fund', '110008,110009')
    assert data['basis'] == 'absolute'


def test_block_failure_only_degrades_that_block(market, monkeypatch):
    _seed_fund('110010', '降级一')
    _seed_fund('110011', '降级二')

    def boom(*_a, **_k):
        raise RuntimeError('boom')

    monkeypatch.setattr(pc, '_fund_returns_block', boom)
    data = pc.build_compare(market, 'fund', '110010,110011')
    keys = {b['key'] for b in data['blocks']}
    assert 'returns' not in keys
    assert {'risk', 'profile'} <= keys


def test_mine_block_absent_without_family_or_holdings(market):
    _seed_fund('110012', '无持有')
    _seed_fund('110013', '无持有二')
    data = pc.build_compare(market, 'fund', '110012,110013')
    assert all(b['key'] != 'mine' for b in data['blocks'])


def test_index_compare_returns_three_blocks(market, monkeypatch):
    _seed_index('000300', '沪深300')
    _seed_index('000905', '中证500')
    monkeypatch.setattr(
        pc, '_index_returns_block', lambda db_, codes: pc._block('returns', '区间收益', 'table', rows=[])
    )
    monkeypatch.setattr(
        pc, '_index_valuation_block', lambda db_, codes: pc._block('valuation', '估值', 'table', rows=[])
    )
    monkeypatch.setattr(pc, '_index_weights_block', lambda db_, codes: pc._block('weights', '成分', 'table', rows=[]))
    monkeypatch.setattr(pc, '_index_trend', lambda db_, codes, rk: {'range': rk, 'series': []})
    data = pc.build_compare(market, 'index', '000300,000905')
    assert data['kind'] == 'index'
    assert [c['key'] for c in data['columns']] == ['000300', '000905']
    assert [b['key'] for b in data['blocks']] == ['returns', 'valuation', 'weights']
    assert data['limits'] == {'min': 2, 'max': 5, 'type': 'index'}


def test_normalized_points_start_at_hundred():
    points = pc._normalized_points({'dates': ['2026-01-02', '2026-01-03'], 'values': [2.0, 3.0]})
    assert points[0][1] == 100.0
    assert points[1][1] == 150.0
    assert pc._normalized_points({'dates': [], 'values': []}) == []


def test_envelope_always_carries_limits_disclaimer_caveats(market):
    _seed_fund('110014', '信封一')
    _seed_fund('110015', '信封二')
    data = pc.build_compare(market, 'fund', '110014,110015')
    assert data['kind'] == 'fund'
    assert data['limits'] == {'min': 2, 'max': 5, 'type': 'fund'}
    assert data['disclaimer'] == pc.DISCLAIMER
    assert data['caveats']
    assert isinstance(data['sources'], list) and data['sources']
    assert set(data) >= {'kind', 'range', 'limits', 'basis', 'columns', 'trend', 'blocks', 'caveats'}


def _fake_manager_compare(db_, raw):
    return {
        'managers': [
            {
                'mgr_code': 'aaa111',
                'name': '张甲',
                'company': '易方达基金',
                'fund_count': 3,
                'scale_display': {'text': '100.00 亿'},
                'tenure_display': {'text': '8.5 年'},
                'representative': {'fund_name': '甲代表作', 'fund_code': '110010'},
                'best_return_display': {'text': '+120.00%'},
                'peer_percentiles': {'sharpe': 88.0, 'annual_return': 70.0},
                'style_labels': [{'label': '大盘成长'}],
                'style_drift': {
                    'available': True,
                    'first_dominant': '大盘成长',
                    'latest_dominant': '大盘价值',
                    'switch_count': 2,
                },
                'risk': {'metrics': {'sharpe': 1.5, 'annual_volatility': 20.0}},
            },
            {
                'mgr_code': 'bbb222',
                'name': '李乙',
                'company': '嘉实基金',
                'fund_count': 2,
                'scale_display': {'text': '60.00 亿'},
                'tenure_display': {'text': '5.0 年'},
                'representative': {'fund_name': '乙代表作', 'fund_code': '110011'},
                'best_return_display': {'text': '+60.00%'},
                'peer_percentiles': {'sharpe': 40.0, 'annual_return': 20.0},
                'style_labels': [{'label': '中小盘成长'}],
                'style_drift': {'available': False},
                'risk': {'metrics': {'sharpe': 1.2, 'annual_volatility': 25.0}},
            },
        ],
        'overlaps': [
            {'mgr_code_a': 'aaa111', 'mgr_code_b': 'bbb222', 'available': True, 'weighted_overlap': 12.5},
        ],
        'same_type': True,
        'comparison_basis': 'absolute',
        'metric_directions': {'sharpe': True, 'annual_volatility': False},
        'caveats': ['示例口径'],
        'source': 'test',
        'disclaimer': '客观参考，非投资建议',
    }


def test_manager_compare_assembles_four_blocks(market, monkeypatch):
    monkeypatch.setattr(mc, 'build_manager_compare', _fake_manager_compare)
    data = pc.build_compare(market, 'manager', 'aaa111,bbb222')
    assert data['kind'] == 'manager'
    assert data['limits'] == {'min': 2, 'max': 4, 'type': 'manager'}
    assert [c['key'] for c in data['columns']] == ['aaa111', 'bbb222']
    assert [b['key'] for b in data['blocks']] == ['identity', 'risk', 'percentiles', 'style', 'overlap']
    # 内部 mgr_code 不作为可见代码下发（§10.4），公司走 type_label
    assert all(c['code'] is None for c in data['columns'])
    assert [c['type_label'] for c in data['columns']] == ['易方达基金', '嘉实基金']
    assert data['columns'][0]['representative_name'] == '甲代表作'
    overlap = next(b for b in data['blocks'] if b['key'] == 'overlap')
    assert overlap['layout'] == 'matrix'
    assert overlap['cells'][0][1] == 12.5 and overlap['cells'][1][0] == 12.5
    assert overlap['cells'][0][0] is None
    risk = next(b for b in data['blocks'] if b['key'] == 'risk')
    sharpe = next(r for r in risk['rows'] if r['key'] == 'sharpe')
    assert sharpe['direction'] == 'higher'
    vol = next(r for r in risk['rows'] if r['key'] == 'annual_volatility')
    assert vol['direction'] == 'lower'


def test_manager_company_missing_is_none(market, monkeypatch):
    """公司缺失时 type_label 下发 None，不兜底「基金经理」（与页标题同义，槽位会渲染成废话）。"""
    data = _fake_manager_compare(market, ['aaa111', 'bbb222'])
    data['managers'][0]['company'] = None
    monkeypatch.setattr(mc, 'build_manager_compare', lambda *a, **k: data)
    out = pc.build_compare(market, 'manager', 'aaa111,bbb222')
    assert [c['type_label'] for c in out['columns']] == [None, '嘉实基金']


def test_all_range_is_kept_as_all(market):
    """前端「全部」档传 ``ALL``：原样下发，不再偷偷映射成 5Y（否则名不副实）。"""
    _seed_fund('110016', '窗口甲')
    _seed_fund('110017', '窗口乙')
    data = pc.build_compare(market, 'fund', '110016,110017', range_key='ALL')
    assert data['range'] == 'ALL'
    assert data['trend']['range'] == 'ALL'


def test_column_keys_echo_input_tokens(market):
    """列 key 必须回传入参原样（篮子存的就是它，移除要命中同一格）。"""
    _seed_fund('110018', '令牌甲')
    _seed_fund('110019', '令牌乙')
    data = pc.build_compare(market, 'fund', '110018, 110019')
    assert [c['key'] for c in data['columns']] == ['110018', '110019']
    assert all(c['asset_type'] == 'fund' for c in data['columns'])
    # 内部判定用字段不下发给前端
    assert all('fund_type_id' not in c for c in data['columns'])


def test_index_column_key_echoes_prefixed_input(market):
    _seed_index('000905', '中证500')
    _seed_index('000852', '中证1000')
    data = pc.build_compare(market, 'index', 'SH000905,000852')
    assert [c['key'] for c in data['columns']] == ['SH000905', '000852']
    assert [c['code'] for c in data['columns']] == ['000905', '000852']


def test_manager_column_key_echoes_prefixed_token(market, monkeypatch):
    """前端传 `MGR_xxx`（产品详情页 symbol 形态）：列 key 回传原 token，移除才对得上篮子。"""
    monkeypatch.setattr(mc, 'build_manager_compare', _fake_manager_compare)
    data = pc.build_compare(market, 'manager', 'MGR_AAA111,mgr_bbb222')
    assert [c['key'] for c in data['columns']] == ['MGR_AAA111', 'mgr_bbb222']
    # 内部 ID 不对用户展示（§10.4）
    assert all(c['code'] is None for c in data['columns'])


def test_fund_holdings_block_lists_top10_rows(db, monkeypatch):
    """前十大重仓并排：一行一个名次、缺名次给「—」、行内 verdict 恒 null（事实行）。"""
    monkeypatch.setattr(
        pc,
        '_fund_safe',
        lambda fn, *a, **k: (
            {
                'holdings': {
                    'rows': [
                        {'stock_name': '茅台', 'stock_code': '600519', 'ratio': 9.5},
                        {'stock_name': '五粮液', 'stock_code': '000858', 'ratio': 7.2},
                    ]
                }
            }
            if getattr(fn, '__name__', '') == 'build_fund_holdings_detail'
            else None
        ),
    )
    monkeypatch.setattr(pc, '_fund_equity_position', lambda db_, code: None)
    block = pc._fund_holdings_block(db, ['110020', '110021'])
    rows = {r['key']: r for r in block['rows']}
    assert rows['holding_1']['values'] == ['茅台 9.50%', '茅台 9.50%']
    assert rows['holding_10']['values'] == ['—', '—']
    assert rows['holding_1']['verdict'] == [None, None]


def test_index_weights_block_lists_top10_rows(db, monkeypatch):
    monkeypatch.setattr(
        pc,
        '_fund_safe',
        lambda fn, *a, **k: {
            'top10_weight': 55.0,
            'constituent_count': 300,
            'top10': [{'name': '茅台', 'weight': 5.5}],
        },
    )
    block = pc._index_weights_block(db, ['000300', '000905'])
    rows = {r['key']: r for r in block['rows']}
    assert rows['weight_1']['values'] == ['茅台 5.50%', '茅台 5.50%']
    assert rows['weight_2']['values'] == ['—', '—']


# ── 前后端契约对齐（#1969 联调补齐）───────────────────────────────────────


def test_trend_envelope_carries_available_and_reason(market):
    _seed_fund('110030', '走势甲')
    _seed_fund('110031', '走势乙')
    data = pc.build_compare(market, 'fund', '110030,110031')
    trend = data['trend']
    assert trend['range'] == '1Y'
    assert trend['available'] is False
    assert trend['series'] == []
    assert trend['reason']


def test_every_block_carries_caveats_list(market, monkeypatch):
    _seed_fund('110032', '口径甲')
    _seed_fund('110033', '口径乙')
    data = pc.build_compare(market, 'fund', '110032,110033')
    assert data['blocks']
    assert all(isinstance(b.get('caveats'), list) for b in data['blocks'])


def test_cross_type_uses_peer_percentiles_and_suppresses_absolute_verdict(market, monkeypatch):
    type_a = _seed_type('契约测试股票型B')
    type_b = _seed_type('契约测试债券型B')
    _seed_fund('110034', '股票基金B', type_a)
    _seed_fund('110035', '债券基金B', type_b)

    from app.services.fund import fund_risk_ranking as frr

    monkeypatch.setattr(
        frr,
        'peer_percentiles_for',
        lambda db_, codes: {
            '110034': {'sharpe': 88.0, 'annual_volatility': 60.0},
            '110035': {'sharpe': 40.0, 'annual_volatility': 20.0},
        },
    )

    def fake_perf(db_, code):
        return {
            'as_of': '2026-12-24',
            'intervals': [{'key': '1y', 'label': '近1年', 'value': 20.0 if code == '110034' else 5.0}],
            'benchmark': {},
        }

    monkeypatch.setattr(pc, '_fund_perf', fake_perf)
    data = pc.build_compare(market, 'fund', '110034,110035')
    assert data['basis'] == 'percentile'

    risk = next(b for b in data['blocks'] if b['key'] == 'risk')
    assert risk['title'] == '风险与同类分位'
    sharpe = next(r for r in risk['rows'] if r['key'] == 'sharpe')
    assert sharpe['values'] == [88.0, 40.0]
    assert sharpe['verdict'] == ['best', None]
    assert sharpe['direction'] == 'higher'
    assert risk['caveats']

    returns = next(b for b in data['blocks'] if b['key'] == 'returns')
    row = returns['rows'][0]
    assert row['values'] == [20.0, 5.0]
    assert row['verdict'] == [None, None]


def test_manager_trend_reports_unavailable_with_reason(market, monkeypatch):
    monkeypatch.setattr(mc, 'build_manager_compare', _fake_manager_compare)
    data = pc.build_compare(market, 'manager', 'aaa111,bbb222')
    trend = data['trend']
    assert trend['available'] is False
    assert trend['series'] == []
    assert trend['reason']
    assert trend['proxy'] == 'representative'


def test_manager_identity_links_and_best_return(market, monkeypatch):
    """代表作要能点进基金详情（links 与 values 同序），并补「最佳回报」行。"""
    monkeypatch.setattr(mc, 'build_manager_compare', _fake_manager_compare)
    data = pc.build_compare(market, 'manager', 'aaa111,bbb222')
    identity = next(b for b in data['blocks'] if b['key'] == 'identity')
    rows = {r['key']: r for r in identity['rows']}
    assert rows['best_return']['values'] == ['+120.00%', '+60.00%']
    rep = rows['representative']
    assert rep['values'] == ['甲代表作', '乙代表作']
    assert rep['links'][0] == {'asset_type': 'fund', 'symbol': '110010'}
    assert rep['links'][1] == {'asset_type': 'fund', 'symbol': '110011'}


def test_manager_percentiles_block_uses_peer_percentiles(market, monkeypatch):
    """同类分位块：取代表作的 peer_percentiles，越大越好（跨类型也可用）。"""
    monkeypatch.setattr(mc, 'build_manager_compare', _fake_manager_compare)
    data = pc.build_compare(market, 'manager', 'aaa111,bbb222')
    block = next(b for b in data['blocks'] if b['key'] == 'percentiles')
    rows = {r['key']: r for r in block['rows']}
    assert rows['sharpe']['values'] == [88.0, 40.0]
    assert rows['sharpe']['verdict'] == ['best', None]
    assert rows['sharpe']['direction'] == 'higher'
    # 没有分位的指标给 None（前端「—」），不补 0
    assert rows['calmar']['values'] == [None, None]


def test_manager_trend_uses_representative_fund_as_proxy(market, monkeypatch):
    """经理走势用代表作基金净值代理，series key 仍是经理 token（移除要命中）。"""
    from app.services.product import product_compare_trend

    monkeypatch.setattr(mc, 'build_manager_compare', _fake_manager_compare)
    monkeypatch.setattr(
        product_compare_trend,
        'points_for',
        lambda db_, symbol, asset_type, range_key: [['2026-01-02', 100.0], ['2026-06-30', 112.0]],
    )
    data = pc.build_compare(market, 'manager', 'MGR_AAA111,bbb222')
    trend = data['trend']
    assert trend['available'] is True
    assert trend['proxy'] == 'representative'
    assert [s['key'] for s in trend['series']] == ['MGR_AAA111', 'bbb222']
    assert any('代表作' in c and '代理' in c for c in data['caveats'])


def test_all_range_uses_online_series_for_fund(market, monkeypatch):
    """「全部」区间：本地盖不住时在线补全（不落库），并把 ALL 原样带进 trend。"""
    from app.services.product import product_compare_trend

    _seed_fund('110040', '全史甲')
    _seed_fund('110041', '全史乙')
    monkeypatch.setattr(product_compare_trend, '_online_allowed', lambda: True)

    def fake_online(code: str):
        return [(dt.date(2005, 1, 4), 1.0), (dt.date(2026, 6, 30), 2.5)]

    monkeypatch.setattr(product_compare_trend, '_online_fund_series', fake_online)
    data = pc.build_compare(market, 'fund', '110040,110041', range_key='ALL')
    assert data['range'] == 'ALL'
    assert data['trend']['available'] is True
    first = data['trend']['series'][0]['points']
    assert first[0] == ['2005-01-04', 100.0]
    assert first[-1][1] == 250.0


def test_all_range_degrades_to_local_when_online_fails(market, monkeypatch):
    """在线取数失败：降级为本地可用段；本地也没有就诚实空态，不报 500。"""
    from app.services.product import product_compare_trend

    _seed_fund('110042', '降级甲')
    _seed_fund('110043', '降级乙')
    monkeypatch.setattr(product_compare_trend, '_online_allowed', lambda: True)
    monkeypatch.setattr(product_compare_trend, '_online_fund_series', lambda code: [])
    data = pc.build_compare(market, 'fund', '110042,110043', range_key='ALL')
    assert data['trend']['available'] is False
    assert data['trend']['reason']


# ── 2026-12-25 体验复盘：分位表头、单元格内链、走势增量 ─────────────────────


def test_percentile_risk_marks_compare_on_and_keeps_absolute_reference(market, monkeypatch):
    """分位态：被比较/判优的是同类分位，绝对值仅做「实际 …」参考行。"""
    type_a = _seed_type('契约测试股票型C')
    type_b = _seed_type('契约测试混合型C')
    _seed_fund('110050', '股票基金C', type_a)
    _seed_fund('110051', '混合基金C', type_b)

    from app.services.fund import fund_risk_ranking as frr

    monkeypatch.setattr(
        frr,
        'peer_percentiles_for',
        lambda db_, codes: {
            '110050': {'current_drawdown': 61.3, 'sharpe': 71.0},
            '110051': {'current_drawdown': 31.5, 'sharpe': 56.2},
        },
    )
    monkeypatch.setattr(
        pc,
        '_fund_snapshots',
        lambda db_, codes: [
            {'metrics': {'current_drawdown': -18.4, 'sharpe': 1.23}},
            {'metrics': {'current_drawdown': -12.0, 'sharpe': 0.98}},
        ],
    )
    data = pc.build_compare(market, 'fund', '110050,110051')
    risk = next(b for b in data['blocks'] if b['key'] == 'risk')
    assert risk['compare_on'] == 'percentile'
    drawdown = next(r for r in risk['rows'] if r['key'] == 'current_drawdown')
    assert drawdown['values'] == [61.3, 31.5]
    assert drawdown['verdict'] == ['best', None]
    assert drawdown['reference_values'] == ['-18.40%', '-12.00%']
    assert any('同类分位' in c and '实际' in c for c in risk['caveats'])


def test_holdings_cell_parts_carry_stock_link_and_ratio(db, monkeypatch):
    """持仓单元格：股票名在上、占比在下，裸码链接交前端 stockDetailRoute。"""
    monkeypatch.setattr(
        pc,
        '_fund_safe',
        lambda fn, *a, **k: (
            {
                'holdings': {
                    'rows': [
                        {'stock_name': '茅台', 'stock_code': '600519', 'ratio': 9.5},
                        {'stock_name': '腾讯', 'stock_code': '00700', 'ratio': 5.1},
                    ]
                }
            }
            if getattr(fn, '__name__', '') == 'build_fund_holdings_detail'
            else None
        ),
    )
    monkeypatch.setattr(pc, '_fund_equity_position', lambda db_, code: None)
    block = pc._fund_holdings_block(db, ['110020', '110021'])
    row = next(r for r in block['rows'] if r['key'] == 'holding_1')
    assert row['cell_parts'] == [
        {'label': '茅台', 'sub': '9.50%', 'link': {'asset_type': 'stock', 'symbol': '600519'}},
        {'label': '茅台', 'sub': '9.50%', 'link': {'asset_type': 'stock', 'symbol': '600519'}},
    ]
    assert next(r for r in block['rows'] if r['key'] == 'holding_10')['cell_parts'] == [None, None]


def test_profile_managers_cell_parts_carry_mgr_symbol(db, monkeypatch):
    """现任经理：每位经理一个 MGR_ 命名空间内链，跳转经理详情页。"""
    monkeypatch.setattr(
        pc,
        '_fund_safe',
        lambda fn, *a, **k: (
            {
                'managers': [
                    {'name': '张三', 'mgr_code': '98ce0328fff1'},
                    {'name': '李四', 'mgr_code': 'ab12cd34ef56'},
                ]
            }
            if getattr(fn, '__name__', '') == 'build_fund_profile'
            else None
        ),
    )
    block = pc._fund_profile_block(db, ['110020', '110021'])
    row = next(r for r in block['rows'] if r['key'] == 'managers')
    assert row['values'] == ['张三 / 李四', '张三 / 李四']
    assert row['cell_parts'][0]['items'] == [
        {'label': '张三', 'link': {'asset_type': 'manager', 'symbol': 'MGR_98ce0328fff1'}},
        {'label': '李四', 'link': {'asset_type': 'manager', 'symbol': 'MGR_ab12cd34ef56'}},
    ]


def test_build_compare_trend_matches_full_trend_and_validates_args(market, monkeypatch):
    """走势增量端点：同源同区间与整页曲线逐点一致；非法参数照旧 400/404。"""
    from app.services.product import product_compare_trend

    _seed_fund('110060', '增量甲')
    _seed_fund('110061', '增量乙')
    monkeypatch.setattr(
        product_compare_trend,
        'points_for',
        lambda db_, code, kind, range_key: [['2026-01-02', 1.0], ['2026-12-24', 1.5]],
    )
    full = pc.build_compare(market, 'fund', '110060,110061', range_key='3Y')
    delta = pc.build_compare_trend(market, 'fund', '110060,110061', range_key='3Y')
    assert delta['range'] == '3Y'
    assert delta['trend'] == full['trend']
    assert 'blocks' not in delta
    assert delta['caveat'] is None
    all_range = pc.build_compare_trend(market, 'fund', '110060,110061', range_key='ALL')
    assert all_range['caveat']
    with pytest.raises(ValueError):
        pc.build_compare_trend(market, 'fund', '110060,110061', range_key='BAD')
    with pytest.raises(LookupError):
        pc.build_compare_trend(market, 'fund', '110060,999999', range_key='1Y')


def test_fee_block_attaches_ac_balance_reason(db, monkeypatch):
    """A/C 平衡天数缺数时行标签挂问号原因，不铺正文、不编造 0 天。"""
    monkeypatch.setattr(
        pc,
        '_fund_safe',
        lambda fn, *a, **k: (
            {
                'annual_cost': {'total_annual_rate_pct': 0.6},
                'ac_balance': {
                    'balance_days': None,
                    'reason': '销售服务费率未入库，无法计算 A/C 份额持有成本平衡天数',
                },
            }
            if getattr(fn, '__name__', '') == 'build_fee_ledger'
            else None
        ),
    )
    block = pc._fund_fee_block(db, ['110020', '110021'])
    row = next(r for r in block['rows'] if r['key'] == 'ac_balance')
    assert row['values'] == [None, None]
    assert '销售服务费率未入库' in row['tip']
