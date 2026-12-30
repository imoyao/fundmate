# -*- coding: utf-8 -*-
"""转换的展示类型（设计 §3.4 方案 A）。

用户反馈（2026-12-03）：记了一笔 022365 的转换，流水里却出现一条普通「买入」，
方向和对账都看不懂。根因不是落库错了（sell + buy 是刻意的，见设计 §3.1 / §3.4），
而是读侧没有下发 ``display_type``——前端只能按 ``txn_type`` 显示成买卖。

本文件钉住四件事（任何一条丢了，用户会再次看到「转换变成买入」）：

1. 三个序列化出口都下发 ``display_type='convert'`` 与 ``conversion`` 元数据；
2. 筛选「转换」按 ``extra.conversion`` 命中整组，筛选「买入」不再混入转换转入腿；
3. 汇总的买入 / 卖出桶剔除转换腿，转换单列净额（转入 − 转出），净投入仍守恒；
4. ``extra`` 里的非转换 JSON 不会被误判成转换腿。
"""

import json
from datetime import datetime

from app.services.conversion.conversion_meta import conversion_meta, display_type_of
from app.services.transaction.transaction_service import build_transaction_list
from app.services.transaction.transaction_summary import build_transaction_summary

GROUP = 'conv-group-0001'


def _extra(role: str, *, counter: str = '010710') -> str:
    return json.dumps(
        {
            'conversion': {
                'v': 1,
                'group_no': 'C20251209ABC123',
                'role': role,
                'status': 'pending',
                'nav_date': '2025-12-09',
                'counter_symbol': counter,
            }
        },
        ensure_ascii=False,
    )


def _day(y, m, d):
    return datetime(y, m, d, 10, 0, 0)


def _make_legs(make_transaction, pos):
    """一笔转换的三条腿：转出 sell 1083.71 / 转入 buy 1051.31 / 退款 deposit 32.40。"""
    common = {
        'position_id': pos.id,
        'ledger_id': pos.ledger_id,
        'symbol': pos.symbol,
        'link_group_id': GROUP,
        'trade_date': _day(2025, 12, 9),
    }
    refund_args = {
        **common,
        'position_id': None,
        'symbol': '__CASH__',
        'txn_type': 'deposit',
        'quantity': 0,
        'price': 0,
        'amount': 32.4,
        'notes': '基金转换退款-退回账户现金',
        'extra': _extra('refund'),
    }
    return {
        'out': make_transaction(
            **common,
            txn_type='sell',
            quantity=295,
            price=3.6736,
            amount=1083.71,
            notes='基金转换-转出',
            extra=_extra('out'),
        ),
        'in': make_transaction(
            **common,
            txn_type='buy',
            quantity=754.98,
            price=1.3925,
            amount=1051.31,
            notes='基金转换-转入',
            extra=_extra('in', counter='022365'),
        ),
        'refund': make_transaction(**refund_args),
    }


def test_display_type_and_role_are_exposed_in_list(db, make_position, make_transaction):
    pos = make_position(symbol='022365', quantity=295, avg_price=3.27, account_name='测试账户')
    legs = _make_legs(make_transaction, pos)
    db.commit()

    rows = {row['id']: row for row in build_transaction_list(db, 1, 1, 50, {})['data']}

    for role, txn in legs.items():
        row = rows[txn.id]
        assert row['display_type'] == 'convert', f'{role} 腿必须是转换'
        assert row['conversion']['role'] == role
        # 落库类型保持不变：XIRR / 盈亏 / 重算仍按真实买卖读
        assert row['type'] == txn.txn_type


def test_convert_filter_returns_whole_group_and_buy_filter_excludes_it(db, make_position, make_transaction):
    pos = make_position(symbol='022365', quantity=295, avg_price=3.27, account_name='测试账户')
    real_buy = make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        symbol=pos.symbol,
        txn_type='buy',
        quantity=10,
        price=1.0,
        amount=10,
        trade_date=_day(2025, 11, 1),
    )
    _make_legs(make_transaction, pos)
    db.commit()

    convert_rows = build_transaction_list(db, 1, 1, 50, {'op_type': 'convert'})['data']
    assert len(convert_rows) == 3, '一组转换有 3 条腿，筛选应整组命中'
    assert {r['conversion']['role'] for r in convert_rows} == {'out', 'in', 'refund'}

    buy_rows = build_transaction_list(db, 1, 1, 50, {'op_type': 'buy'})['data']
    assert [r['id'] for r in buy_rows] == [real_buy.id], '筛买入只能看到真申购，不能混进转换转入腿'


def test_summary_keeps_convert_out_of_buy_sell_but_in_net(db, make_position, make_transaction):
    pos = make_position(symbol='022365', quantity=295, avg_price=3.27, account_name='测试账户')
    _make_legs(make_transaction, pos)
    db.commit()

    s = build_transaction_summary(db, 1, {})

    assert s['buy'] == {'count': 0, 'amount': 0.0}, '转换转入不是新申购'
    assert s['sell'] == {'count': 0, 'amount': 0.0}, '转换转出不是赎回'
    # 转入 − 转出 = 1051.31 − 1083.71 = −32.40（退回现金，净投入减少）
    assert s['convert'] == {'count': 1, 'amount': -32.4}
    assert s['net_invested'] == -32.4


def test_conversion_meta_ignores_unrelated_extra():
    class _Txn:
        def __init__(self, extra):
            self.extra = extra
            self.txn_type = 'buy'

    assert display_type_of(_Txn(None)) == 'buy'
    assert display_type_of(_Txn('{}')) == 'buy'
    assert display_type_of(_Txn('{"conversion": true}')) == 'buy', '缺 role 的 JSON 不是转换腿'
    assert display_type_of(_Txn('not-json')) == 'buy'
    assert conversion_meta(_Txn('{"other": 1}')) is None
