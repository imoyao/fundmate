# -*- coding: utf-8 -*-
"""温度表 collected_at 的脏日期回归（用户日志 2026-12-11 的 500）。

既有 test_composite_history 只测了 `_normalize_day` 这个纯函数，ORM 在它执行前
就用 SQLAlchemy 的 Date 结果处理器炸了，所以那条测试长期假绿。这里必须走真实
ORM 查询，才能钉住「带时间戳的历史字符串能被读成 date」这件事。
"""

from datetime import date

from sqlalchemy import text

from app.core.time_utils import today_shanghai
from app.domains.temperature.models import MarketComposite, MarketSingleValue
from app.services.thermometer.record_date import as_date


def test_orm_reads_legacy_timestamp_string_as_date(db):
    """库内历史脏值 `YYYY-MM-DD HH:MM:SS.ffffff` 不得让 ORM 查询抛 ValueError。"""
    db.execute(
        text(
            'INSERT INTO market_single_values '
            '(source, name, value, unit, collected_at, stale) '
            "VALUES ('qieman', '市场温度', 42.5, '%', '2026-07-23 22:45:34.896604', 0)"
        )
    )
    db.execute(
        text(
            'INSERT INTO market_composites '
            '(source, collected_at, data, stale) '
            "VALUES ('self_calc', '2026-07-23 22:46:27.654311', '{}', 0)"
        )
    )
    db.commit()

    single = db.query(MarketSingleValue).filter(MarketSingleValue.source == 'qieman').one()
    composite = db.query(MarketComposite).filter(MarketComposite.source == 'self_calc').one()

    assert single.collected_at == date(2026, 7, 23)
    assert composite.collected_at == date(2026, 7, 23)


def test_as_date_parses_iso_timestamp_string():
    """字符串不得静默回退今天：7 月的脏值算到 12 月会让回算日期完全失真。"""
    assert as_date('2026-07-23 22:45:34.896604') == date(2026, 7, 23)
    assert as_date('2026-07-23') == date(2026, 7, 23)
    assert as_date('not-a-date') == today_shanghai()


def test_write_via_orm_normalizes_timestamp_string(db):
    """经 ORM 写入的 datetime 字符串应落库为纯日期，不再制造新的脏行。"""
    db.add(
        MarketSingleValue(
            source='qieman',
            name='市场温度',
            value=42.5,
            collected_at='2026-07-23 22:45:34.896604',
            stale=False,
        )
    )
    db.commit()

    stored = db.execute(text("SELECT collected_at FROM market_single_values WHERE source='qieman'")).scalar()
    assert stored == '2026-07-23'


def test_history_endpoint_returns_200_with_legacy_dirty_rows(client, db):
    """钉住用户日志里的 500：/history?source=composite_temperature 必须仍返回 200。"""
    for source in ('jiucaishuo_fear', 'qieman', 'youzhiyouxing', 'jiucaishuo_medium'):
        db.execute(
            text(
                'INSERT INTO market_single_values '
                '(source, name, value, collected_at, stale) '
                f"VALUES ('{source}', 'x', 50, '2026-07-23 22:45:34.896604', 0)"
            )
        )
    db.execute(
        text(
            'INSERT INTO market_composites (source, collected_at, data, stale) '
            "VALUES ('self_calc', '2026-07-23 22:46:27.654311', '{\"percent\": 50}', 0)"
        )
    )
    db.execute(
        text(
            'INSERT INTO market_composites (source, collected_at, data, stale) '
            "VALUES ('jisilu_indicator', '2026-07-23 22:46:05.154504', "
            '\'{"median_pe_temperature": 50}\', 0)'
        )
    )
    db.commit()

    resp = client.get('/api/temperature/history?days=180&source=composite_temperature')
    assert resp.status_code == 200
    assert '2026-07-23' in resp.get_json()['data']['dates']
