# -*- coding: utf-8 -*-
"""悬空流水「按流水重建持仓」服务的单元测试。

复用仓库既有 ``db`` fixture（临时文件库 + autouse clean_db），直接把 Session 传给纯业务
函数，与视图 ``with user_session() as db:`` 的单事务同构，全程不依赖 Flask / 不碰真库。

真实事故原型（只读实测，2026-11-12）：``transactions#2834`` 是 2026-03-23 买入 3700 份
SH515250（金额 3855.40 元），``position_id=596`` 指向**已不存在**的持仓行——旧版「整笔卖出
清仓」走 ``db.delete(position)``，流水不级联。于是补录卖出报「找不到这笔持仓」。本文件钉住
「**以流水为真相源**重建那一行」的每条判据。
"""

import json
from datetime import datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction
from app.services.dangling import dangling_ref_rebuild_service as svc
from app.services.dangling.dangling_identity import unclaimed_flows

_FAMILY = 1
_OTHER_FAMILY = 2
_DANGLING_PID = 990001  # 不存在的持仓 id（position_id 无外键，可安全写入）
_BASE = datetime(2026, 3, 23, 9, 30, 0)  # 固定 created_at / updated_at
_SYMBOL = 'SH515250'
_NAME = '智能汽车'


@pytest.fixture
def ledger(db):
    lg = Ledger(name='重建-测试账户', ledger_type='bank', family_id=_FAMILY)
    db.add(lg)
    db.flush()
    return lg


@pytest.fixture
def ledger2(db):
    lg = Ledger(name='重建-第二账户', ledger_type='bank', family_id=_FAMILY)
    db.add(lg)
    db.flush()
    return lg


def _mk_txn(
    db,
    ledger_id,
    *,
    position_id=_DANGLING_PID,
    family_id=_FAMILY,
    symbol=_SYMBOL,
    position_name=_NAME,
    asset_type='stock',
    txn_type='buy',
    shares=1.0,
    price_yuan=1.0,
    trade_date=None,
):
    """建一条流水。position_id 默认指向不存在的持仓（悬空）；symbol_norm 交给 mapper 事件。"""
    price = Money.yuan_to_price_units(price_yuan)
    qty = Money.shares_to_min_unit(shares)
    t = Transaction(
        family_id=family_id,
        position_id=position_id,
        ledger_id=ledger_id,
        symbol=symbol,
        position_name=position_name,
        asset_type=asset_type,
        txn_type=txn_type,
        quantity=qty,
        price=price,
        amount=Money.multiply_price_quantity(price, qty),
        realized_pnl=0,
        status='success',
        trade_date=trade_date,
        created_at=_BASE,
        updated_at=_BASE,
    )
    db.add(t)
    db.flush()
    return t


def _mk_pos(db, ledger_id, symbol, shares, *, family_id=_FAMILY):
    qty = Money.shares_to_min_unit(shares)
    p = Position(
        family_id=family_id,
        ledger_id=ledger_id,
        symbol=symbol,
        name=symbol,
        market='CN_A',
        currency='CNY',
        quantity=qty,
        avg_price=Money.yuan_to_price_units(1.0),
        current_price=Money.yuan_to_price_units(1.0),
    )
    db.add(p)
    db.flush()
    return p


def _assert_rejected(db, fn, match):
    """拒绝分支不得留下未决写入、不得新增持仓 / 审计日志。"""
    positions_before = db.query(Position).count()
    logs_before = db.query(AdjustmentLog).count()
    with pytest.raises(ValueError, match=match):
        fn()
    assert not db.new and not db.dirty and not db.deleted, '拒绝分支不得留下未决写入'
    assert db.query(Position).count() == positions_before, '拒绝分支不得建持仓'
    assert db.query(AdjustmentLog).count() == logs_before, '拒绝分支不得写审计日志'


# ── preview：口径正确 + 纯只读 ─────────────────────────────────────────────


def test_preview_derives_quantity_and_cost_from_txns(db, ledger):
    """买入 3700 份 @1.042 + 卖出 1000 份 → 净 2700 份，成本按买入加权。"""
    buy = _mk_txn(db, ledger.id, shares=3700, price_yuan=1.042)
    sell = _mk_txn(db, ledger.id, txn_type='sell', shares=1000, price_yuan=1.1)

    data = svc.preview_rebuild(db, _FAMILY, [buy.id, sell.id])

    assert data['rebuildable'] is True
    assert data['block_reason'] is None
    assert data['txn_count'] == 2
    assert data['symbol'] == _SYMBOL
    assert data['display_name'] == _NAME, '标题用名称，代码只作事实行'
    assert data['ledger_id'] == ledger.id
    assert data['ledger_name'] == '重建-测试账户'
    assert data['net_units'] == pytest.approx(2700.0)
    assert data['avg_price'] == pytest.approx(1.042)
    assert isinstance(data['warnings'], list) and data['warnings']


def test_preview_is_strictly_readonly(db, ledger):
    """预览不建持仓、不改流水、不写审计日志。"""
    t = _mk_txn(db, ledger.id, shares=100)

    svc.preview_rebuild(db, _FAMILY, [t.id])

    assert db.query(Position).count() == 0
    assert db.query(AdjustmentLog).count() == 0
    assert db.query(Transaction).filter_by(id=t.id).one().position_id == _DANGLING_PID


def test_preview_warns_when_no_buy_leg(db, ledger):
    """组内只有送股（无买入腿）→ 份额有、成本恒 0，必须如实告知（否则市值与收益静默偏小）。"""
    t = _mk_txn(db, ledger.id, txn_type='split', shares=100, price_yuan=0)

    data = svc.preview_rebuild(db, _FAMILY, [t.id])

    assert data['rebuildable'] is True
    assert data['net_units'] == pytest.approx(100.0)
    assert data['avg_price'] == 0
    assert any('成本' in w for w in data['warnings'])


def test_preview_warns_when_sibling_txns_not_selected(db, ledger):
    """同账本同标的还有未被承接的买入流水 → 必须提示份额会偏小（最大真实风险）。"""
    chosen = _mk_txn(db, ledger.id, shares=100)
    _mk_txn(db, ledger.id, shares=200)  # 同标的另一条无归属流水，故意不选

    data = svc.preview_rebuild(db, _FAMILY, [chosen.id])

    assert data['rebuildable'] is True
    assert data['net_units'] == pytest.approx(100.0)
    assert any('没有被任何持仓承接' in w and '偏小' in w for w in data['warnings'])


def test_preview_has_no_sibling_warning_when_all_selected(db, ledger):
    """把同标的无归属流水全选上就不该有该提示（否则是噪声，会让人忽略真提示）。"""
    a = _mk_txn(db, ledger.id, shares=100)
    b = _mk_txn(db, ledger.id, shares=200)

    data = svc.preview_rebuild(db, _FAMILY, [a.id, b.id])

    assert not any('没有被任何持仓承接' in w for w in data['warnings'])


# ── #3127：卖出腿没进组时重建会造出「卖完了还持仓」 ───────────────────────


def test_preview_blocks_when_unclaimed_sell_leg_exists(db, ledger):
    """缺码卖腿 + 同标的买腿：重建会留下卖不掉的份额 ⇒ 必须拦下，不是只警告。

    真库原型（#3127，联创转债 #1012）：08-29 导入时买腿带 ``SZ128101``、四条卖腿
    ``symbol`` 为空；09:14 只按买入腿重建出 270 张，10:28 卖腿补码回补后份额不再重算，
    于是「卖完了还挂着 270 张、active」。旧判据只扫悬空流水且按 symbol 字面量比，
    这条卖腿（缺码，且回补后不再悬空）完全看不见，只警告「份额会偏小」——方向还反了。
    """
    buy = _mk_txn(db, ledger.id, shares=100)
    _mk_txn(db, ledger.id, shares=100, symbol=None, txn_type='sell')  # 缺码卖腿，同名

    data = svc.preview_rebuild(db, _FAMILY, [buy.id])

    assert data['rebuildable'] is False
    assert '卖出多于买入' in (data['block_reason'] or '')
    assert '卖不掉' in (data['block_reason'] or '')


def test_preview_blocks_even_when_sell_leg_has_symbol(db, ledger):
    """卖腿已补码（不再悬空）同样要拦：缺口判据不能只认 ``dangling_condition``。"""
    buy = _mk_txn(db, ledger.id, shares=100)
    _mk_txn(db, ledger.id, shares=50, txn_type='sell', position_id=None)

    data = svc.preview_rebuild(db, _FAMILY, [buy.id])

    assert data['rebuildable'] is False
    assert '卖出多于买入' in (data['block_reason'] or '')


def test_preview_warns_not_blocks_when_unclaimed_buy_leg_exists(db, ledger):
    """缺口只有买入腿时只警告：份额偏小用户看得见，且可能是有意分批建仓。"""
    chosen = _mk_txn(db, ledger.id, shares=100)
    _mk_txn(db, ledger.id, shares=200, symbol=None, txn_type='buy')

    data = svc.preview_rebuild(db, _FAMILY, [chosen.id])

    assert data['rebuildable'] is True
    assert any('没有被任何持仓承接' in w and '偏小' in w for w in data['warnings'])


def test_unclaimed_gap_ignores_flows_owned_by_live_position(db, ledger):
    """同账本同标的的**另一条正常持仓**名下流水不算缺口（否则每组合法重建都误报）。

    这里直接调 ``unclaimed_flows`` 而不是 ``preview_rebuild``：本场景存在同名持仓行，
    预览会先被「已有持仓请走回补关联」的既有门禁拦下，走不到缺口判据那一层。
    """
    live = Position(
        ledger_id=ledger.id,
        family_id=_FAMILY,
        symbol='SZ128021',
        name='兄弟转债',
        asset_type='bond',
        quantity=Money.shares_to_min_unit(30),
        avg_price=Money.yuan_to_price_units(120),
        ownership_status='active',
    )
    db.add(live)
    db.flush()
    _mk_txn(
        db, ledger.id, symbol='SZ128021', position_name='兄弟转债', asset_type='bond', shares=30, position_id=live.id
    )
    chosen = _mk_txn(db, ledger.id, symbol='SZ128021', position_name='兄弟转债', asset_type='bond', shares=10)

    flows = unclaimed_flows(db, _FAMILY, ledger.id, [chosen])

    assert flows == []


def test_unclaimed_gap_matches_by_name_across_symbol_forms(db, ledger):
    """裸码与带前缀是同一只（``128021`` / ``SZ128021``）：缺口判据不能按字面量比。"""
    chosen = _mk_txn(db, ledger.id, symbol='SZ128021', position_name='兄弟转债', asset_type='bond', shares=10)
    _mk_txn(db, ledger.id, symbol='128021', position_name='兄弟转债', asset_type='bond', txn_type='sell', shares=4)

    data = svc.preview_rebuild(db, _FAMILY, [chosen.id])

    assert data['rebuildable'] is False


# ── rebuild：正常重建并挂回 ───────────────────────────────────────────────


def test_rebuild_creates_position_and_reattaches_txns(db, ledger):
    """重建后：持仓行新建、份额成本来自流水、流水全部挂到新行、审计两侧快照齐全。"""
    buy = _mk_txn(db, ledger.id, shares=3700, price_yuan=1.042)
    sell = _mk_txn(db, ledger.id, txn_type='sell', shares=1000, price_yuan=1.1)

    data = svc.rebuild_position(db, _FAMILY, [buy.id, sell.id], reason='补建缺失持仓', confirm=True)

    pos = db.query(Position).filter_by(id=data['position_id']).one()
    assert pos.symbol == _SYMBOL
    assert pos.name == _NAME
    assert pos.ledger_id == ledger.id
    assert pos.quantity == Money.shares_to_min_unit(2700)
    assert pos.avg_price == Money.yuan_to_price_units(1.042)
    for t in (buy, sell):
        assert db.query(Transaction).filter_by(id=t.id).one().position_id == pos.id

    log = db.query(AdjustmentLog).filter_by(id=data['log_id']).one()
    assert log.action == svc.ACTION_REBUILD
    assert log.family_id == _FAMILY
    assert log.reason == '补建缺失持仓'
    before = json.loads(log.before_json)
    after = json.loads(log.after_json)
    assert before['txn_position_ids'][str(buy.id)] == _DANGLING_PID
    assert after['position_id'] == pos.id
    assert sorted(after['txn_ids']) == sorted([buy.id, sell.id])


def test_rebuild_requires_strict_confirm(db, ledger):
    """``confirm`` 必须是布尔 ``True``：``1`` / ``'true'`` 一律拒绝且零写入。"""
    t = _mk_txn(db, ledger.id, shares=100)

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [t.id], confirm=1), 'confirm 必须为 true')
    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [t.id], confirm='true'), 'confirm 必须为 true')


# ── 五条拒绝判据 ─────────────────────────────────────────────────────────


def test_rebuild_rejects_net_non_positive(db, ledger):
    """买卖已对冲（净额 0）→ 拒绝：建 0 份额空壳行只是换一种脏数据。"""
    buy = _mk_txn(db, ledger.id, shares=100, price_yuan=1.0)
    sell = _mk_txn(db, ledger.id, txn_type='sell', shares=100, price_yuan=1.0)

    data = svc.preview_rebuild(db, _FAMILY, [buy.id, sell.id])
    assert data['rebuildable'] is False and '净额' in data['block_reason']

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [buy.id, sell.id], confirm=True), '净额')


def test_rebuild_rejects_existing_position_row(db, ledger):
    """同账本已有同标的持仓行 → 拒绝，并指向「回补关联」（两条写路径不能重叠）。"""
    _mk_pos(db, ledger.id, _SYMBOL, 10)
    t = _mk_txn(db, ledger.id, shares=100)

    data = svc.preview_rebuild(db, _FAMILY, [t.id])
    assert data['rebuildable'] is False and '回补关联' in data['block_reason']

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [t.id], confirm=True), '回补关联')


def test_rebuild_rejects_cross_ledger_group(db, ledger, ledger2):
    """组内跨账本 → 拒绝：重建行只能落在一个账本里。"""
    t1 = _mk_txn(db, ledger.id, shares=100)
    t2 = _mk_txn(db, ledger2.id, shares=100)

    data = svc.preview_rebuild(db, _FAMILY, [t1.id, t2.id])
    assert data['rebuildable'] is False and '账本' in data['block_reason']

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [t1.id, t2.id], confirm=True), '账本')


def test_rebuild_rejects_missing_symbol(db, ledger):
    """缺标的代码 → 拒绝，并指向「补全信息」（重建先要知道建哪个持仓）。"""
    t = _mk_txn(db, ledger.id, symbol='', position_name=None, shares=100)

    data = svc.preview_rebuild(db, _FAMILY, [t.id])
    assert data['rebuildable'] is False and '补全信息' in data['block_reason']

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [t.id], confirm=True), '补全信息')


def test_rebuild_rejects_buy_without_price(db, ledger):
    """买入缺成交价 → 派生不出成本，拒绝（``Decimal(str(None))`` 会直接抛在派生里）。"""
    t = _mk_txn(db, ledger.id, shares=100)
    db.query(Transaction).filter_by(id=t.id).one().price = None
    db.flush()

    data = svc.preview_rebuild(db, _FAMILY, [t.id])
    assert data['rebuildable'] is False and '成交价' in data['block_reason']

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [t.id], confirm=True), '成交价')


def test_rebuild_rejects_non_dangling_or_other_family(db, ledger):
    """已挂回现存持仓 / 属于别的家庭 → 整体拒绝（不写任何东西）。"""
    pos = _mk_pos(db, ledger.id, _SYMBOL, 10)
    attached = _mk_txn(db, ledger.id, position_id=pos.id, shares=1)
    other = _mk_txn(db, ledger.id, family_id=_OTHER_FAMILY, shares=1)

    with pytest.raises(ValueError, match='并非悬空'):
        svc.preview_rebuild(db, _FAMILY, [attached.id])
    with pytest.raises(ValueError, match='并非悬空'):
        svc.preview_rebuild(db, _FAMILY, [other.id])


# ── 无归属流水（#3126）：可重建，但准入不放松 ─────────────────────────────
# 前端死胡同弹窗（owner 2026-11-19 截图）的另一半：字段齐全的无归属组既补不了字段
# （字段已齐），又重建不了（`_load_dangling_by_ids` 默认只认悬空），只剩删除。放开重建
# 后这三条用例各钉一半：能建的那一半、以及**不该建**的两条边界（同标的已有持仓 /
# 净额 ≤ 0）——后者仍必须给出可执行原因，而不是让界面上的按钮点了就红。


def test_unowned_group_rebuildable_when_net_positive(db, ledger):
    """无归属买入（position_id 为空）→ 可重建；撤销后回到「无归属」（NULL）而非旧悬空 id。"""
    buy = _mk_txn(db, ledger.id, position_id=None, shares=100, price_yuan=2.0)

    data = svc.preview_rebuild(db, _FAMILY, [buy.id])
    assert data['rebuildable'] is True and data['block_reason'] is None
    assert data['net_units'] == 100
    assert data['avg_price'] == 2.0

    built = svc.rebuild_position(db, _FAMILY, [buy.id], confirm=True)
    pos = db.query(Position).filter_by(id=built['position_id']).one()
    assert pos.symbol == _SYMBOL and pos.quantity == Money.shares_to_min_unit(100)
    assert db.query(Transaction).filter_by(id=buy.id).one().position_id == pos.id

    svc.undo_rebuild(db, _FAMILY, built['log_id'])
    assert db.query(Position).filter_by(id=pos.id).first() is None
    # 关键：还原成 None（无归属），不是还原成任何「悬空」持仓 id
    assert db.query(Transaction).filter_by(id=buy.id).one().position_id is None


def test_unowned_rebuild_blocks_when_same_symbol_position_exists(db, ledger):
    """同账本已有同标的持仓行 → 拒绝，且原因指向**夜间回填**而不是「回补关联」。

    「回补关联」对无归属行一律 400（`_load_dangling_by_ids` 默认只认悬空），把这条
    文案写给 unowned 用户等于给一条点了就红的路——故断言它不出现。
    """
    _mk_pos(db, ledger.id, _SYMBOL, 10)
    buy = _mk_txn(db, ledger.id, position_id=None, shares=100)

    data = svc.preview_rebuild(db, _FAMILY, [buy.id])
    assert data['rebuildable'] is False
    assert '夜间回填' in data['block_reason']
    assert '回补关联' not in data['block_reason']

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [buy.id], confirm=True), '夜间回填')


def test_unowned_rebuild_rejects_net_non_positive(db, ledger):
    """无归属卖出（净额 ≤ 0）→ 拒绝：建出来只是 0 份额空壳，只能删除。"""
    sell = _mk_txn(db, ledger.id, position_id=None, txn_type='sell', shares=100)

    data = svc.preview_rebuild(db, _FAMILY, [sell.id])
    assert data['rebuildable'] is False and '净额' in data['block_reason']

    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [sell.id], confirm=True), '净额')


# ── undo：可撤销 / 幂等留痕 / 期间被改过则跳过 ─────────────────────────────


def test_undo_restores_dangling_state_and_deletes_position(db, ledger):
    """撤销后：流水回到悬空、新持仓删除、追加一条撤销日志。"""
    buy = _mk_txn(db, ledger.id, shares=100)
    data = svc.rebuild_position(db, _FAMILY, [buy.id], confirm=True)
    pid = data['position_id']

    result = svc.undo_rebuild(db, _FAMILY, data['log_id'])

    assert result['restored'] == 1 and result['skipped'] == 0
    assert db.query(Position).filter_by(id=pid).first() is None
    assert db.query(Transaction).filter_by(id=buy.id).one().position_id == _DANGLING_PID
    assert db.query(AdjustmentLog).filter_by(action=svc.ACTION_REBUILD_UNDO).count() == 1


def test_undo_skips_when_position_changed(db, ledger):
    """期间补录了卖出（份额变了）→ 跳过并给原因，绝不抹掉后来的业务事实。"""
    buy = _mk_txn(db, ledger.id, shares=100)
    data = svc.rebuild_position(db, _FAMILY, [buy.id], confirm=True)
    pos = db.query(Position).filter_by(id=data['position_id']).one()
    pos.quantity = Money.shares_to_min_unit(50)
    db.flush()

    result = svc.undo_rebuild(db, _FAMILY, data['log_id'])

    assert result['skipped'] == 1 and result['restored'] == 0
    assert '已被改动' in result['skip_reason']
    assert db.query(Position).filter_by(id=data['position_id']).first() is not None
    assert db.query(Transaction).filter_by(id=buy.id).one().position_id == data['position_id']


def test_undo_skips_when_position_gone(db, ledger):
    """持仓已被删除 → 跳过（幂等）：重复撤销不抛错、数据不再变化，但仍留痕。"""
    buy = _mk_txn(db, ledger.id, shares=100)
    data = svc.rebuild_position(db, _FAMILY, [buy.id], confirm=True)
    db.delete(db.query(Position).filter_by(id=data['position_id']).one())
    db.flush()

    result = svc.undo_rebuild(db, _FAMILY, data['log_id'])

    assert result['skipped'] == 1 and '已不存在' in result['skip_reason']
    assert db.query(AdjustmentLog).filter_by(action=svc.ACTION_REBUILD_UNDO).count() == 1


def test_undo_rejects_foreign_or_wrong_log(db, ledger):
    """只能撤销本家庭的 ``dangling_ref_rebuild`` 日志；别的 action / 别的家庭一律拒绝。"""
    buy = _mk_txn(db, ledger.id, shares=100)
    data = svc.rebuild_position(db, _FAMILY, [buy.id], confirm=True)

    with pytest.raises(ValueError, match='撤销记录不存在'):
        svc.undo_rebuild(db, _OTHER_FAMILY, data['log_id'])

    other_log = AdjustmentLog(family_id=_FAMILY, action='dangling_ref_enrich', before_json='[]', after_json='[]')
    db.add(other_log)
    db.flush()
    with pytest.raises(ValueError, match='撤销记录不存在'):
        svc.undo_rebuild(db, _FAMILY, other_log.id)


# ── 批量：预览 / 写入 / 撤销 ───────────────────────────────────────────────
# 真库 rebuild 阶段实测 90 组（2026-11-14）：逐组点 = 180 次往返，组与组之间用户没有
# 任何决策点。批量只把往返压成 2 次，**校验强度一条不降**——写入侧仍逐组重新 plan。


def _two_rebuildable_groups(db, ledger, ledger2):
    """两个可重建的悬空组（不同账本、不同标的），批量用例共用。"""
    a = _mk_txn(db, ledger.id, shares=100)
    b = _mk_txn(db, ledger2.id, symbol='SZ159915', position_name='创业板', shares=200)
    return [a.id], [b.id]


def test_preview_batch_enumerates_all_groups_and_is_readonly(db, ledger, ledger2):
    """批量预览枚举**全部**悬空组：可重建的给将建出的持仓，不可重建的照常返回并带原因。"""
    ok_a, ok_b = _two_rebuildable_groups(db, ledger, ledger2)
    blocked = _mk_txn(db, ledger.id, symbol='', position_name=None, shares=50)

    data = svc.preview_rebuild_batch(db, _FAMILY)

    assert data['group_count'] == 3
    assert data['rebuildable_count'] == 2
    assert data['blocked_count'] == 1
    assert data['txn_count'] == 2, '流水合计只算可重建组，与「将重建 N 组」同一范围'
    by_ids = {tuple(g['transaction_ids']): g for g in data['groups']}
    assert by_ids[tuple(ok_a)]['ledger_name'] == '重建-测试账户'
    assert by_ids[tuple(ok_b)]['ledger_name'] == '重建-第二账户'
    assert by_ids[tuple(ok_b)]['net_units'] == pytest.approx(200.0)
    assert by_ids[(blocked.id,)]['rebuildable'] is False
    assert by_ids[(blocked.id,)]['block_reason']
    # 纯只读：不建持仓、不写审计日志、不动流水归属
    assert db.query(Position).count() == 0
    assert db.query(AdjustmentLog).count() == 0
    assert db.query(Transaction).filter_by(id=blocked.id).one().position_id == _DANGLING_PID


def test_preview_batch_is_scoped_to_family(db, ledger):
    """别的家庭的悬空流水不进本家庭的批量预览（分组口径与 ``/dangling-refs/`` 同源）。"""
    _mk_txn(db, ledger.id, family_id=_OTHER_FAMILY, shares=100)

    data = svc.preview_rebuild_batch(db, _FAMILY)

    assert data['group_count'] == 0
    assert data['groups'] == []


def test_rebuild_batch_requires_strict_confirm(db, ledger):
    """``confirm`` 必须是布尔 ``True``：``1`` / ``'true'`` 一律拒绝且零写入。"""
    ids, _ = _two_rebuildable_groups(db, ledger, ledger)

    _assert_rejected(db, lambda: svc.rebuild_batch(db, _FAMILY, [ids], confirm=1), 'confirm 必须为 true')
    _assert_rejected(db, lambda: svc.rebuild_batch(db, _FAMILY, [ids], confirm='true'), 'confirm 必须为 true')


def test_rebuild_batch_rebuilds_every_group(db, ledger, ledger2):
    """整批可重建 → 每组各建一行持仓、各一条审计日志，``log_ids`` 可整批撤销。"""
    ids_a, ids_b = _two_rebuildable_groups(db, ledger, ledger2)

    data = svc.rebuild_batch(db, _FAMILY, [ids_a, ids_b], reason='批量补建', confirm=True)

    assert len(data['rebuilt']) == 2
    assert data['skipped'] == []
    assert len(data['log_ids']) == 2
    assert db.query(Position).count() == 2
    for txn_ids, rebuilt in zip((ids_a, ids_b), data['rebuilt']):
        pos = db.query(Position).filter_by(id=rebuilt['position_id']).one()
        assert db.query(Transaction).filter_by(id=txn_ids[0]).one().position_id == pos.id
    assert db.query(AdjustmentLog).filter_by(action=svc.ACTION_REBUILD).count() == 2


def test_rebuild_batch_skips_blocked_group_and_reports_reason(db, ledger):
    """一组脏数据不卡住整批：不可重建的组进 ``skipped`` 并给后端原话原因，其余照常建成。"""
    ok_ids, _ = _two_rebuildable_groups(db, ledger, ledger)
    blocked = _mk_txn(db, ledger.id, symbol='', position_name=None, shares=50)

    data = svc.rebuild_batch(db, _FAMILY, [ok_ids, [blocked.id]], confirm=True)

    assert len(data['rebuilt']) == 1
    assert len(data['skipped']) == 1
    skip = data['skipped'][0]
    assert skip['transaction_ids'] == [blocked.id]
    assert '补全信息' in skip['reason']
    assert db.query(Transaction).filter_by(id=blocked.id).one().position_id == _DANGLING_PID, '被跳过的组不得被动过'


def test_rebuild_batch_skips_group_no_longer_dangling(db, ledger):
    """预览之后别处已把它修好（不再悬空）→ 跳过并说明，不重复挂一次。"""
    pos = _mk_pos(db, ledger.id, _SYMBOL, 10)
    attached = _mk_txn(db, ledger.id, position_id=pos.id, shares=1)
    good = _mk_txn(db, ledger.id, symbol='SZ159915', position_name='创业板', shares=100)

    data = svc.rebuild_batch(db, _FAMILY, [[good.id], [attached.id]], confirm=True)

    assert len(data['rebuilt']) == 1
    assert '并非悬空' in data['skipped'][0]['reason']
    assert db.query(Transaction).filter_by(id=attached.id).one().position_id == pos.id


def test_normalize_groups_rejects_empty_and_oversized():
    """组列表本身要能被机器校验：空、组数超限、流水总数超限都在写之前拒绝。"""
    with pytest.raises(ValueError, match='没有选中'):
        svc._normalize_groups([])
    with pytest.raises(ValueError, match='没有选中'):
        svc._normalize_groups(None)
    with pytest.raises(ValueError, match=f'最多重建 {svc.MAX_BATCH_GROUPS} 组'):
        svc._normalize_groups([[i] for i in range(svc.MAX_BATCH_GROUPS + 1)])
    with pytest.raises(ValueError, match=f'最多处理 {svc.MAX_BATCH_TXN_IDS} 条'):
        svc._normalize_groups([list(range(i * 11, i * 11 + 11)) for i in range(svc.MAX_BATCH_GROUPS)])


def test_undo_rebuild_batch_restores_all_groups(db, ledger, ledger2):
    """整批撤销：两行持仓都删掉、流水都回到悬空；重复撤销幂等留痕。"""
    ids_a, ids_b = _two_rebuildable_groups(db, ledger, ledger2)
    built = svc.rebuild_batch(db, _FAMILY, [ids_a, ids_b], confirm=True)

    data = svc.undo_rebuild_batch(db, _FAMILY, built['log_ids'])

    assert data['restored'] == 2 and data['skipped'] == 0
    assert db.query(Position).count() == 0
    for txn_ids in (ids_a, ids_b):
        assert db.query(Transaction).filter_by(id=txn_ids[0]).one().position_id == _DANGLING_PID

    again = svc.undo_rebuild_batch(db, _FAMILY, built['log_ids'])
    assert again['restored'] == 0 and again['skipped'] == 2
    assert all(r['skip_reason'] for r in again['results'])


def test_undo_rebuild_batch_keeps_going_after_one_skipped(db, ledger, ledger2):
    """一条期间被改过只跳过那一条，其余照常回滚——撤销是「把能退的退掉」，不是全或无。"""
    ids_a, ids_b = _two_rebuildable_groups(db, ledger, ledger2)
    built = svc.rebuild_batch(db, _FAMILY, [ids_a, ids_b], confirm=True)
    touched = db.query(Position).filter_by(id=built['rebuilt'][1]['position_id']).one()
    touched.quantity = Money.shares_to_min_unit(7)
    db.flush()

    data = svc.undo_rebuild_batch(db, _FAMILY, built['log_ids'])

    assert data['restored'] == 1 and data['skipped'] == 1
    assert len(data['results']) == 2
    assert db.query(Position).filter_by(id=built['rebuilt'][1]['position_id']).first() is not None
    assert db.query(Position).filter_by(id=built['rebuilt'][0]['position_id']).first() is None


def test_undo_rebuild_batch_rejects_foreign_log_ids(db, ledger):
    """别的家庭的日志只跳过不抛整批错误：results 里逐条给原因，其余不受影响。"""
    ids_a, _ = _two_rebuildable_groups(db, ledger, ledger)
    built = svc.rebuild_batch(db, _FAMILY, [ids_a], confirm=True)

    data = svc.undo_rebuild_batch(db, _OTHER_FAMILY, built['log_ids'])

    assert data['restored'] == 0 and data['skipped'] == 1
    assert '撤销记录不存在' in data['results'][0]['skip_reason']


# ── 标的身份闸门（2026-11-15：293 条 114 个标的被写成同一代码后又被当成一组重建） ──


def test_rebuild_rejects_batch_mixing_multiple_products(db, ledger):
    """一批流水若分属多个标的，重建会把它们合成同一条持仓行。

    symbol 一致不足以证明同一标的：真库 2026-11-15 那 293 条被补全写成同一个
    symbol，按 symbol 判就会把 114 个标的的历史并成一只债的持仓。
    """
    pos_a = _mk_pos(db, ledger.id, 'SZ127078', 1.0)
    pos_b = _mk_pos(db, ledger.id, 'SH110074', 1.0)
    _mk_txn(db, ledger.id, position_id=pos_a.id, symbol='SZ127078', position_name='优彩转债')
    _mk_txn(db, ledger.id, position_id=pos_b.id, symbol='SH110074', position_name='精达转债')
    t1 = _mk_txn(db, ledger.id, symbol='127078', position_name='优彩转债')
    t2 = _mk_txn(db, ledger.id, symbol='127078', position_name='精达转债')

    def call():
        return svc.plan_rebuild(db, _FAMILY, [t1.id, t2.id])

    plan = call()
    assert plan['rebuildable'] is False
    assert '2 个不同标的' in plan['block_reason']
    # 写入路径复用同一份 plan：预览说不可重建，真写也必须拒绝且不留痕
    _assert_rejected(db, lambda: svc.rebuild_position(db, _FAMILY, [t1.id, t2.id], confirm=True), '不同标的')


def test_rebuild_accepts_mixed_symbol_forms_of_same_fund(db, ledger):
    """组内同时有 ``011341`` 与旧写法 ``SZ011341``：身份键相同，不是「含多个标的」。

    旧 ``_resolve_symbol_and_name`` 按字面量收集 symbol 得到两个值，把同标的组判成
    「这批流水含多个标的」拒绝（真库 2026-12-19）；建出的持仓必须落规范写法。
    """
    name = '博时战略新材料主题混合C'
    buy = _mk_txn(
        db,
        ledger.id,
        symbol='SZ011341',
        position_name=name,
        asset_type='fund',
        shares=100,
        price_yuan=1.2,
    )
    buy2 = _mk_txn(
        db,
        ledger.id,
        symbol='011341',
        position_name=name,
        asset_type='fund',
        shares=50,
        price_yuan=1.0,
    )

    plan = svc.public_plan(svc.plan_rebuild(db, _FAMILY, [buy.id, buy2.id]))

    assert plan['rebuildable'] is True
    assert plan['symbol'] == '011341'
    result = svc.rebuild_position(db, _FAMILY, [buy.id, buy2.id], confirm=True)
    db.flush()
    pos = db.query(Position).filter(Position.id == result['position_id']).one()
    assert pos.symbol == '011341'
    assert pos.symbol_norm == 'OTC:011341'
