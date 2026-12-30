# -*- coding: utf-8 -*-
"""同一标的多写法 → 流水列表名称收敛（「一个标题显示成两个」回归）。

现场（2026-12-19 真库）：`017772` 在账户 13 的持仓名是「大成景阳领先混合C」、在账户 20
是「大成景阳领先混合型证券投资基金C」，流水页按交易日倒序把两笔排在一起 → 同一个
产品代码显示成两个产品名。全库共 29 个身份键存在 2~3 种写法。

口径（判据在 `services/txn/txn_symbol_names.py`）：
- 同一身份键只有一个写法 → **原样不动**（用户的叫法不被名录覆盖）；
- 多个写法 → 收敛成一个：名录名**必须是已有写法之一**才采用，否则取最新一笔快照；
- 跨页稳定：收敛依据是家庭全量，不是当前页；
- 资金流水（`__CASH__` 的七种动作名）不收敛——它们不是同一标的的别名；
- 纯读：快照列一个都不改。
"""

from datetime import date

from app.domains.funds.models import Fund
from app.domains.securities.models import ConvertibleBondTerm, Security
from app.domains.transactions.models import Transaction
from app.services.transaction.transaction_service import build_transaction_detail, build_transaction_list
from app.services.txn.txn_symbol_names import unified_display_names

TODAY = date(2026, 12, 19)


def _seed_fund(db, code, name):
    db.add(Fund(fund_code=code, name=name))
    db.commit()


def _seed_security(db, symbol, name):
    market = 'CN_A'
    db.add(Security(symbol=symbol, name=name, market=market, type='stock'))
    db.commit()


def test_same_symbol_two_names_unified_to_catalog_name(db, make_position, make_transaction):
    """真库 017772 形态：两个账户各一笔流水、快照名不同 → 列表里只剩一个名字。

    名录（funds）里有「大成景阳领先混合C」，它是两个快照之一 → 收敛到它。
    """
    _seed_fund(db, '017772', '大成景阳领先混合C')
    old = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='017772',
        position_name='大成景阳领先混合型证券投资基金C',
        txn_type='dividend',
        quantity=0,
        price=0,
        amount=0.01,
        confirm_date=date(2026, 9, 1),
    )
    new = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='017772',
        position_name='大成景阳领先混合C',
        txn_type='sell',
        quantity=100,
        price=1.0,
        confirm_date=TODAY,
    )
    db.commit()

    result = build_transaction_list(db, family_id=1, page=1, per_page=50, filters={})
    names = {row['id']: row['position_name'] for row in result['data']}
    assert names[old.id] == '大成景阳领先混合C'
    assert names[new.id] == '大成景阳领先混合C'


def test_same_symbol_without_catalog_name_uses_latest_snapshot(db, make_position, make_transaction):
    """名录没有该代码（或名录名不在候选里）→ 取**最新一笔**快照，跨页稳定。

    构造：名录名「某某ETF」既不是候选之一 → 不得覆盖用户写法；取最新那笔的写法。
    """
    _seed_security(db, 'SH512400', '有色金属ETF南方')
    make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='SH512400',
        asset_type='etf',
        position_name='有色ETF',
        quantity=100,
        price=1.0,
        confirm_date=date(2026, 6, 1),
    )
    newer = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='SH512400',
        asset_type='etf',
        position_name='南方中证申万有色金属ETF',
        quantity=100,
        price=1.0,
        confirm_date=TODAY,
    )
    db.commit()

    result = build_transaction_list(db, family_id=1, page=1, per_page=50, filters={})
    row = next(r for r in result['data'] if r['id'] == newer.id)
    assert row['position_name'] == '南方中证申万有色金属ETF'


def test_single_name_is_left_untouched(db, make_position, make_transaction):
    """只有一个写法时不动：名录里的新名（隆基绿能 vs 隆基股份）不得覆盖用户快照。"""
    _seed_security(db, 'SH601012', '隆基绿能')
    txn = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='SH601012',
        asset_type='stock',
        position_name='隆基股份',
        quantity=100,
        price=10.0,
        confirm_date=TODAY,
    )
    db.commit()

    result = build_transaction_list(db, family_id=1, page=1, per_page=50, filters={})
    row = next(r for r in result['data'] if r['id'] == txn.id)
    assert row['position_name'] == '隆基股份'


def test_convergence_is_stable_across_pages(db, make_position, make_transaction):
    """跨页稳定：第 2 页那一行收敛到与第 1 页相同的名字（依据是家庭全量，不是当前页）。"""
    _seed_fund(db, '017772', '大成景阳领先混合C')
    make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='017772',
        position_name='大成景阳领先混合型证券投资基金C',
        quantity=100,
        price=1.0,
        confirm_date=date(2026, 3, 1),
    )
    for i in range(2):
        make_transaction(
            position_id=None,
            ledger_id=None,
            symbol='017772',
            position_name='大成景阳领先混合C',
            quantity=100,
            price=1.0,
            confirm_date=date(2026, 4, 1 + i),
        )
    db.commit()

    page1 = build_transaction_list(db, family_id=1, page=1, per_page=2, filters={})
    page2 = build_transaction_list(db, family_id=1, page=2, per_page=2, filters={})
    names = {row['id']: row['position_name'] for row in page1['data'] + page2['data']}
    assert set(names.values()) == {'大成景阳领先混合C'}


def test_detail_row_matches_list_row(db, make_position, make_transaction):
    """详情展开的标题必须与列表一致（否则「列表叫 A、点开叫 B」像两笔不同标的）。"""
    _seed_fund(db, '019053', '华商元亨混合C')
    make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='019053',
        position_name='华商元亨灵活配置混合型证券投资基金C',
        quantity=100,
        price=1.0,
        confirm_date=date(2026, 2, 1),
    )
    txn = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='019053',
        position_name='华商元亨混合C',
        quantity=100,
        price=1.0,
        confirm_date=TODAY,
    )
    db.commit()

    listed = build_transaction_list(db, family_id=1, page=1, per_page=50, filters={})
    detail = build_transaction_detail(db, family_id=1, transaction_id=txn.id)
    assert next(r for r in listed['data'] if r['id'] == txn.id)['position_name'] == '华商元亨混合C'
    assert detail['position_name'] == '华商元亨混合C'


def test_legacy_symbol_forms_share_one_identity(db, make_position, make_transaction):
    """裸码与旧前缀写法是同一只基金（`011341` / `SZ011341` 同为 `OTC:011341`）→ 一起收敛。

    场外基金必须带 `asset_type='fund'`：身份键按「场所 + 代码」定，缺类型时
    `SZ011341` 会被判成场内（`EXCHANGE:SZ011341`），那是另一回事。
    """
    _seed_fund(db, '011341', '博时战略新材料主题混合C')
    bare = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='011341',
        asset_type='fund',
        position_name='博时战略新材料主题混合C',
        quantity=100,
        price=1.0,
        confirm_date=date(2026, 5, 1),
    )
    prefixed = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='SZ011341',
        asset_type='fund',
        position_name='博时战略新材料主题C',
        quantity=100,
        price=1.0,
        confirm_date=TODAY,
    )
    db.commit()

    result = build_transaction_list(db, family_id=1, page=1, per_page=50, filters={})
    names = {row['id']: row['position_name'] for row in result['data']}
    assert names[bare.id] == names[prefixed.id] == '博时战略新材料主题混合C'


def test_cash_flow_actions_are_not_merged(db, make_transaction):
    """资金流水不收敛：「银行转证券」与「证券转银行」是不同动作，不是同一标的的别名。"""
    in_txn = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='__CASH__',
        asset_type='cash',
        txn_type='deposit',
        position_name='银行转证券',
        quantity=0,
        price=0,
        amount=1000,
        confirm_date=date(2026, 5, 1),
    )
    out_txn = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='__CASH__',
        asset_type='cash',
        txn_type='withdraw',
        position_name='证券转银行',
        quantity=0,
        price=0,
        amount=500,
        confirm_date=TODAY,
    )
    db.commit()

    names = unified_display_names(db, [in_txn, out_txn])
    assert names[in_txn.id] == '银行转证券'
    assert names[out_txn.id] == '证券转银行'


def test_resolver_never_writes_snapshots(db, make_transaction):
    """纯读：收敛只改响应，库里的快照仍是各自原样（改写会让搜索/分组/去重一起失准）。"""
    _seed_fund(db, '020106', '兴业成长动力混合C')
    old = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='020106',
        position_name='兴业成长动力灵活配置混合C',
        quantity=100,
        price=1.0,
        confirm_date=date(2026, 4, 1),
    )
    new = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='020106',
        position_name='兴业成长动力混合C',
        quantity=100,
        price=1.0,
        confirm_date=TODAY,
    )
    db.commit()

    build_transaction_list(db, family_id=1, page=1, per_page=50, filters={})

    db.expire_all()
    assert db.get(Transaction, old.id).position_name == '兴业成长动力灵活配置混合C'
    assert db.get(Transaction, new.id).position_name == '兴业成长动力混合C'


def test_bond_catalog_name_resolves_mixed_forms(db, make_transaction):
    """可转债：securities 只装股票，名称在 convertible_bond_terms（「中装转2 / 中装发债」）。"""
    db.add(ConvertibleBondTerm(symbol='SZ127033', name='中装转2'))
    db.commit()
    old = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='SZ127033',
        asset_type='bond',
        txn_type='bond_redeem',
        position_name='中装发债',
        quantity=10,
        price=100.0,
        confirm_date=date(2026, 2, 1),
    )
    new = make_transaction(
        position_id=None,
        ledger_id=None,
        symbol='SZ127033',
        asset_type='bond',
        position_name='中装转2',
        quantity=10,
        price=100.0,
        confirm_date=TODAY,
    )
    db.commit()

    result = build_transaction_list(db, family_id=1, page=1, per_page=50, filters={})
    names = {row['id']: row['position_name'] for row in result['data']}
    assert names[old.id] == names[new.id] == '中装转2'
