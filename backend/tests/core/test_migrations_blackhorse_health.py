# -*- coding: utf-8 -*-
"""黑马候选表健康度补列迁移回归（2026-12-17）。

create_all 不替存量表加列；迁移必须幂等、只加列不回填伪值，且 PG 分支不早退。
"""

import sqlite3

from sqlalchemy import create_engine, inspect, text

from app.core.migrations import migrate_blackhorse_health_columns

from .migrations_pg_fake import PgFake

_EXPECTED = {
    'passed_tenure_ratio',
    'representative_max_drawdown_1y',
    'representative_latest_scale',
    'representative_scale_change',
    'representative_health_flags',
}


def _make_old_db(path) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE blackhorse_candidates (
            id INTEGER PRIMARY KEY,
            mgr_id INTEGER NOT NULL,
            manager_name VARCHAR(60) NOT NULL,
            median_annualized_return FLOAT NOT NULL,
            tenure_count INTEGER NOT NULL,
            as_of DATE NOT NULL,
            fetched_at DATETIME NOT NULL
        );
        INSERT INTO blackhorse_candidates
            (mgr_id, manager_name, median_annualized_return, tenure_count, as_of, fetched_at)
        VALUES (1, '旧批次', 0.12, 4, '2026-09-17', '2026-09-17 00:00:00');
        """
    )
    conn.commit()
    conn.close()


def _engine_for(path):
    return create_engine(f'sqlite:///{path.as_posix()}')


def test_adds_columns_and_keeps_existing_rows_null(tmp_path):
    db = tmp_path / 'invest.db'
    _make_old_db(db)
    engine = _engine_for(db)

    assert migrate_blackhorse_health_columns(engine).startswith('[OK]')
    assert _EXPECTED <= {c['name'] for c in inspect(engine).get_columns('blackhorse_candidates')}
    with engine.connect() as conn:
        row = conn.execute(
            text('SELECT passed_tenure_ratio, representative_health_flags FROM blackhorse_candidates')
        ).one()
    # 旧快照留 NULL，不回填 0 或假标签；下次 job 重跑才覆盖。
    assert row == (None, None)


def test_idempotent_and_missing_table(tmp_path):
    db = tmp_path / 'invest.db'
    _make_old_db(db)
    engine = _engine_for(db)
    assert migrate_blackhorse_health_columns(engine).startswith('[OK]')
    assert migrate_blackhorse_health_columns(engine).startswith('[SKIP]')
    assert migrate_blackhorse_health_columns(_engine_for(tmp_path / 'empty.db')).startswith('[SKIP]')


def test_pg_branch_adds_columns_and_is_idempotent(monkeypatch):
    fake = PgFake({'blackhorse_candidates': ['id', 'mgr_id', 'as_of']})
    fake.install(monkeypatch)
    assert migrate_blackhorse_health_columns(fake.engine).startswith('[OK]')
    assert _EXPECTED <= set(fake.columns['blackhorse_candidates'])
    assert any('ADD COLUMN IF NOT EXISTS passed_tenure_ratio' in sql for sql in fake.sql)

    fake2 = PgFake({'blackhorse_candidates': ['id', *sorted(_EXPECTED)]})
    fake2.install(monkeypatch)
    assert migrate_blackhorse_health_columns(fake2.engine).startswith('[SKIP]')
    assert fake2.sql == []
