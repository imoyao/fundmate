# -*- coding: utf-8 -*-
"""对账新鲜度判定（GET /api/reconciliation/freshness/）。

覆盖四条判据：
1. 从未跑过域 B ⇒ stale（首屏必须算一次，否则无差异可读）；
2. 跑过且之后无写入 ⇒ 不 stale（直接读 stored 行，不产生多余 run）；
3. 流水在上次 run 之后被改过 ⇒ stale（导入/编辑/删除流水）；
4. 快照导入元数据在上次 run 之后新增 ⇒ stale（改份额但不一定写流水）。

回归意义：这四条把「差异只在手点按钮时刷新」这个病钉死——任何写路径漏判，
用户都会重新看到早已不成立的旧差异。
"""

from datetime import date, datetime

from app.domains.positions.models import PositionImportMeta
from app.services.reconciliation.reconciliation_freshness import get_freshness
from app.services.reconciliation.reconciliation_service import run_reconciliation


def _seed_position(make_position, symbol='SH688223'):
    return make_position(
        symbol=symbol,
        name='晶科能源',
        quantity=100,
        avg_price=5.0,
        current_price=4.0,
        account_name='同花顺（银河证券）',
    )


def _seed_txn(make_transaction, pos, updated_at=None):
    return make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        symbol=pos.symbol,
        txn_type='buy',
        quantity=100,
        price=5.0,
        confirm_date=date(2026, 3, 31),
        updated_at=updated_at,
    )


def test_never_run_is_stale(db, make_position, make_transaction):
    """从未跑过域 B：必须判 stale，否则首屏读到的是空清单。"""
    pos = _seed_position(make_position)
    _seed_txn(make_transaction, pos)

    result = get_freshness(db, 1)

    assert result['stale'] is True
    assert result['last_run_at'] is None
    assert result['data_changed_at'] is not None


def test_run_after_writes_is_fresh(db, make_position, make_transaction):
    """跑完对账且之后没有写入：不 stale（避免每次打开都写一条 run）。"""
    pos = _seed_position(make_position)
    # 流水时间戳压到过去，确保一定早于即将创建的 run
    _seed_txn(make_transaction, pos, updated_at=datetime(2020, 1, 1))
    db.commit()

    run_reconciliation(db, 1, 'B')
    db.commit()

    result = get_freshness(db, 1)

    assert result['stale'] is False
    assert result['last_run_at'] is not None


def test_txn_changed_after_run_is_stale(db, make_position, make_transaction):
    """流水在对账之后被改过：必须 stale（导入交割单、编辑流水都走这条路）。"""
    pos = _seed_position(make_position)
    txn = _seed_txn(make_transaction, pos, updated_at=datetime(2020, 1, 1))
    db.commit()

    run_reconciliation(db, 1, 'B')
    db.commit()
    assert get_freshness(db, 1)['stale'] is False

    # 模拟一次写入：时间戳落到未来，必然晚于已存在的 run
    txn.updated_at = datetime(2030, 1, 1)
    db.commit()

    assert get_freshness(db, 1)['stale'] is True


def test_import_meta_changed_after_run_is_stale(db, make_position):
    """快照导入元数据更新也要判 stale——它会改持仓份额，但不一定写流水。"""
    pos = _seed_position(make_position)
    run_reconciliation(db, 1, 'B')
    db.commit()
    assert get_freshness(db, 1)['stale'] is False

    db.add(
        PositionImportMeta(
            position_id=pos.id,
            symbol=pos.symbol,
            ledger_id=pos.ledger_id,
            family_id=1,
            snapshot_date=date(2026, 11, 30),
            market_value=10000,
            updated_at=datetime(2030, 1, 1),
        )
    )
    db.commit()

    assert get_freshness(db, 1)['stale'] is True


def test_api_freshness_endpoint(client, make_position, make_transaction):
    """端点契约：data 里带 stale / last_run_at / data_changed_at 三个键。"""
    resp = client.get('/api/reconciliation/freshness/')

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload['message'] == 'ok'
    assert set(payload['data']) == {'stale', 'last_run_at', 'data_changed_at'}
    # 空库首屏：没跑过 ⇒ stale，前端据此补跑
    assert payload['data']['stale'] is True
