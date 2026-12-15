# -*- coding: utf-8 -*-
"""``migrate_positions_market_currency`` 的回归：幂等、收敛、不误伤。

真库实证（2026-12-15）：positions 1041/1129（``HK03690`` 美团）被旧写入路径
标成 ``CN_A``/``CNY``，市值按 1:1 人民币口径失真；迁移只收编 ``HK`` 前缀行。
"""

import pytest
from sqlalchemy import create_engine, text

from app.core.migrations_positions_market import migrate_positions_market_currency


@pytest.fixture()
def engine():
    eng = create_engine('sqlite:///:memory:')
    with eng.begin() as conn:
        conn.execute(
            text(
                'CREATE TABLE positions ('
                'id INTEGER PRIMARY KEY, symbol VARCHAR(20), '
                'market VARCHAR(20), currency VARCHAR(10))'
            )
        )
        conn.execute(
            text(
                'INSERT INTO positions (symbol, market, currency) VALUES '
                "('HK03690', 'CN_A', 'CNY'), "  # 事故本尊：港股被记成 A 股人民币
                "('HK00700', '', NULL), "  # market 空值也要收编
                "('HK09988', 'CN_HK', 'HKD'), "  # 已收敛：幂等跳过
                "('600519', 'CN_A', 'CNY'), "  # A 股不动
                "('SH510300', 'CN_A', 'CNY')"  # 场内基金不动
            )
        )
    return eng


def _rows(engine):
    with engine.connect() as conn:
        return conn.execute(text('SELECT symbol, market, currency FROM positions ORDER BY id')).fetchall()


def test_hk_rows_converge_to_cn_hk_hkd(engine):
    message = migrate_positions_market_currency(engine)
    assert '2 行' in message
    rows = {symbol: (market, currency) for symbol, market, currency in _rows(engine)}
    assert rows['HK03690'] == ('CN_HK', 'HKD')
    assert rows['HK00700'] == ('CN_HK', 'HKD')
    assert rows['600519'] == ('CN_A', 'CNY')
    assert rows['SH510300'] == ('CN_A', 'CNY')


def test_rerun_is_idempotent(engine):
    migrate_positions_market_currency(engine)
    message = migrate_positions_market_currency(engine)
    assert '0 行' in message
    rows = {symbol: (market, currency) for symbol, market, currency in _rows(engine)}
    assert rows['HK09988'] == ('CN_HK', 'HKD')


def test_missing_table_is_skipped():
    engine = create_engine('sqlite:///:memory:')
    assert '[SKIP]' in migrate_positions_market_currency(engine)
