# -*- coding: utf-8 -*-
"""D98 / #3039 阶段 A：收益日历 `net_worth` 纳入现金腿 + 去掉 `+ Σrealized`。

四组判据（`docs/spec/net-worth-caliber.md` §5）：

1. **卖出买 100 涨到 120 后 net_worth = 120**（去掉 `+ realaled` 的根因用例）；
2. **现金只算一次**：8 个账本共享同一现金账本 ⇒ 家庭 `net_worth` 只含该现金一次
   （禁止展开 `linked_cash_ledger_id`）；
3. **缺数据不冒充**：没有任何现金行时 `rate` / `range_rate` 返回 `None` 而非 `0`；
4. **不双计**：`daily_pnl` 的 `level` 公式独立，不因 `net_worth` 改动而变。

5. 现金余额按 `asset_value_events` as-of 回放（补录历史事件后历史日期相应变化）。
"""

import datetime as dt

import pytest

from app.core.asset_types import MAJOR_CATEGORY_CASH
from app.core.money import Money
from app.domains.assets.models import Asset, AssetValueEvent
from app.domains.funds.models import DailyWorth
from app.services.pnl.pnl_calendar import build_daily_pnl_series


def _add_nav(db, fund_code, day, nav):
    db.add(DailyWorth(fund_code=fund_code, date=day, unit_nav=nav))
    db.commit()


def _cash(db, amount=0.0, start=dt.date(2020, 1, 1), ledger_id=None, name='现金'):
    asset = Asset(
        family_id=1,
        ledger_id=ledger_id,
        major_category=MAJOR_CATEGORY_CASH,
        name=name,
        amount=Money.yuan_to_cents(amount),
        currency='CNY',
        status='active',
        start_date=start,
    )
    db.add(asset)
    db.commit()
    return asset


def _worth_of(result, day):
    return next((d['net_worth'] for d in result['days'] if d['date'] == day.isoformat()), 'NO_ROW')


def _row_of(result, day):
    return next((d for d in result['days'] if d['date'] == day.isoformat()), None)


# ── 判据 1：卖出后的净资产必须保住本金（去掉 `+ Σrealized` 的根因）──────────────


def test_卖出后净资产保住本金(db, make_position, make_transaction):
    """买 100 元 → 涨到 120 → 卖出 ⇒ `net_worth` 是 120（现金），不是 20（realized）。

    旧口径 `Σ市值 + Σrealized`：卖出日市值归零、只剩 realized 20 ⇒ 净资产"暴跌"
    100 元 —— #3039 的 2021 +1,971.41% 就是这么来的（分母塌陷）。
    现金余额用一条 `+120` 的 `asset_value_events` 表示卖出回款。
    """
    d1, d2, d3 = dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)
    pos = make_position(symbol='000001', name='测试基金', quantity=100, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=100,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    # 涨到 1.2 后清仓（卖出 100 份 @1.2 ⇒ 回款 120 进现金）
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='sell',
        quantity=100,
        price=1.2,
        confirm_date=d3,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', d2, 1.2)
    asset = _cash(db, amount=0.0)
    db.add(
        AssetValueEvent(
            family_id=1,
            asset_id=asset.id,
            effective_date=d3,
            delta=Money.yuan_to_cents(120.0),
            kind='adjustment',
            client_token='sell-proceeds-d3',
        )
    )
    db.commit()

    result = build_daily_pnl_series(db, 1, d1.isoformat(), d3.isoformat())

    # 卖出前：持仓市值 120 + 现金 0 = 120
    assert _worth_of(result, d2) == pytest.approx(120.0, abs=0.01)
    # 清仓日：持仓市值 0 + 现金 120 = 120（不是只剩 realized 20）
    assert _worth_of(result, d3) == pytest.approx(120.0, abs=0.01)


# ── 判据 2：现金只算一次（禁止展开 linked_cash_ledger_id）────────────────────


def test_现金只算一次_不展开关联现金账本(db, make_position, make_transaction):
    """8 个账本共享同一现金账本 ⇒ 家庭 `net_worth` 只含该现金**一次**。

    `linked_cash_ledger_id` 是展示 / 导航语义（`net-worth-caliber.md` §3.2 的核心禁令）。
    """
    from app.domains.ledgers.models import Ledger

    cash_ledger = Ledger(name='共享现金账本', ledger_type='bank', family_id=1)
    db.add(cash_ledger)
    db.commit()
    _cash(db, amount=50000.0, ledger_id=cash_ledger.id, name='活期')

    # 8 个账本都指向这个现金账本
    for i in range(8):
        db.add(
            Ledger(
                name=f'证券账户{i}',
                ledger_type='stock',
                family_id=1,
                linked_cash_ledger_id=cash_ledger.id,
            )
        )
    db.commit()

    d1 = dt.date(2026, 1, 5)
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', dt.date(2026, 1, 6), 1.0)

    result = build_daily_pnl_series(db, 1, d1.isoformat(), '2026-01-06')

    # 持仓市值 1000 + 现金 50000 = 51000（不是 1000 + 50000×8）
    assert _worth_of(result, d1) == pytest.approx(51000.0, abs=0.01)


# ── 判据 3：缺数据不冒充（没有现金行 ⇒ rate / range_rate = None）──────────────


def test_没有现金行时收益率为None而非零(db, make_position, make_transaction):
    """现金行 0 行 ⇒ 分母缺一块 ⇒ `rate` / `range_rate` 必须是 None，不是 0.00%。"""
    d1, d2 = dt.date(2026, 1, 5), dt.date(2026, 1, 6)
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', d2, 1.1)

    result = build_daily_pnl_series(db, 1, d1.isoformat(), d2.isoformat())

    row = _row_of(result, d2)
    assert row['daily_pnl'] == pytest.approx(100.0, abs=0.01)
    assert row['rate'] is None, f'没有现金行时必须 None（不造分母），实得 {row["rate"]}'
    assert result['range_rate'] is None


def test_有现金行时收益率照常出数(db, make_position, make_transaction):
    """对照组：现金行存在（0 余额也算「已知」）⇒ `rate` 照常算得出 10%。

    区间取 1/6 起的单日：区间基准日是 1/5（当天已有持仓，净资产可算）。
    """
    d0, d1, d2 = dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d0,
        symbol='000001',
    )
    _add_nav(db, '000001', d0, 1.0)
    _add_nav(db, '000001', d1, 1.1)
    _add_nav(db, '000001', d2, 1.1)
    _cash(db, amount=0.0)

    result = build_daily_pnl_series(db, 1, d1.isoformat(), d2.isoformat())

    row = _row_of(result, d1)
    assert row['rate'] == pytest.approx(10.0, abs=0.01)
    assert result['range_rate'] == pytest.approx(10.0, abs=0.01)


# ── 判据 4：`daily_pnl` 的 level 公式独立，不因 net_worth 改动而变 ─────────────


def test_净资产改动不影响当日盈亏(db, make_position, make_transaction):
    """`daily_pnl` 仍按 `市值 − 成本 + realized − fee` 算，加现金行不改它。"""
    d1, d2 = dt.date(2026, 1, 5), dt.date(2026, 1, 6)
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', d2, 1.1)

    before = _row_of(build_daily_pnl_series(db, 1, d1.isoformat(), d2.isoformat()), d2)['daily_pnl']

    _cash(db, amount=50000.0)
    after = _row_of(build_daily_pnl_series(db, 1, d1.isoformat(), d2.isoformat()), d2)['daily_pnl']

    assert before == after == pytest.approx(100.0, abs=0.01), '现金不进 daily_pnl'


# ── 现金余额 as-of 回放（asset_value_events）──────────────────────────────────


def test_现金余额按事件回放历史(db, make_position, make_transaction):
    """历史某日的余额 = `amount − Σ(delta | effective_date > d)`。"""
    d1, d2, d3 = dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)
    asset = _cash(db, amount=1200.0, start=dt.date(2026, 1, 1))
    # 1/6 有一笔 +200 的变动（当前 1200 里含它）
    db.add(
        AssetValueEvent(
            family_id=1,
            asset_id=asset.id,
            effective_date=d2,
            delta=Money.yuan_to_cents(200.0),
            kind='adjustment',
            client_token='cash-leg-test-1',
        )
    )
    db.commit()
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', d2, 1.0)
    _add_nav(db, '000001', d3, 1.0)

    result = build_daily_pnl_series(db, 1, d1.isoformat(), d3.isoformat())

    # 1/5：1200 − 200 = 1000（+ 持仓市值 1000 = 2000）
    assert _worth_of(result, d1) == pytest.approx(2000.0, abs=0.01)
    # 1/6：1200（+ 1000 = 2200）
    assert _worth_of(result, d2) == pytest.approx(2200.0, abs=0.01)


def test_现金起账日之前的分母不可知(db, make_position, make_transaction):
    """`start_date` 晚于持仓日 ⇒ 该日余额不可知（D100：不猜），`rate` 回 None。"""
    d1, d2, d3 = dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', d2, 1.1)
    _add_nav(db, '000001', d3, 1.2)
    _cash(db, amount=5000.0, start=d3)  # 起账日在区间末

    result = build_daily_pnl_series(db, 1, d1.isoformat(), d3.isoformat())

    # 1/6 的 rate 分母是 1/5 的净资产，而 1/5 早于起账日 ⇒ 不可知
    assert _row_of(result, d2)['rate'] is None
    # 区间基准日（d1 的前一天）也早于起账日 ⇒ range_rate 也是 None
    assert result['range_rate'] is None
    # 起账日之后（d3）的 rate 分母是 d2，仍早于起账日 ⇒ 也是 None
    assert _row_of(result, d3)['rate'] is None


# ── 变异探针：把现金腿去掉，以上判据必须转红 ─────────────────────────────────


def test_探针_去掉现金腿后判据转红(db, make_position, make_transaction, monkeypatch):
    """把 `cash_leg_for_scope` 换成「永远 None」的假腿 ⇒ 判据 1 / 3 必须转红。

    变异探针是「这条判据真的在判」的证明（不是跑绿了就算）。
    """
    from app.services.pnl import pnl_calendar as cal

    d1, d2 = dt.date(2026, 1, 5), dt.date(2026, 1, 6)
    pos = make_position(symbol='000001', name='测试基金', quantity=100, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=100,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', d2, 1.2)
    _cash(db, amount=1000.0)

    good = build_daily_pnl_series(db, 1, d1.isoformat(), d2.isoformat())
    # 市值 120 + 现金 1000 = 1120
    assert _worth_of(good, d2) == pytest.approx(1120.0, abs=0.01)

    monkeypatch.setattr(cal, 'cash_leg_for_scope', lambda *a, **k: None)
    # 上一次调用已把物化行落库（旧口径的净资値）——先作废，否则读缓存看不到变异
    from app.services.pnl import pnl_snapshot_store as _store

    _store.purge_all(db)
    db.commit()
    bad = build_daily_pnl_series(db, 1, d1.isoformat(), d2.isoformat())
    # 现金腿缺席 ⇒ 只剩市值 120（差了整整 1000 元），判据确实在判
    assert _worth_of(bad, d2) == pytest.approx(120.0, abs=0.01)
    assert _worth_of(good, d2) != _worth_of(bad, d2), '去掉现金腿后判据必须转红'
