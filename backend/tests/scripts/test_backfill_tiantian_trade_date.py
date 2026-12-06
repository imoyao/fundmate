# -*- coding: utf-8 -*-
"""回填天天基金历史交易日（``app.tools.backfill_tiantian_trade_date``）。

主用例来自真实数据：014330 确认日 2023-03-13 的买入，反推成交净值 0.9316
属于 03-10（周五）；确认日当天的官方净值是 0.9345。
"""

import sqlite3

import pytest

from app.tools.backfill_tiantian_trade_date import build_plan, build_tag_plan


@pytest.fixture
def conn(tmp_path):
    db = sqlite3.connect(str(tmp_path / 'test.db'))
    db.executescript(
        """
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY,
            symbol VARCHAR(30),
            type VARCHAR(20),
            confirm_date DATE,
            trade_date DATE,
            amount INTEGER,
            quantity INTEGER,
            account_name VARCHAR(100),
            extra TEXT
        );
        CREATE TABLE daily_worth (
            fund_code VARCHAR(6),
            date DATE,
            unit_nav NUMERIC
        );
        """
    )
    yield db
    db.close()


def _txn(conn, **kw):
    kw.setdefault('extra', None)
    conn.execute(
        'INSERT INTO transactions '
        '(id, symbol, type, confirm_date, trade_date, amount, quantity, account_name, extra) '
        'VALUES (:id, :symbol, :type, :confirm_date, :trade_date, :amount, :quantity, :account_name, :extra)',
        {'account_name': '天天基金', **kw},
    )
    conn.commit()


def _nav(conn, code, day, nav):
    conn.execute('INSERT INTO daily_worth (fund_code, date, unit_nav) VALUES (?, ?, ?)', (code, day, nav))
    conn.commit()


def test_anchors_to_trade_day_by_implied_nav(conn):
    """金额÷份额 = 0.9316 命中 03-10，不能选确认日当天的 0.9345。"""
    _nav(conn, '014330', '2023-03-10', 0.9316)
    _nav(conn, '014330', '2023-03-13', 0.9345)
    _txn(
        conn,
        id=1,
        symbol='014330',
        type='buy',
        confirm_date='2023-03-13',
        trade_date='2023-03-13 00:00:00.000000',
        amount=4088,
        quantity=438800,
    )

    plans = build_plan(conn)

    assert len(plans) == 1
    assert plans[0].source == 'nav_anchored'
    assert plans[0].new_trade_date.isoformat() == '2023-03-10'


def test_falls_back_to_calendar_when_nav_missing(conn):
    """净值库没有该基金时退化为「确认日的前一个交易日」，且明确标注来源。"""
    _txn(
        conn,
        id=2,
        symbol='014340',
        type='buy',
        confirm_date='2025-10-20',
        trade_date='2025-10-20 00:00:00.000000',
        amount=10000,
        quantity=73000,
    )

    plans = build_plan(conn)

    assert plans[0].source == 'calendar_inferred'
    assert plans[0].new_trade_date < plans[0].confirm_date


def test_ambiguous_nav_is_not_written(conn):
    """两天误差相近时分不清，宁可留原值也不猜一个日期。"""
    # 反推 1.8595 介于 1.8593（12-26）与 1.8596（12-29）之间
    _nav(conn, '001167', '2025-12-26', 1.8593)
    _nav(conn, '001167', '2025-12-29', 1.8596)
    _txn(
        conn,
        id=3,
        symbol='001167',
        type='sell',
        confirm_date='2025-12-30',
        trade_date='2025-12-30 00:00:00.000000',
        amount=1826,
        quantity=98200,
    )

    plans = build_plan(conn)

    assert plans[0].new_trade_date is None
    assert '歧义' in plans[0].note


def test_rows_without_shares_use_calendar(conn):
    """货币基金/现金出入没有份额，净值恒 1，无法反推。"""
    _txn(
        conn,
        id=4,
        symbol='000638',
        type='deposit',
        confirm_date='2023-02-03',
        trade_date='2023-02-03 00:00:00.000000',
        amount=88,
        quantity=0,
    )

    plans = build_plan(conn)

    assert plans[0].source == 'calendar_inferred'
    assert plans[0].new_trade_date.isoformat() == '2023-02-02'


def test_rows_already_distinct_are_ignored(conn):
    """trade_date 与 confirm_date 本来就不同的行（已修好的数据）不应进候选。"""
    _nav(conn, '014330', '2023-03-10', 0.9316)
    _txn(
        conn,
        id=5,
        symbol='014330',
        type='buy',
        confirm_date='2023-03-13',
        trade_date='2023-03-10 00:00:00.000000',
        amount=4088,
        quantity=438800,
    )

    assert build_plan(conn) == []


def test_other_accounts_are_untouched(conn):
    """只处理天天基金账户，别家券商的时间线不动。"""
    _txn(
        conn,
        id=6,
        symbol='014330',
        type='buy',
        confirm_date='2023-03-13',
        trade_date='2023-03-13 00:00:00.000000',
        amount=4088,
        quantity=438800,
        account_name='支付宝',
    )

    assert build_plan(conn) == []


# ── 已回填行的溯源标记（--tag-existing） ──
#
# 为什么必须补标：这些行的 trade_date 已经改对，但「它是推断出来的」这件事没留在库里。
# 日后查账看到 2025-08-15，会以为那是天天基金给的原始交易日，而它其实是按 T+1 算的。
# 另外 build_plan 的 WHERE 是「trade_date == confirm_date」，已回填行被它自己排除，
# 重跑回填永远补不上标记——所以必须有独立路径。


def test_tag_marks_nav_anchored_when_recomputation_agrees(conn):
    """能重新净值锚定、且与库内日期一致的行，标 nav_anchored（有事实支撑）。"""
    _nav(conn, '014330', '2023-03-10', 0.9316)
    _nav(conn, '014330', '2023-03-13', 0.9345)
    _txn(
        conn,
        id=10,
        symbol='014330',
        type='buy',
        confirm_date='2023-03-13',
        trade_date='2023-03-10 00:00:00.000000',  # 已回填
        amount=4088,
        quantity=438800,
    )

    plans = build_tag_plan(conn)

    assert len(plans) == 1
    assert plans[0].source == 'nav_anchored'
    assert plans[0].txn_id == 10


def test_tag_marks_calendar_inferred_for_money_fund(conn):
    """货基无份额、净值恒 1，无法反推 ⇒ 只能标 calendar_inferred，不许冒充事实。"""
    _txn(
        conn,
        id=11,
        symbol='000638',
        type='deposit',
        confirm_date='2023-02-03',
        trade_date='2023-02-02 00:00:00.000000',
        amount=88,
        quantity=0,
    )

    plans = build_tag_plan(conn)

    assert plans[0].source == 'calendar_inferred'


def test_tag_skips_rows_already_tagged(conn):
    """已带 trade_date_source 的行不再处理（幂等），哪怕值不同。"""
    _txn(
        conn,
        id=12,
        symbol='000638',
        type='deposit',
        confirm_date='2023-02-03',
        trade_date='2023-02-02 00:00:00.000000',
        amount=88,
        quantity=0,
        extra='{"trade_date_source": "nav_anchored"}',
    )

    assert build_tag_plan(conn) == []


def test_tag_ignores_rows_never_backfilled(conn):
    """trade_date 仍等于确认日的行不属于「已回填」，归 build_plan 管，不进 tag 候选。"""
    _txn(
        conn,
        id=13,
        symbol='014330',
        type='buy',
        confirm_date='2023-03-13',
        trade_date='2023-03-13 00:00:00.000000',
        amount=4088,
        quantity=438800,
    )

    assert build_tag_plan(conn) == []
    assert len(build_plan(conn)) == 1


def test_tag_does_not_overwrite_malformed_extra(conn):
    """非 JSON 的历史脏 extra 视为「无标记」，但不因解析失败而抛异常。"""
    _txn(
        conn,
        id=14,
        symbol='000638',
        type='deposit',
        confirm_date='2023-02-03',
        trade_date='2023-02-02 00:00:00.000000',
        amount=88,
        quantity=0,
        extra='not-json',
    )

    plans = build_tag_plan(conn)

    assert len(plans) == 1
    assert plans[0].source == 'calendar_inferred'


def test_extra_json_set_merges_instead_of_overwriting(conn):
    """写入用 json_set 合并：不能把 extra 里其它业务键冲掉（那可能是别的模块的载荷）。"""
    conn.execute(
        'INSERT INTO transactions (id, symbol, type, confirm_date, trade_date, amount, quantity, '
        "account_name, extra) VALUES (20, '000638', 'deposit', '2023-02-03', "
        "'2023-02-02 00:00:00.000000', 88, 0, '天天基金', '{\"keep_me\": 1}')",
    )
    conn.execute(
        "UPDATE transactions SET extra = json_set(COALESCE(NULLIF(extra, ''), '{}'), "
        "'$.trade_date_source', ?) WHERE id = 20",
        ('calendar_inferred',),
    )
    conn.commit()

    extra = conn.execute('SELECT extra FROM transactions WHERE id = 20').fetchone()[0]
    assert 'keep_me' in extra
    assert 'calendar_inferred' in extra
