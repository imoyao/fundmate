# -*- coding: utf-8 -*-
"""持仓写路径**不再**维护自选（#3855：停用「持仓即自选」）。

口径：买入 / 快照导入 / 重算 / 卖出四条写路径都不得创建或改写 `watchlist` 行——
自选是**用户主动选择的清单**，不该被记账动作灌满。

保留项（本文件不覆盖，另有既有用例）：
- `ensure_watchlist_for_positions` / `reconcile_watchlist_status` 作为**服务层工具**
  仍然可用（`WATCHLIST_AUTO_FROM_POSITIONS=1` 的回滚路径与显式调用方使用）；
  原 `/api/watchlist/holding-gaps/`、`/api/watchlist/reconcile/` 端点与缺口横幅已下线；
- 需要恢复旧行为时置 `WATCHLIST_AUTO_FROM_POSITIONS=1`（见 `services/watchlist/watchlist_auto_join.py`）。
"""

from datetime import date, datetime

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.domains.watchlist.models import WatchlistItem
from app.services.position.position_service import PositionService


def _ledger(db, ledger_id=1, name='测试账户', ledger_type='stock'):
    row = Ledger(id=ledger_id, name=name, ledger_type=ledger_type, family_id=1)
    db.add(row)
    db.flush()
    return row


def _buy(db, symbol='SH600519', quantity=100, avg_price=10, ledger_id=1):
    return PositionService.process_buy_or_deposit(
        db,
        {
            'symbol': symbol,
            'name': '贵州茅台',
            'asset_type': 'stock',
            'quantity': quantity,
            'avg_price': avg_price,
            'ledger_id': ledger_id,
            'account_name': '测试账户',
            'family_id': 1,
            'trade_date': datetime(2026, 5, 1),
            'confirm_date': date(2026, 5, 1),
        },
    )


def test_buy_does_not_create_watchlist_item(db):
    """买入建仓不再顺带创建自选行。"""
    _ledger(db)
    pos = _buy(db)
    assert pos is not None
    assert db.query(WatchlistItem).count() == 0, '买入不得自动创建自选'


def test_snapshot_import_does_not_create_watchlist_item(db):
    """持仓快照导入（E 账户等）不再顺带创建自选行。"""
    _ledger(db, name='基金E账户', ledger_type='e_account')
    pos = PositionService.upsert_from_holding(
        db,
        {
            'symbol': '012345',
            'name': '示例红利优选混合A',
            'asset_type': 'fund',
            'ledger_id': 1,
            'account_name': '基金E账户',
            'quantity': 10000.0,
            'avg_price': 1.2345,
            'current_price': 1.2345,
            'snapshot_date': date(2026, 8, 12),
            'currency': 'CNY',
            'source': 'e_account_holding',
            'family_id': 1,
        },
    )
    assert pos is not None
    assert db.query(WatchlistItem).count() == 0, '快照导入不得自动创建自选'


def test_sell_does_not_demote_watchlist_item(db):
    """卖出不再改写自选状态：用户手工加的自选行保持原样（既不被降级也不被删除）。"""
    _ledger(db)
    pos = _buy(db)
    item = WatchlistItem(
        symbol='SH600519',
        name='贵州茅台',
        family_id=1,
        asset_type='stock',
        venue='EXCHANGE',
        status='HOLDING',
    )
    db.add(item)
    db.flush()
    item_id = item.id

    PositionService.process_sell_or_withdraw(
        db,
        {
            'position_id': pos.id,
            'quantity': 100,
            'avg_price': 10,
            'op_type': 'sell',
            'fee': 0,
            'trade_date': datetime(2026, 6, 1),
            'confirm_date': date(2026, 6, 1),
            'family_id': 1,
            'asset_type': 'stock',
        },
        skip_lot_check=True,
    )

    row = db.query(WatchlistItem).filter(WatchlistItem.id == item_id).first()
    assert row is not None, '卖出不得删掉用户的自选行'
    assert row.status == 'HOLDING', '写路径不再改写自选状态（状态由读时派生）'


def test_recompute_does_not_recreate_watchlist_item(db):
    """按流水重算持仓不再顺带创建自选行。"""
    _ledger(db)
    pos = _buy(db)
    assert db.query(WatchlistItem).count() == 0

    PositionService.recompute_position_from_transactions(db, pos.id)
    assert db.query(Transaction).count() >= 1  # 流水在（买入落了一条）
    assert db.query(WatchlistItem).count() == 0, '重算不得自动创建自选'


def test_gate_off_by_default_and_restorable(db, monkeypatch):
    """开关语义（默认关 / 置 1 恢复）钉在**唯一的 choke point** `_silent_ensure_watchlist` 上。

    为什么直接调它而不只断言买入后的计数：买入是「关掉之后行为变了」的**结果**，
    而这里是「开关本身有没有用」的**判据**——回滚路径本身也要有判据，
    否则「能一行回滚」只是一句声称。
    """
    _ledger(db)
    _buy(db)
    from app.services.position.position_service import _silent_ensure_watchlist

    _silent_ensure_watchlist(db, 1, 'SH600519')
    db.flush()
    assert db.query(WatchlistItem).count() == 0, '默认关闭：不得补自选行'

    monkeypatch.setenv('WATCHLIST_AUTO_FROM_POSITIONS', '1')
    _silent_ensure_watchlist(db, 1, 'SH600519')
    db.flush()
    assert db.query(WatchlistItem).count() == 1, '置 1 后应恢复「持仓即自选」'
