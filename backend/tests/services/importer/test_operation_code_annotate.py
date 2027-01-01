# -*- coding: utf-8 -*-
"""M29/P2：导入操作码标注（operation_code）端到端用例。

两条路径：
1. 纯函数 ``resolve_operation_code``：别名按 asset_type 消歧（配售缴款 / 新股入账），
   认不出回退 txn_type，都不认得返回 None（不猜）。
2. THS 解析 → confirm 落库：债券兑息 / 债券兑息兑付两行落库后带 canonical 操作码
   （``bond_interest`` / ``bond_interest_tax``），且 preview 行已算出同值供前端回传。
"""

import io

from app.core.operation_alias import resolve_operation_code
from app.domains.transactions.models import Transaction

THS_HEADER = (
    '证券代码\t证券名称\t操作\t成交数量\t成交均价\t成交金额\t股票余额\t发生金额'
    '\t手续费\t印花税\t其他杂费\t资金余额\t合同编号\t交收日期\t证券中文全称'
    '\t佣金\t过户费\t清算费(B股)\t币种\n'
)


def _post_ths(client, *rows: str):
    content = THS_HEADER + '\n'.join(rows)
    resp = client.post('/api/importers/parse?template=ths', data={'file': (io.BytesIO(content.encode()), 'ths.csv')})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()['data']


def _confirm(client, db, rows):
    from app.domains.ledgers.models import Ledger

    if db.query(Ledger).count() == 0:
        db.add(Ledger(id=1, name='测试账户', ledger_type='fund', family_id=1))
        db.commit()
    for r in rows:
        if not r.get('ledger_id'):
            r['ledger_id'] = 1
    return client.post('/api/importers/confirm', json=rows).get_json()['data']


class TestResolveOperationCode:
    def test_bond_aliases(self):
        assert resolve_operation_code('债券兑息', 'dividend_cash', 'bond') == 'bond_interest'
        assert resolve_operation_code('债券兑息兑付', 'tax', 'bond') == 'bond_interest_tax'
        assert resolve_operation_code('转股零款', 'dividend_cash', 'bond') == 'bond_convert_fraction'
        assert resolve_operation_code('债券转股回售', 'sell', 'bond') == 'bond_redeem'
        assert resolve_operation_code('转股入账', 'split', 'bond') == 'bond_convert'

    def test_allot_disambiguated_by_asset_type(self):
        assert resolve_operation_code('配售缴款', 'buy', 'bond') == 'bond_allot'
        assert resolve_operation_code('配售缴款', 'buy', 'stock') == 'stock_rights'
        assert resolve_operation_code('新股入账', 'buy', 'bond') == 'bond_allot'
        assert resolve_operation_code('新股入账', 'buy', 'stock') == 'stock_ipo_allot'

    def test_share_transfer_and_dividend(self):
        assert resolve_operation_code('股份转入', 'deposit', 'stock') == 'transfer_in'
        assert resolve_operation_code('股份转出', 'withdraw', 'stock') == 'transfer_out'
        # 红利入账归现金分红（不再落旧口径 dividend）
        assert resolve_operation_code('红利入账', 'dividend_cash', 'stock') == 'dividend_cash'

    def test_unknown_alias_falls_back_to_txn_type(self):
        assert resolve_operation_code('从未见过的操作名', 'buy', 'stock') == 'buy'
        assert resolve_operation_code('从未见过的操作名', 'zzz_unknown', 'stock') is None


class TestAnnotateOnImportCommit:
    def test_bond_interest_pair_gets_canonical_codes(self, client, db):
        rows = _post_ths(
            client,
            '128119\t龙大转债\t债券兑息\t0\t0\t0\t110\t220.0\t0\t0\t0\t0\t\t20260716\t龙大转债\t0\t0\t0\t人民币',
            '128119\t龙大转债\t债券兑息兑付\t0\t0\t0\t110\t-44.0\t0\t0\t0\t0\t\t20260716\t龙大转债\t0\t0\t0\t人民币',
        )
        assert rows[0]['operation_code'] == 'bond_interest'
        assert rows[1]['operation_code'] == 'bond_interest_tax'

        data = _confirm(client, db, rows)
        assert data['imported'] == 2

        interest = db.query(Transaction).filter_by(txn_type='dividend').one()
        tax = db.query(Transaction).filter_by(txn_type='dividend_tax').one()
        assert interest.operation_code == 'bond_interest'
        assert tax.operation_code == 'bond_interest_tax'
        # 分组标注不受影响
        assert interest.link_group_id == tax.link_group_id
