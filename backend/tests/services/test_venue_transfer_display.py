# -*- coding: utf-8 -*-
"""转托管的展示类型与统计口径（2026-12-04）。

与 ``test_conversion_display.py`` 同构——两者是同一个问题（成组流水）的两个实例：
落库是 ``sell`` + ``buy``，读侧必须下发 ``display_type='transfer'``，否则用户会在流水里
看到一条「卖出」+ 一条「买入」，把一个零现金流的迁移读成一次真实交易。

钉住四件事：
1. 列表行下发 ``display_type='transfer'`` 与 ``transfer`` 元数据（两腿都有）；
2. 筛选「转托管」命中整组，「买入 / 卖出」不再混入转托管的腿；
3. 汇总的买入/卖出桶剔除两腿，转托管单列组数且金额恒 0，净投入不变；
4. 转托管的接口按路径 ID 落库（跨账本、同场所由服务层拒绝）。
"""

import json
from datetime import datetime

from app.domains.transactions.models import Transaction
from app.services.conversion.conversion_meta import display_type_of, transfer_meta
from app.services.transaction.transaction_service import build_transaction_list
from app.services.transaction.transaction_summary import build_transaction_summary

GROUP = 'transfer-group-0001'
SYMBOL_OTC = '161715'
SYMBOL_EX = 'SZ161715'


def _extra(role: str, *, peer: str) -> str:
    return json.dumps(
        {
            'transfer': {
                'v': 1,
                'role': role,
                'group_no': 'T20260202ABC123',
                'direction': 'OTC->EXCHANGE',
                'peer_symbol': peer,
            }
        },
        ensure_ascii=False,
    )


def test_display_type_and_role_are_exposed(db, make_position, make_transaction):
    pos = make_position(symbol=SYMBOL_OTC, asset_type='fund', account_name='银河证券', quantity=390, avg_price=2.561)
    common = {
        'position_id': pos.id,
        'ledger_id': pos.ledger_id,
        'link_group_id': GROUP,
        'trade_date': datetime(2026, 2, 2, 10, 0, 0),
    }
    sell = make_transaction(
        **common,
        symbol=SYMBOL_OTC,
        txn_type='sell',
        quantity=390,
        price=2.561,
        amount=998.79,
        extra=_extra('out', peer=SYMBOL_EX),
    )
    buy = make_transaction(
        **{**common, 'position_id': None},
        symbol=SYMBOL_EX,
        txn_type='buy',
        quantity=390,
        price=2.561,
        amount=998.79,
        extra=_extra('in', peer=SYMBOL_OTC),
    )
    db.commit()

    rows = {row['id']: row for row in build_transaction_list(db, 1, 1, 50, {})['data']}

    for role, txn in (('out', sell), ('in', buy)):
        row = rows[txn.id]
        assert row['display_type'] == 'transfer', f'{role} 腿必须展示为转托管'
        assert row['transfer']['role'] == role
        assert row['transfer']['direction'] == 'OTC->EXCHANGE'
        # 落库类型保持不变：XIRR / 盈亏 / 重算仍按真实买卖读
        assert row['type'] == txn.txn_type


def test_transfer_filter_returns_group_and_buy_filter_excludes_it(db, make_position, make_transaction):
    pos = make_position(symbol=SYMBOL_OTC, asset_type='fund', account_name='银河证券', quantity=390, avg_price=2.561)
    real_buy = make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        symbol=SYMBOL_OTC,
        txn_type='buy',
        quantity=10,
        price=1.0,
        amount=10,
        trade_date=datetime(2026, 1, 29, 10, 0, 0),
    )
    common = {
        'position_id': pos.id,
        'ledger_id': pos.ledger_id,
        'link_group_id': GROUP,
        'trade_date': datetime(2026, 2, 2, 10, 0, 0),
    }
    make_transaction(
        **common,
        symbol=SYMBOL_OTC,
        txn_type='sell',
        quantity=390,
        price=2.561,
        amount=998.79,
        extra=_extra('out', peer=SYMBOL_EX),
    )
    make_transaction(
        **{**common, 'position_id': None},
        symbol=SYMBOL_EX,
        txn_type='buy',
        quantity=390,
        price=2.561,
        amount=998.79,
        extra=_extra('in', peer=SYMBOL_OTC),
    )
    db.commit()

    transfer_rows = build_transaction_list(db, 1, 1, 50, {'op_type': 'transfer'})['data']
    assert len(transfer_rows) == 2, '筛转托管应命中整组两腿'
    assert {r['transfer']['role'] for r in transfer_rows} == {'out', 'in'}

    buy_rows = build_transaction_list(db, 1, 1, 50, {'op_type': 'buy'})['data']
    # 真申购 + 转托管转入腿同码不同身份：筛「买入」只该看到前者
    assert [r['id'] for r in buy_rows] == [real_buy.id]


def test_summary_excludes_transfer_legs_and_keeps_net_untouched(db, make_position, make_transaction):
    pos = make_position(symbol=SYMBOL_OTC, asset_type='fund', account_name='银河证券', quantity=390, avg_price=2.561)
    common = {
        'position_id': pos.id,
        'ledger_id': pos.ledger_id,
        'link_group_id': GROUP,
        'trade_date': datetime(2026, 2, 2, 10, 0, 0),
    }
    make_transaction(
        **common,
        symbol=SYMBOL_OTC,
        txn_type='sell',
        quantity=390,
        price=2.561,
        amount=998.79,
        extra=_extra('out', peer=SYMBOL_EX),
    )
    make_transaction(
        **{**common, 'position_id': None},
        symbol=SYMBOL_EX,
        txn_type='buy',
        quantity=390,
        price=2.561,
        amount=998.79,
        extra=_extra('in', peer=SYMBOL_OTC),
    )
    db.commit()

    s = build_transaction_summary(db, 1, {})

    assert s['buy'] == {'count': 0, 'amount': 0.0}, '转托管转入不是新申购'
    assert s['sell'] == {'count': 0, 'amount': 0.0}, '转托管转出不是赎回'
    assert s['transfer'] == {'count': 1, 'amount': 0.0}, '零现金流，只报组数'
    assert s['convert']['count'] == 0, '转托管不能被算成转换'
    assert s['net_invested'] == 0.0, '净投入不变（这是选 sell+buy 而不是 withdraw+deposit 的原因）'


def test_transfer_meta_ignores_unrelated_extra():
    class _Txn:
        def __init__(self, extra):
            self.extra = extra
            self.txn_type = 'sell'

    assert display_type_of(_Txn(None)) == 'sell'
    assert display_type_of(_Txn('{"transfer": true}')) == 'sell', '缺 role 的 JSON 不是转托管腿'
    assert display_type_of(_Txn('not-json')) == 'sell'
    assert transfer_meta(_Txn('{"conversion": {"role": "out"}}')) is None


def test_api_route_rejects_mismatched_id(client, db, make_position):
    """路径 ID 与请求体 position_id 不一致：400，不落库（防「点 A 存到 B」）。"""
    pos = make_position(symbol=SYMBOL_OTC, asset_type='fund', account_name='银河证券', quantity=390, avg_price=2.561)
    resp = client.post(
        f'/api/positions/{pos.id}/transfer/',
        json={'position_id': pos.id + 999, 'to_venue': 'EXCHANGE', 'idempotency_key': 'e' * 32},
    )
    assert resp.status_code == 400


def test_api_route_happy_path_and_duplicate_409(client, db, make_position):
    """接口层：一次提交落两腿、同键重提 409（幂等信封经全局处理器收敛）。"""
    pos = make_position(
        symbol=SYMBOL_OTC,
        name='大宗商品LOF',
        asset_type='fund',
        market='CN_A',
        account_name='银河证券',
        quantity=390,
        avg_price=2.561,
    )
    body = {'to_venue': 'EXCHANGE', 'idempotency_key': 'f' * 32, 'trade_date': '2026-02-02'}

    first = client.post(f'/api/positions/{pos.id}/transfer/', json=body)
    assert first.status_code == 200, first.get_json()
    data = first.get_json()['data']
    assert data['to_symbol'] == SYMBOL_EX
    assert len(db.query(Transaction).filter_by(link_group_id='f' * 32).all()) == 2

    again = client.post(f'/api/positions/{pos.id}/transfer/', json=body)
    assert again.status_code == 409
    assert len(db.query(Transaction).filter_by(link_group_id='f' * 32).all()) == 2, '重提不得多落一组'
