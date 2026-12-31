# -*- coding: utf-8 -*-
"""`index_daily_outlier_check` 判定与本地巡检闭环回归网（#4000）。

钉住两件事：
1. 判定口径（分段 / 白名单 / 切换点）与 `scripts/check_index_daily_outliers.py` 同源；
2. 命中即 `flagged` 落 `sync_logs`，且 `due_checks` 认它是「已判定」，不重复跑。
"""

from datetime import date

import sqlalchemy
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.indices.models import IndexDaily
from app.services.index import index_daily_outlier_check as check
from app.services.scheduler import local_checks

_SYNC_LOG_DDL = """
CREATE TABLE sync_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_name VARCHAR(50) NOT NULL,
    status VARCHAR(20) NOT NULL,
    full_sync BOOLEAN,
    stats TEXT,
    error_detail TEXT,
    data_source VARCHAR(50),
    data_source_version VARCHAR(20),
    started_at DATETIME NOT NULL,
    finished_at DATETIME,
    duration_seconds INTEGER
)
"""


def _db() -> Session:
    engine = sqlalchemy.create_engine('sqlite://')
    IndexDaily.__table__.create(engine)
    with engine.begin() as conn:
        conn.execute(text(_SYNC_LOG_DDL))
    return Session(engine)


def _seed(db: Session, code: str, points) -> None:
    for d, close, source, mode in points:
        db.add(
            IndexDaily(
                index_code=code,
                trade_date=date.fromisoformat(d),
                close=close,
                source=source,
                price_mode=mode,
            )
        )
    db.commit()


def test_clean_series_is_ok_and_records_stats():
    db = _db()
    _seed(
        db,
        '885001.WI',
        [('2026-12-21', 13000.0, 'wind', 'raw'), ('2026-12-22', 13100.0, 'wind', 'raw')],
    )
    out = check.run_check_and_record(db)
    assert out['status'] == check.STATUS_OK
    assert out['stats']['unexempt'] == 0
    assert out['stats']['switches'] == 0
    row = local_checks.last_run(db, check.JOB_NAME)
    assert row is not None and row.status == check.STATUS_OK
    assert 'unexempt' in (row.stats or '')


def test_intra_segment_jump_is_flagged():
    db = _db()
    _seed(
        db,
        '885001.WI',
        [('2026-12-21', 1000.0, 'wind', 'raw'), ('2026-12-22', 1500.0, 'wind', 'raw')],
    )
    out = check.run_check_and_record(db)
    assert out['status'] == check.STATUS_FLAGGED
    assert out['stats']['unexempt'] == 1
    assert out['stats']['unexempt_samples'][0]['ret_pct'] == 50.0


def test_source_switch_is_flagged_not_counted_as_outlier():
    """混源接缝必须被看见（flagged），但不冒充单日涨跌。"""
    db = _db()
    _seed(
        db,
        '885001.WI',
        [
            ('2026-12-21', 13000.0, 'wind', 'raw'),
            ('2026-12-22', 1000.0, 'jiucaishuo', 'normalized'),
            ('2026-12-23', 13100.0, 'wind', 'raw'),
        ],
    )
    out = check.run_check_and_record(db)
    assert out['status'] == check.STATUS_FLAGGED
    assert out['stats']['outliers'] == 0
    assert out['stats']['switches'] == 2


def test_whitelisted_real_history_stays_ok():
    db = _db()
    _seed(
        db,
        '000001.SH',
        [('1992-08-12', 105.5, 'tencent', 'raw'), ('1993-01-04', 814.04, 'tencent', 'raw')],
    )
    out = check.run_check_and_record(db)
    assert out['status'] == check.STATUS_OK
    assert out['stats']['exempted'] == 1
    assert out['stats']['unexempt'] == 0


def test_flagged_counts_as_judged_for_due_checks():
    """命中 flagged 表示判定已发生，不能被当成「没跑成」每轮重跑。"""
    db = _db()
    _seed(
        db,
        '885001.WI',
        [('2026-12-21', 1000.0, 'wind', 'raw'), ('2026-12-22', 1500.0, 'wind', 'raw')],
    )
    check.run_check_and_record(db)
    spec = {c.job_name: c for c in local_checks.build_checks({})}[check.JOB_NAME]
    assert local_checks.due_checks(db, checks=(spec,)) == ()
