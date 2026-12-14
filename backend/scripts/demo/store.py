# -*- coding: utf-8 -*-
"""演示数据的行情与名录查询（只读）。

为什么单独一层：`seed` 里每个数字都必须**来自库里的真实行情**，否则市值算不准、
收益曲线也不会自然。把取数集中在这里，`verify` 可以复用同一套口径，避免「播种按 A 口径、
校验按 B 口径」的自我欺骗。
"""

from datetime import date
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session


def parse_decimal(raw) -> Optional[float]:
    """SQLite 里 `daily_worth.unit_nav` 是 TEXT，空串/None 一律当缺失。"""
    if raw is None:
        return None
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def latest_nav(db: Session, fund_code: str) -> Optional[float]:
    row = db.execute(
        text('SELECT unit_nav, date FROM daily_worth WHERE fund_code = :c ORDER BY date DESC LIMIT 1'),
        {'c': fund_code},
    ).first()
    return parse_decimal(row[0]) if row else None


def nav_on(db: Session, fund_code: str, day: date) -> Optional[float]:
    """当日净值；无当日值则取**之前最近一天**（休市/停更时不至于算不出份额）。"""
    row = db.execute(
        text('SELECT unit_nav FROM daily_worth WHERE fund_code = :c AND date <= :d ORDER BY date DESC LIMIT 1'),
        {'c': fund_code, 'd': day.isoformat()},
    ).first()
    return parse_decimal(row[0]) if row else None


def latest_price(db: Session, symbol: str) -> Optional[float]:
    row = db.execute(
        text('SELECT close FROM price_history WHERE symbol = :s ORDER BY trade_date DESC LIMIT 1'),
        {'s': symbol},
    ).first()
    return parse_decimal(row[0]) if row else None


def price_on(db: Session, symbol: str, day: date) -> Optional[float]:
    row = db.execute(
        text('SELECT close FROM price_history WHERE symbol = :s AND trade_date <= :d ORDER BY trade_date DESC LIMIT 1'),
        {'s': symbol, 'd': day.isoformat()},
    ).first()
    return parse_decimal(row[0]) if row else None


def latest_quote_date(db: Session) -> Optional[str]:
    row = db.execute(text('SELECT MAX(trade_date) FROM price_history')).first()
    return row[0] if row else None


def fund_name(db: Session, fund_code: str) -> Optional[str]:
    row = db.execute(text('SELECT name FROM funds WHERE fund_code = :c LIMIT 1'), {'c': fund_code}).first()
    return row[0] if row else None


def security_name(db: Session, symbol: str) -> Optional[str]:
    row = db.execute(text('SELECT name FROM securities WHERE symbol = :s LIMIT 1'), {'s': symbol}).first()
    return row[0] if row else None


def bank_wealth_name(db: Session, symbol: str) -> Optional[str]:
    row = db.execute(text('SELECT name FROM bank_wealth_products WHERE symbol = :s LIMIT 1'), {'s': symbol}).first()
    return row[0] if row else None


def advisor_name(db: Session, code: str) -> Optional[str]:
    row = db.execute(text('SELECT name FROM advisor_portfolios WHERE code = :c LIMIT 1'), {'c': code}).first()
    return row[0] if row else None


def resolve_name(db: Session, symbol: str, asset_type: str) -> str:
    """按品类到对应名录取真名（#1982：演示数据禁止手写名称）。"""
    lookup = {
        'stock': security_name,
        'etf': security_name,
        'bond': security_name,
        'fund': fund_name,
        'money_fund': fund_name,
        'index': fund_name,
        'bank_wealth': bank_wealth_name,
        'portfolio': advisor_name,
    }.get(asset_type)
    if lookup is None:
        # 活期等无名录品类：用账户语义命名，并在名字里写明「演示」，避免与真实持仓混淆
        return '活期存款'
    name = lookup(db, symbol)
    if not name:
        raise LookupError(f'名录里找不到 {asset_type} {symbol} 的名称，拒绝用编造的名字播种')
    return name


def resolve_price(db: Session, symbol: str, asset_type: str) -> Optional[float]:
    """最新价格：场内取收盘价，场外取单位净值，货基恒 1.0，人工余额品类不用价。"""
    if asset_type == 'money_fund':
        return 1.0
    if asset_type in ('stock', 'etf', 'bond'):
        return latest_price(db, symbol)
    if asset_type in ('fund', 'index'):
        return latest_nav(db, symbol)
    return None


def resolve_price_at(db: Session, symbol: str, asset_type: str, day: date) -> Optional[float]:
    """指定日期的价格：场上取当日收盘（缺失回退前一日），场外取当日净值（同上）。"""
    if asset_type == 'money_fund':
        return 1.0
    if asset_type in ('stock', 'etf', 'bond'):
        return price_on(db, symbol, day)
    if asset_type in ('fund', 'index'):
        return nav_on(db, symbol, day)
    return None


def check_market_data(db: Session, symbol: str, asset_type: str) -> Optional[str]:
    """预检：返回缺失原因（None = 数据齐备），供 seed 在写库**之前**快速失败。"""
    name = resolve_name(db, symbol, asset_type)  # 找不到名字直接抛错
    if asset_type in ('bank_wealth', 'portfolio', 'bank'):
        return None
    price = resolve_price(db, symbol, asset_type)
    if not price:
        return f'{name}({symbol}) 取不到最新价格/净值，请先同步行情'
    return None
