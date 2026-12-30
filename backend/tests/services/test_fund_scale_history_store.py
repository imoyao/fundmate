# -*- coding: utf-8 -*-
"""`fund_scale_history_store.save_scale_history`（唯一写入口）的口径测试。

四条硬口径：

1. **幂等键 = `(fund_code, report_date)`**：同报告期反复抓只落一行；
2. **覆盖式补正**：已有行**照写**（上游会补正已披露的报告期，`INSERT OR IGNORE` 会让补正
   永远进不来）；
3. **`None` 不覆盖已有非空值**：某次返回缺列时拿 `None` 抹掉库里已有数 = 把数据弄坏；
4. **`source` 只在新建时写**：审计信息不被后一条路径改写。
"""

from __future__ import annotations

from datetime import date

from app.domains.funds.models import FundScaleHistory
from app.services.fund.fund_scale_history_store import save_scale_history

CODE = '990001'


def _rows(*specs):
    """specs: (report_date, total_shares, net_assets)。"""
    return [
        {
            'report_date': d,
            'subscribe_shares': 1.0,
            'redeem_shares': 0.5,
            'total_shares': shares,
            'net_assets': assets,
            'nav_change_rate': None,
        }
        for d, shares, assets in specs
    ]


def _all(db, code=CODE):
    return (
        db.query(FundScaleHistory)
        .filter(FundScaleHistory.fund_code == code)
        .order_by(FundScaleHistory.report_date)
        .all()
    )


def test_first_write_inserts(db):
    inserted, updated = save_scale_history(db, CODE, _rows(('2025-09-30', 10.0, 20.0), ('2025-12-31', 12.0, 24.0)))
    assert (inserted, updated) == (2, 0)
    rows = _all(db)
    assert [r.report_date for r in rows] == [date(2025, 9, 30), date(2025, 12, 31)]
    assert rows[0].source == 'em_f10_gmbd'


def test_rerun_is_idempotent(db):
    """同报告期再抓一次：不新增行（幂等键是真幂等）。"""
    save_scale_history(db, CODE, _rows(('2025-12-31', 12.0, 24.0)))
    inserted, updated = save_scale_history(db, CODE, _rows(('2025-12-31', 12.0, 24.0)))
    assert (inserted, updated) == (0, 1)
    assert len(_all(db)) == 1


def test_existing_row_is_overwritten_not_ignored(db):
    """上游补正（份额从 12 → 13.5）必须写进去 —— `INSERT OR IGNORE` 会让它永远进不来。"""
    save_scale_history(db, CODE, _rows(('2025-12-31', 12.0, 24.0)))
    save_scale_history(db, CODE, _rows(('2025-12-31', 13.5, 27.0)))
    assert _all(db)[0].total_shares == 13.5


def test_none_does_not_wipe_existing_value(db):
    """某次返回缺列（`None`）时**不覆盖**库里已有非空值。"""
    save_scale_history(db, CODE, _rows(('2025-12-31', 12.0, 24.0)))
    sparse = [
        {
            'report_date': '2025-12-31',
            'subscribe_shares': None,
            'redeem_shares': None,
            'total_shares': None,
            'net_assets': 30.0,  # 只有这一列有值
            'nav_change_rate': None,
        }
    ]
    save_scale_history(db, CODE, sparse)
    row = _all(db)[0]
    assert row.total_shares == 12.0, '缺列不该把已有份额抹成 None'
    assert row.net_assets == 30.0, '有的列照旧覆盖'


def test_source_kept_on_update(db):
    """`source` 是「最初由哪条通道落库」的审计信息，后一次写不该改写它。"""
    save_scale_history(db, CODE, _rows(('2025-12-31', 12.0, 24.0)))
    save_scale_history(db, CODE, _rows(('2025-12-31', 13.0, 26.0)), source='other_channel')
    assert _all(db)[0].source == 'em_f10_gmbd'


def test_unparseable_date_is_skipped_not_guessed(db):
    """认不出日期（脚注行 / 源改版）跳过 —— 不猜一个日期塞进库。"""
    inserted, updated = save_scale_history(
        db,
        CODE,
        [
            {'report_date': '说明：* 表示该日数据为…', 'total_shares': 1.0},
            {'report_date': '2025-12-31', 'total_shares': 12.0, 'net_assets': 24.0},
        ],
    )
    assert (inserted, updated) == (1, 0)
    assert len(_all(db)) == 1


def test_empty_rows_returns_zero(db):
    assert save_scale_history(db, CODE, []) == (0, 0)
    assert _all(db) == []


def test_two_funds_do_not_collide(db):
    """幂等键含 fund_code：同一报告期的不同基金是两行。"""
    save_scale_history(db, CODE, _rows(('2025-12-31', 12.0, 24.0)))
    save_scale_history(db, '990002', _rows(('2025-12-31', 5.0, 8.0)))
    assert len(_all(db, CODE)) == 1
    assert len(_all(db, '990002')) == 1
