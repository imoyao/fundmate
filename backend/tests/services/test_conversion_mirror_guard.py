# -*- coding: utf-8 -*-
"""转换提交的「同额反向流水」预检回归网（022365 事故，2026-12-04）。

事故形态：导入把 2025-12-09 的「转换转出 295 份」记成 `buy`，用户随后又手工补录
同一笔转换（`sell 295 份`），两条恰好抵消、全程无提示。本组用例钉住：

1. 命中即拦（409），且 detail 指向冲突流水，用户能定位；
2. 存量流水 `trade_date` 带时分秒也必须命中（`func.date` 归一，不是字符串比较）；
3. 份额不等 / 超出窗口 / 不同标的，一律放行 —— 这些是正常调仓，不能误伤。
"""

from datetime import date, datetime

import pytest

from app.core.exceptions import SBException
from app.services.common.conversion_duplicate_guard import assert_no_mirror_buy, find_mirror_buy

TRADE_DATE = date(2026, 10, 15)


def _seed(db, make_position, make_transaction, *, qty=295.0, trade_date=None, symbol='022365'):
    """建持仓 + 一条买入流水（模拟「转换转出被记成买入」）。"""
    pos = make_position(
        symbol=symbol,
        name='永赢科技智选混合C',
        asset_type='fund',
        account_name='支付宝',
        quantity=1000,
        avg_price=3.6,
        current_price=3.67,
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=qty,
        price=3.6736,
        symbol=symbol,
        # asset_type 必须给：缺了会让 symbol_norm 退化成 NO_VENUE:xxx，与持仓的
        # OTC:xxx 不是同一身份（生产写入路径均显式传，夹具须同构）
        asset_type='fund',
        trade_date=trade_date or datetime(2026, 10, 15, 15, 0),
        confirm_date=TRADE_DATE,
    )
    return pos


def test_mirror_buy_blocks_submit(db, make_position, make_transaction):
    """同日、同标的、份额相同的买入存在 ⇒ 409，且 detail 能定位到那一笔。"""
    pos = _seed(db, make_position, make_transaction)

    with pytest.raises(SBException) as exc:
        assert_no_mirror_buy(db, 1, pos, TRADE_DATE, 295)

    assert exc.value.status_code == 409
    assert exc.value.detail.get('mirror_transaction_id')
    assert '同标的' in exc.value.message


def test_dirty_datetime_still_matches(db, make_position, make_transaction):
    """存量流水 trade_date 带时分秒（脏值形态）也必须命中。"""
    pos = _seed(
        db,
        make_position,
        make_transaction,
        trade_date=datetime(2026, 10, 15, 0, 0, 0),
    )

    hit = find_mirror_buy(
        db,
        family_id=1,
        ledger_id=pos.ledger_id,
        symbol_norm=pos.symbol_norm,
        trade_date=TRADE_DATE,
        out_qty_units=2950000,
    )
    assert hit is not None


def test_different_quantity_not_blocked(db, make_position, make_transaction):
    """份额不等 = 正常的两笔业务（或分次转换），不拦。"""
    pos = _seed(db, make_position, make_transaction, qty=200.0)

    assert_no_mirror_buy(db, 1, pos, TRADE_DATE, 295)


def test_outside_window_not_blocked(db, make_position, make_transaction):
    """超出 ±1 天窗口 = 与本次转换无关，不拦。"""
    pos = _seed(db, make_position, make_transaction, trade_date=datetime(2026, 10, 9, 15, 0))

    assert_no_mirror_buy(db, 1, pos, TRADE_DATE, 295)


def test_other_symbol_not_blocked(db, make_position, make_transaction):
    """同日等额但标的不同（卖 A 买 B 的调仓）不拦。"""
    pos = _seed(db, make_position, make_transaction, symbol='110011')
    other = make_position(
        symbol='022365',
        name='永赢科技智选混合C',
        asset_type='fund',
        account_name='支付宝',
        quantity=1000,
        avg_price=3.6,
        current_price=3.67,
    )

    assert_no_mirror_buy(db, 1, other, TRADE_DATE, 295)
    assert pos.symbol_norm != other.symbol_norm


def _seed_fund(db, code, name, rate):
    """基金 + 申购/赎回费率（测试只关心闸门，费率取固定档）。

    规则行必须复用：`purchase_rules` / `redeem_rules` 是全局区间表，
    `uq_purchase_rules_quota` 把「同一区间只有一行」落到了数据库层。
    """
    from app.domains.funds.models import DailyWorth, FeeRatio, Fund, PurchaseRule, RedeemRule

    db.add(Fund(fund_code=code, name=name))
    db.flush()
    rule = db.query(PurchaseRule).filter(
        PurchaseRule.start_quota == 0, PurchaseRule.end_quota.is_(None)
    ).first() or PurchaseRule(start_quota=0, end_quota=None)
    db.add(rule)
    db.flush()
    db.add(FeeRatio(fund_code=code, fee_type='purchase', rate=rate, purchase_rule_id=rule.id))
    redeem = db.query(RedeemRule).filter(RedeemRule.start_day == 0, RedeemRule.end_day.is_(None)).first() or RedeemRule(
        start_day=0, end_day=None
    )
    db.add(redeem)
    db.flush()
    db.add(FeeRatio(fund_code=code, fee_type='redeem', rate=0.0, redeem_rule_id=redeem.id))
    db.add(DailyWorth(fund_code=code, date=TRADE_DATE, unit_nav=1.0))
    db.commit()


def test_submit_conversion_rejects_when_mirror_buy_exists(db, make_position, make_transaction):
    """接入点验证：submit 真会拦，而不只是 guard 函数本身能跑。

    这才是 022365 事故的直接复现：当天已有一条同额买入（导入把转出记错了），
    用户再录同一笔转换 → 落库前 409，而不是两条流水互相抵消。
    """
    from app.core.exceptions import SBException
    from app.services.conversion.conversion_service import ConversionService

    _seed_fund(db, '022365', '永赢科技智选混合C', 0.0)
    _seed_fund(db, '010710', '安信医药健康主题股票C', 0.015)
    pos = make_position(
        symbol='022365',
        name='永赢科技智选混合C',
        asset_type='fund',
        account_name='支付宝',
        quantity=1000,
        avg_price=3.6,
        current_price=3.67,
    )
    # 同日、同标的、同份额的买入（事故里的「初始买入」）
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=295,
        price=3.6736,
        symbol='022365',
        asset_type='fund',
        trade_date=datetime(2026, 10, 15, 15, 0),
        confirm_date=TRADE_DATE,
    )

    with pytest.raises(SBException) as exc:
        ConversionService.submit_conversion(
            db,
            out_position_id=pos.id,
            in_symbol='010710',
            idempotency_key='b' * 32,
            family_id=1,
            trade_date=TRADE_DATE,
            out_quantity=295,
        )

    assert exc.value.status_code == 409
    assert '同标的' in exc.value.message
