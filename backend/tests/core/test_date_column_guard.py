# -*- coding: utf-8 -*-
"""全库 Date 列守卫：一处注册，所有表/所有写入路径都归一（2026-12-11）。

放在 tests/core 而非温度计目录：这里故意挑**与温度无关**的 `UserUsage` /
`Asset`，钉住「不是哪列脏就换哪列」——下次任何 Date 列被写进时间戳，
ORM / Core insert / bulk 都经同一个 bind processor。
"""

from datetime import date

from sqlalchemy import insert, text

from app.core.date_column_guard import TolerantDate, coerce_date
from app.domains.assets.models import Asset
from app.domains.usage.models import UserUsage


def test_all_native_date_columns_are_wrapped():
    """全库原生 Date 列都换成 TolerantDate——不是逐个模型的补丁。"""
    targets = (UserUsage.__table__.c.period_date, Asset.__table__.c.start_date, Asset.__table__.c.end_date)
    for col in targets:
        assert isinstance(col.type, TolerantDate), f'{col.table.name}.{col.name} 未被全局守卫覆盖'
    # DateTime 不得被误伤
    assert type(Asset.__table__.c.created_at.type).__name__ == 'DateTime'


def test_core_insert_normalizes_timestamp_string(db):
    """Core insert（bulk 路径同构）写入时间戳字符串，落库必须是纯日期。"""
    db.execute(
        insert(UserUsage),
        [{'user_id': 1, 'feature': 'ocr_import', 'period_date': '2026-07-23 22:45:34.896604', 'count': 1, 'quota': 5}],
    )
    db.commit()

    stored = db.execute(text("SELECT period_date FROM user_usage WHERE feature='ocr_import'")).scalar()
    assert stored == '2026-07-23'
    row = db.query(UserUsage).filter(UserUsage.feature == 'ocr_import').one()
    assert row.period_date == date(2026, 7, 23)


def test_orm_reads_legacy_timestamp_on_unrelated_table(db):
    """与温度无关的存量脏行也能被 ORM 读成 date。"""
    db.execute(
        text(
            'INSERT INTO assets '
            '(family_id, major_category, name, amount, start_date, status) '
            "VALUES (1, 'cash', 'x', 100, '2026-07-23 22:45:34.896604', 'active')"
        )
    )
    db.commit()
    row = db.query(Asset).filter(Asset.name == 'x').one()
    assert row.start_date == date(2026, 7, 23)


def test_coerce_date_keeps_none_and_unparseable():
    """None 与无法解析的值原样透传——不能回退今天，也不能静默造数据。"""
    assert coerce_date(None) is None
    assert coerce_date('not-a-date') == 'not-a-date'
    assert coerce_date('2026-07-23 22:45:34.896604') == date(2026, 7, 23)
    assert coerce_date(date(2026, 7, 23)) == date(2026, 7, 23)


def test_orm_write_none_stays_null(db):
    """合法 NULL 不得被全局守卫填成今天（confirm_date / end_date 都依赖此语义）。"""
    db.add(
        Asset(
            family_id=1,
            major_category='cash',
            name='no_start_date',
            amount=100,
            start_date=None,
            status='active',
        )
    )
    db.flush()
    stored = db.execute(text("SELECT start_date FROM assets WHERE name='no_start_date'")).scalar()
    assert stored is None
