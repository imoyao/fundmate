# -*- coding: utf-8 -*-
"""无归属组「建清仓持仓并挂回」数据出口的回归网（临时库，绝不连真库 invest.db）。

钉住四件事：
1. 真实形态（买入腿缺份额、卖出腿齐全，净额 < 0）能建出**与既有清仓行同形**的持仓：
   0 份额 + 锚点 (0, 0, 最后一条流水归属日, manual) + `cleared`；
2. 边界比删除更严：净额为正、同账本已有同标的持仓、缺代码 / 缺日期一律拒绝；
3. 写入闭环：全部流水挂回 + `entry_status` 清空 + 一条 `dangling_ref_settle_cleared` 审计；
4. 撤销成对：指针还原、持仓行删除；期间又挂入新流水则整体拒绝。
"""

import json
from datetime import datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.dates import txn_day
from app.domains.transactions.models import Transaction
from app.services.dangling import dangling_ref_settle_service as svc
from app.services.dangling.dangling_identity import unowned_condition

_FAMILY = 1
_BASE = datetime(2026, 1, 1, 9, 0, 0)


@pytest.fixture
def ledger(db):
    lg = Ledger(name='113672-测试账本', ledger_type='bank', family_id=_FAMILY)
    db.add(lg)
    db.flush()
    return lg


def _mk_txn(db, ledger_id, *, shares, txn_type, symbol='SH113672', day=None, **kw):
    """`shares` 传 0 即复刻「只带金额的旧导入」（price/quantity 全 0）。"""
    t = Transaction(
        family_id=_FAMILY,
        position_id=None,
        ledger_id=ledger_id,
        symbol=symbol,
        position_name=kw.get('name', '福蓉转债'),
        asset_type=kw.get('asset_type', 'bond'),
        txn_type=txn_type,
        quantity=Money.shares_to_min_unit(shares),
        price=Money.yuan_to_price_units(0.0 if shares == 0 else 100.0),
        amount=kw.get('amount', 10000),
        status='success',
        trade_date=None if kw.get('no_date') else (day or _BASE),
        confirm_date=None if kw.get('no_date') else (day or _BASE),
        created_at=_BASE,
        entry_status=kw.get('entry_status', 'orphan'),
    )
    db.add(t)
    db.flush()
    return t


def _real_shape(db, ledger_id):
    """真库实测形态：2 笔买入只有金额没有张数 + 1 笔 130 张转出。

    返回 ``(group, buys)``：**组里只有转出行**——`unowned_condition` 排除 `quantity = 0`，
    那批买入在清单里根本看不见，但仍要随组一起承接（`sibling` 口径）。
    """
    buys = [
        _mk_txn(db, ledger_id, shares=0, txn_type='buy', amount=156010, day=datetime(2025, 12, 15, 9)),
        _mk_txn(db, ledger_id, shares=0, txn_type='buy', amount=438322, day=datetime(2025, 12, 17, 9)),
    ]
    out = _mk_txn(db, ledger_id, shares=130, txn_type='withdraw', amount=1775202, day=datetime(2026, 1, 26, 9))
    return [out], buys


def test_settle_creates_cleared_position_and_attaches(db, ledger):
    group, buys = _real_shape(db, ledger.id)

    result = svc.settle_cleared(db, _FAMILY, [t.id for t in group], reason='测试补建')
    db.flush()

    # 组里 1 条（转出），零份额兄弟 2 条（买入，清单里不可见）一起承接
    assert result['group_txn_count'] == 1
    assert result['sibling_count'] == 2
    assert result['txn_count'] == 3
    assert result['net_units'] == -130.0
    assert result['avg_price_unknown'] is True
    pos = db.query(Position).filter(Position.id == result['position_id']).one()
    # 与既有清仓行（positions.id=866 精达转债）同形
    assert pos.quantity == 0
    assert pos.ownership_status == 'cleared'
    assert pos.snapshot_quantity == 0
    assert pos.snapshot_avg_price == 0
    assert pos.snapshot_date.isoformat() == '2026-01-26'
    assert pos.anchor_kind == 'manual'
    assert pos.cleared_at.date().isoformat() == '2026-01-26'
    assert pos.symbol_norm == 'EXCHANGE:SH113672'
    for t in [*group, *buys]:
        db.refresh(t)
        assert t.position_id == pos.id
        assert t.entry_status is None
    assert db.query(AdjustmentLog).filter_by(action=svc.ACTION).count() == 1
    # 整组已不在无归属清单里（这是「组从工作台消失」的机器判据）
    assert db.query(Transaction).filter(unowned_condition(_FAMILY)).count() == 0


def test_plan_is_read_only(db, ledger):
    group, _buys = _real_shape(db, ledger.id)

    plan = svc.plan_settle_cleared(db, _FAMILY, [t.id for t in group])

    assert plan['settleable'] is True
    assert plan['anchor_date'] == '2026-01-26'
    assert plan['txn_count'] == 1
    assert plan['sibling_count'] == 2
    assert plan['attach_count'] == 3
    db.flush()
    assert db.query(Position).count() == 0
    for t in group:
        db.refresh(t)
        assert t.position_id is None


def test_settle_blocks_positive_net(db, ledger):
    """净额为正 → 该走「按流水重建」，不建空壳。"""
    buy = _mk_txn(db, ledger.id, shares=100, txn_type='buy', amount=1000000)

    with pytest.raises(ValueError, match='净额为正'):
        svc.settle_cleared(db, _FAMILY, [buy.id])
    db.flush()
    assert db.query(Position).count() == 0


def test_settle_blocks_existing_position(db, ledger):
    """同账本已有同标的持仓 → 唯一约束挡着，正确出口是「核对并挂回」。"""
    db.add(
        Position(
            family_id=_FAMILY,
            ledger_id=ledger.id,
            symbol='SH113672',
            name='福蓉转债',
            market='CN_A',
            currency='CNY',
            asset_type='bond',
            quantity=0,
            avg_price=0,
            current_price=0,
            ownership_status='cleared',
        )
    )
    db.flush()
    group, _buys = _real_shape(db, ledger.id)

    with pytest.raises(ValueError, match='已有 1 条持仓行'):
        svc.settle_cleared(db, _FAMILY, [t.id for t in group])


def test_settle_blocks_missing_symbol_or_date(db, ledger):
    no_symbol = _mk_txn(db, ledger.id, shares=130, txn_type='buy', symbol='', amount=100)
    with pytest.raises(ValueError, match='缺标的代码'):
        svc.settle_cleared(db, _FAMILY, [no_symbol.id])

    no_date = _mk_txn(db, ledger.id, shares=130, txn_type='withdraw', no_date=True)
    with pytest.raises(ValueError, match='缺交易日期'):
        svc.settle_cleared(db, _FAMILY, [no_date.id])


def test_undo_restores_pointers_and_deletes_position(db, ledger):
    group, buys = _real_shape(db, ledger.id)
    result = svc.settle_cleared(db, _FAMILY, [t.id for t in group])
    db.flush()

    undone = svc.undo_settle_cleared(db, _FAMILY, result['log_id'])
    db.flush()

    assert undone['restored'] == 3
    assert db.query(Position).filter(Position.id == result['position_id']).count() == 0
    for t in [*group, *buys]:
        db.refresh(t)
        assert t.position_id is None
        assert t.entry_status == 'orphan'  # 撤销回到写入前的起点，不假称已整理
    assert db.query(AdjustmentLog).filter_by(action=svc.UNDO_ACTION).count() == 1


def test_undo_refuses_when_extra_flow_attached(db, ledger):
    group, _buys = _real_shape(db, ledger.id)
    result = svc.settle_cleared(db, _FAMILY, [t.id for t in group])
    db.flush()
    extra = _mk_txn(db, ledger.id, shares=10, txn_type='buy', day=datetime(2026, 3, 1, 9))
    extra.position_id = result['position_id']
    db.flush()

    with pytest.raises(ValueError, match='后续又挂入'):
        svc.undo_settle_cleared(db, _FAMILY, result['log_id'])


def test_anchor_sits_on_last_flow_day_so_derived_stays_zero(db, ledger):
    """净额恰为 0（买 100 卖 100）也是合法入口：锚点必须落在**最后一条流水当天**。

    锚点口径与 `reactivate_cleared_position` 一致（`归属日 > snapshot_date` 才计入），
    落在当天 ⇒ 这一组一条都不计入 ⇒ 派生份额 0，不会建完又被重算成 -0 或复活。
    """
    buy = _mk_txn(db, ledger.id, shares=100, txn_type='buy', amount=1000000, day=datetime(2025, 12, 15, 9))
    sell = _mk_txn(db, ledger.id, shares=100, txn_type='sell', amount=1100000, day=datetime(2026, 1, 31, 9))

    result = svc.settle_cleared(db, _FAMILY, [buy.id, sell.id])
    db.flush()

    pos = db.query(Position).filter(Position.id == result['position_id']).one()
    assert pos.snapshot_date.isoformat() == '2026-01-31'
    assert pos.cleared_at.date().isoformat() == '2026-01-31'
    assert result['net_units'] == 0
    counted = [t for t in (buy, sell) if txn_day(t) > pos.snapshot_date]
    assert counted == []
    assert Money.min_unit_to_shares(pos.quantity) == 0


def test_settle_accepts_same_fund_code_across_legacy_prefix(db, ledger):
    """真库 2026-12-19：索引里同标的名同时挂着 ``011341`` 与 ``SZ011341`` 两种写法。

    两者身份键都是 ``OTC:011341``，单条流水不能被判成「混了多个标的」；
    建出的持仓行也必须落规范写法（场外裸码 ``011341``）。
    """
    name = '博时战略新材料主题混合C'
    other = Ledger(name='113672-旧导入账本', ledger_type='bank', family_id=_FAMILY)
    db.add(other)
    db.flush()
    legacy = _mk_txn(db, other.id, shares=100, txn_type='buy', symbol='SZ011341', name=name, asset_type='fund')
    current = _mk_txn(db, other.id, shares=100, txn_type='buy', symbol='011341', name=name, asset_type='fund')
    group_txn = _mk_txn(db, ledger.id, shares=130, txn_type='sell', symbol='011341', name=name, asset_type='fund')

    result = svc.settle_cleared(db, _FAMILY, [group_txn.id], reason='测试归一')
    db.flush()

    pos = db.query(Position).filter(Position.id == result['position_id']).one()
    assert pos.symbol == '011341'
    assert pos.symbol_norm == 'OTC:011341'
    assert pos.ownership_status == 'cleared'
    for t in (legacy, current, group_txn):
        db.refresh(t)
    assert group_txn.position_id == pos.id


def _second_group(db, ledger_id):
    """同账本另一只转债的无归属组（净额 -10，可独立建清仓）。"""
    return _mk_txn(
        db,
        ledger_id,
        shares=10,
        txn_type='withdraw',
        symbol='SH113673',
        name='第二转债',
        day=datetime(2026, 2, 1, 9),
    )


def test_batch_preview_lists_settleable_and_blocked_groups(db, ledger):
    group, _buys = _real_shape(db, ledger.id)
    other = _second_group(db, ledger.id)
    positive = _mk_txn(db, ledger.id, shares=100, txn_type='buy', symbol='SH113674', name='第三转债')

    data = svc.preview_settle_cleared_batch(db, _FAMILY)

    assert data['group_count'] == 3
    assert data['settleable_count'] == 2
    assert data['blocked_count'] == 1
    assert data['txn_count'] == 2  # 可处理组里清单可见的流水
    assert data['attach_count'] == 4  # 3（含 2 条零份额兄弟）+ 1
    by_symbol = {g['symbol']: g for g in data['groups']}
    assert by_symbol['SH113672']['settleable'] is True
    assert by_symbol['SH113672']['attach_count'] == 3
    assert by_symbol['SH113673']['settleable'] is True
    assert by_symbol['SH113674']['settleable'] is False
    assert '净额为正' in by_symbol['SH113674']['block_reason']
    # 纯只读
    db.flush()
    assert db.query(Position).count() == 0
    assert db.query(AdjustmentLog).count() == 0
    assert db.get(Transaction, group[0].id).position_id is None
    assert db.get(Transaction, other.id).position_id is None
    assert db.get(Transaction, positive.id).position_id is None


def test_batch_settle_requires_confirm_and_writes_all(db, ledger):
    group, _buys = _real_shape(db, ledger.id)
    other = _second_group(db, ledger.id)
    groups = [[group[0].id], [other.id]]

    with pytest.raises(ValueError, match='confirm'):
        svc.settle_cleared_batch(db, _FAMILY, groups, confirm=False)
    db.flush()
    assert db.query(Position).count() == 0

    result = svc.settle_cleared_batch(db, _FAMILY, groups, reason='批量测试', confirm=True)
    db.flush()

    assert len(result['settled']) == 2
    assert result['skipped'] == []
    assert len(result['log_ids']) == 2
    assert db.query(Position).count() == 2
    assert db.query(AdjustmentLog).filter_by(action=svc.ACTION).count() == 2
    assert result['settled'][0]['group_txn_count'] == 1
    assert result['settled'][0]['sibling_count'] == 2


def test_batch_settle_skips_blocked_group_and_batch_undo_restores_all(db, ledger):
    group, _buys = _real_shape(db, ledger.id)
    other = _second_group(db, ledger.id)
    bad = _mk_txn(db, ledger.id, shares=100, txn_type='buy', symbol='SH113674', name='第三转债')

    result = svc.settle_cleared_batch(db, _FAMILY, [[group[0].id], [bad.id], [other.id]], confirm=True)
    db.flush()

    assert len(result['settled']) == 2
    assert len(result['skipped']) == 1
    assert result['skipped'][0]['transaction_ids'] == [bad.id]
    assert result['skipped'][0]['symbol'] == 'SH113674'
    assert '净额为正' in result['skipped'][0]['reason']
    assert db.get(Transaction, bad.id).position_id is None

    undone = svc.undo_settle_cleared_batch(db, _FAMILY, result['log_ids'])
    db.flush()

    assert undone['restored'] == 4
    assert undone['skipped'] == 0
    assert db.query(Position).count() == 0
    buys = _real_shape_buys(db, ledger.id)
    for t in [group[0], *buys, other]:
        db.refresh(t)
        assert t.position_id is None


def _real_shape_buys(db, ledger_id):
    """已存在的同标的零份额兄弟（用于撤销后断言指针还原）。"""
    return (
        db.query(Transaction)
        .filter(
            Transaction.ledger_id == ledger_id,
            Transaction.symbol == 'SH113672',
            Transaction.position_id.is_(None),
            Transaction.quantity == 0,
        )
        .all()
    )


# ── #3962：结果可定位 + 关闭弹窗后仍可找回并撤销 ─────────────────────────────


def test_settle_records_locating_metadata_in_log_and_result(db, ledger):
    group, _buys = _real_shape(db, ledger.id)

    result = svc.settle_cleared(db, _FAMILY, [t.id for t in group])
    db.flush()

    assert result['ledger_id'] == ledger.id
    assert result['ledger_name'] == '113672-测试账本'
    assert result['symbol'] == 'SH113672'
    assert result['name'] == '福蓉转债'
    log = db.get(AdjustmentLog, result['log_id'])
    after = json.loads(log.after_json)
    assert after['ledger_id'] == ledger.id
    assert after['ledger_name'] == '113672-测试账本'
    assert after['symbol'] == 'SH113672'
    assert after['name'] == '福蓉转债'
    assert after['txn_count'] == 3


def test_history_lists_recent_settled_with_ledger_and_undoable(db, ledger):
    group, _buys = _real_shape(db, ledger.id)
    result = svc.settle_cleared(db, _FAMILY, [t.id for t in group], reason='测试补建')
    db.flush()

    data = svc.list_settle_cleared_history(db, _FAMILY)

    assert len(data['items']) == 1
    item = data['items'][0]
    assert item['log_id'] == result['log_id']
    assert item['position_id'] == result['position_id']
    assert item['ledger_id'] == ledger.id
    assert item['ledger_name'] == '113672-测试账本'
    assert item['symbol'] == 'SH113672'
    assert item['name'] == '福蓉转债'
    assert item['txn_count'] == 3
    assert item['cleared_at'] == '2026-01-26'
    assert item['reason'] == '测试补建'
    assert item['created_at'] is not None
    assert item['undoable'] is True
    assert item['undo_block_reason'] is None


def test_history_normalizes_legacy_cleared_at_with_time(db, ledger):
    """旧日志 metadata 的 cleared_at 带时分秒时，列表也应收成 YYYY-MM-DD。"""
    group, _buys = _real_shape(db, ledger.id)
    result = svc.settle_cleared(db, _FAMILY, [t.id for t in group])
    log = db.get(AdjustmentLog, result['log_id'])
    after = json.loads(log.after_json)
    after['cleared_at'] = '2026-01-26 00:00:00.000000'
    log.after_json = json.dumps(after, ensure_ascii=False)
    db.flush()

    item = svc.list_settle_cleared_history(db, _FAMILY)['items'][0]

    assert item['cleared_at'] == '2026-01-26'


def test_history_excludes_undone_and_reports_block_reason(db, ledger):
    group, _buys = _real_shape(db, ledger.id)
    other = _second_group(db, ledger.id)
    first = svc.settle_cleared(db, _FAMILY, [t.id for t in group])
    second = svc.settle_cleared(db, _FAMILY, [other.id])
    db.flush()

    svc.undo_settle_cleared(db, _FAMILY, first['log_id'])
    extra = _mk_txn(
        db,
        ledger.id,
        shares=10,
        txn_type='buy',
        symbol='SH113673',
        name='第二转债',
        day=datetime(2026, 3, 1, 9),
    )
    extra.position_id = second['position_id']
    db.flush()

    items = svc.list_settle_cleared_history(db, _FAMILY)['items']

    assert [i['log_id'] for i in items] == [second['log_id']]
    assert items[0]['undoable'] is False
    assert '后续又挂入' in items[0]['undo_block_reason']


def test_history_limit_validates_and_filters_after_undo(db, ledger):
    group, _buys = _real_shape(db, ledger.id)
    other = _second_group(db, ledger.id)
    first = svc.settle_cleared(db, _FAMILY, [t.id for t in group])
    second = svc.settle_cleared(db, _FAMILY, [other.id])
    db.flush()

    only_latest = svc.list_settle_cleared_history(db, _FAMILY, limit=1)['items']
    assert [i['log_id'] for i in only_latest] == [second['log_id']]

    svc.undo_settle_cleared(db, _FAMILY, second['log_id'])
    db.flush()
    after_undo = svc.list_settle_cleared_history(db, _FAMILY, limit=1)['items']
    assert [i['log_id'] for i in after_undo] == [first['log_id']]

    assert svc.list_settle_cleared_history(db, 999)['items'] == []
    with pytest.raises(ValueError, match='limit'):
        svc.list_settle_cleared_history(db, _FAMILY, limit=0)
