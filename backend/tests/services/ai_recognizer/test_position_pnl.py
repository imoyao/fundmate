# -*- coding: utf-8 -*-
"""`list_position_pnl` 的检索参数（#3430）：`symbol` / `limit` / `order`。

改造前该工具只有「全量 + 盈亏率降序」一种出口。叙事投影上线后，模型拿不到中间行，
于是「那一只到底怎么样」必须有精确入口，否则就是拿省钱换了能力丢失。

第一条用例是**回归锁**：不传三个参数时出参与 #1711 逐字一致（前端表格、既有评估
用例、`narrative_blocks` 的列契约都建立在「全量、按盈亏率降序」上）。
"""

from app.services.ai_recognizer.tools import ToolExecutor


def _seed(make_position):
    """三只：+20% / −10% / 无成本价（pnl_rate=None，恒沉底）。"""
    make_position(
        symbol='110011',
        name='赚的基金',
        asset_type='fund',
        quantity=100,
        avg_price=1.0,
        current_price=1.2,
        account_name='测试账户',
    )
    make_position(
        symbol='600000',
        name='亏的股票',
        asset_type='stock',
        quantity=50,
        avg_price=2.0,
        current_price=1.8,
        account_name='测试账户',
    )
    make_position(
        symbol='000001',
        name='无成本价',
        asset_type='stock',
        quantity=10,
        current_price=3.0,
        account_name='测试账户',
    )


def _run(**params):
    r = ToolExecutor.run('list_position_pnl', params)
    assert r['status'] == 'success', r.get('msg')
    return r['data']


def test_default_params_keep_legacy_output(db, make_position):
    """回归锁：三个参数缺省时，顺序、count、且不出现 filter（出参与改造前一致）。"""
    _seed(make_position)
    data = _run()
    assert data['count'] == 3
    assert [it['pnl_rate'] for it in data['items']] == [20.0, -10.0, None]
    assert set(data) == {'items', 'count'}, '缺省路径多出新键会改前端/评估集看到的形状'


def test_symbol_picks_single_position(db, make_position):
    _seed(make_position)
    data = _run(symbol='110011')
    assert data['count'] == 1
    assert [it['name'] for it in data['items']] == ['赚的基金']
    assert data['filter'] == {'symbol': '110011', 'limit': None, 'order': 'desc'}


def test_symbol_matches_exchange_prefixed_code(db, make_position):
    """持仓侧是 `SH600000`、用户只说 `600000` 时也要命中（两种写法都认）。"""
    make_position(
        symbol='SH600000',
        name='浦发银行',
        asset_type='stock',
        quantity=100,
        avg_price=10.0,
        current_price=11.0,
        account_name='测试账户',
    )
    data = _run(symbol='600000')
    assert [it['symbol'] for it in data['items']] == ['SH600000']


def test_unknown_symbol_echoes_filter_instead_of_empty_list(db, make_position):
    """查不到时要回显筛选条件——否则模型会把「筛空了」说成「你没有任何持仓」。"""
    _seed(make_position)
    data = _run(symbol='999999')
    assert data['items'] == []
    assert data['count'] == 0
    assert data['filter']['symbol'] == '999999'


def test_order_asc_puts_losers_first_and_keeps_no_cost_last(db, make_position):
    _seed(make_position)
    data = _run(order='asc')
    assert [it['pnl_rate'] for it in data['items']] == [-10.0, 20.0, None], '无成本价的行两个方向都必须沉底'


def test_limit_with_order_asc_returns_worst_first(db, make_position):
    _seed(make_position)
    data = _run(order='asc', limit=1)
    assert [it['symbol'] for it in data['items']] == ['600000']


def test_limit_alone_truncates_after_default_sort(db, make_position):
    _seed(make_position)
    data = _run(limit=2)
    assert [it['pnl_rate'] for it in data['items']] == [20.0, -10.0]
    assert data['count'] == 2


def test_non_positive_limit_falls_back_to_all(db, make_position):
    """`limit<=0` 当「不限」：schema 只有 minimum 提示、校验器不拦，故这一层必须有兜底。"""
    _seed(make_position)
    assert _run(limit=0)['count'] == 3
    assert _run(limit=-5)['count'] == 3


def test_garbage_limit_type_is_rejected_by_schema(db, make_position):
    """类型错误走「模型自我修正」那条路（报错重试一次），不在工具里静默猜。"""
    _seed(make_position)
    r = ToolExecutor.run('list_position_pnl', {'limit': 'abc'})
    assert r['status'] == 'error'
    assert 'limit' in r['msg']
