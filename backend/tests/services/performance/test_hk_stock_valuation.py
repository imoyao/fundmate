# -*- coding: utf-8 -*-
"""港股持仓估值：目标池 HK00700 → securities 契约 00700.HK 的读取端形态转换。"""

from datetime import date

from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import Security
from app.services.performance.calculators import _batch_get_position_values, _get_stock_latest_price


def _seed_hk_price(db):
    sec = Security(symbol='00700.HK', name='腾讯控股', market='CN_HK', type='stock', currency='HKD')
    db.add(sec)
    db.commit()
    db.add(
        PriceHistory(
            security_id=sec.id,
            symbol='HK00700',  # 行情按目标池形态落库，与持仓一致
            trade_date=date(2026, 12, 17),
            close=305.0,
        )
    )
    db.commit()
    return sec


def test_hk_stock_latest_price_resolves_contract_security(db):
    _seed_hk_price(db)

    assert _get_stock_latest_price(db, 'HK00700') == 305.0


def test_hk_stock_batch_valuation_uses_price_history(db, make_position):
    _seed_hk_price(db)
    pos = make_position(symbol='HK00700', name='腾讯控股', asset_type='stock', quantity=100)

    values = _batch_get_position_values(db, [pos])

    assert values[pos.id] == 100 * 305.0
