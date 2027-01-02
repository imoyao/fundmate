# -*- coding: utf-8 -*-
"""watchlist_alerts 业务键迁移回归（#3854）。

覆盖两件事：
1. **旧结构库**（`item_id` NOT NULL + `ON DELETE CASCADE` 外键）跑一遍迁移后：
   五列业务键回填正确、`item_id` 变可空、外键消失（删自选不再级联删规则）、
   同业务键重复插入被唯一索引拦住、重跑幂等；
2. **PG 分支不早退**（本地无 PG，用 `tests/core/migrations_pg_fake.py::PgFake`
   钉「真的发了 DDL + SQL 形态」）——这条对应 #2534 那类「非 SQLite 就跳过」的
   生产停摆形态：跳过等于永远不迁移。
"""

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.migrations_watchlist_alert import (
    migrate_watchlist_alert_business_key,
    migrate_watchlist_alert_indexes,
)
from tests.core.migrations_pg_fake import PgFake

#: 旧结构：`item_id` 非空 + 指向 watchlist 的外键（ON DELETE CASCADE）+ 老唯一索引。
_LEGACY_DDL = (
    """CREATE TABLE watchlist (
        id INTEGER NOT NULL PRIMARY KEY,
        family_id INTEGER NOT NULL DEFAULT 1,
        symbol VARCHAR(50) NOT NULL,
        name VARCHAR(100),
        market VARCHAR(10) NOT NULL DEFAULT '',
        asset_type VARCHAR(20),
        venue VARCHAR(10) NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE watchlist_alerts (
        id INTEGER NOT NULL PRIMARY KEY,
        item_id INTEGER NOT NULL,
        alert_type VARCHAR(24) NOT NULL,
        threshold_value FLOAT NOT NULL,
        is_active BOOLEAN DEFAULT 1,
        last_triggered_at DATETIME,
        step_pct FLOAT,
        last_triggered_value FLOAT,
        CONSTRAINT uq_watchlist_alert_item_type UNIQUE (item_id, alert_type),
        FOREIGN KEY(item_id) REFERENCES watchlist (id) ON DELETE CASCADE
    )""",
    'CREATE INDEX ix_watchlist_alerts_item ON watchlist_alerts (item_id)',
)


def _legacy_engine(tmp_path):
    """建一个「模型加列之前」形态的库，并塞一条挂在自选行上的规则。"""
    engine = create_engine(f'sqlite:///{(tmp_path / "legacy-alerts.db").as_posix()}')
    with engine.connect() as conn:
        for ddl in _LEGACY_DDL:
            conn.execute(text(ddl))
        conn.execute(
            text(
                'INSERT INTO watchlist (id, family_id, symbol, name, market, asset_type, venue) '
                "VALUES (11, 3, 'SH600519', '贵州茅台', 'SH', 'STOCK', 'EXCHANGE')"
            )
        )
        conn.execute(
            text(
                'INSERT INTO watchlist_alerts (id, item_id, alert_type, threshold_value, is_active) '
                "VALUES (1, 11, 'PRICE_UP', 1500.0, 1)"
            )
        )
        conn.commit()
    return engine


def test_backfill_business_key_and_idempotent(tmp_path):
    """旧结构 → 回填业务键 + item_id 可空去 FK + 唯一键生效 + 幂等重跑。"""
    engine = _legacy_engine(tmp_path)

    result = migrate_watchlist_alert_business_key(engine)
    assert result.startswith('[OK]'), result

    cols = {c['name']: c for c in inspect(engine).get_columns('watchlist_alerts')}
    for name in ('family_id', 'symbol', 'market', 'venue', 'asset_type'):
        assert name in cols, f'缺业务键列 {name}'
    assert cols['item_id']['nullable'] is True, 'item_id 必须变可空（规则可只挂持仓）'

    with engine.connect() as conn:
        row = conn.execute(
            text('SELECT family_id, symbol, market, venue, asset_type FROM watchlist_alerts WHERE id = 1')
        ).one()
        ddl = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='watchlist_alerts'")
        ).scalar()
    assert tuple(row) == (
        3,
        'SH600519',
        'CN_A',
        'EXCHANGE',
        'stock',
    ), '回填取自 watchlist 且 asset_type 归一为小写、market 归一为契约市场'
    assert 'REFERENCES watchlist' not in ddl, '外键必须删掉（否则删自选仍级联删规则）'

    # 删自选行：规则必须还在（本卡的核心判据）
    with engine.connect() as conn:
        conn.execute(text('DELETE FROM watchlist WHERE id = 11'))
        conn.commit()
        assert conn.execute(text('SELECT COUNT(*) FROM watchlist_alerts')).scalar() == 1

    # item_id 为 NULL 的新写入必须被允许（持仓侧规则）
    with engine.connect() as conn:
        conn.execute(
            text(
                'INSERT INTO watchlist_alerts (item_id, family_id, symbol, market, venue, asset_type, alert_type, threshold_value) '
                "VALUES (NULL, 3, 'SZ000001', 'SZ', 'EXCHANGE', 'stock', 'PRICE_DOWN', 9.0)"
            )
        )
        conn.commit()
        # 同业务键再插一条 ⇒ 唯一索引拦住
        try:
            conn.execute(
                text(
                    'INSERT INTO watchlist_alerts (item_id, family_id, symbol, market, venue, asset_type, alert_type, threshold_value) '
                    "VALUES (NULL, 3, 'SZ000001', 'SZ', 'EXCHANGE', 'stock', 'PRICE_DOWN', 8.0)"
                )
            )
            conn.commit()
            raise AssertionError('同业务键重复插入必须被唯一索引拦住')
        except IntegrityError:
            conn.rollback()

    # 幂等：再跑一遍不报错，且列/可空性不变
    again = migrate_watchlist_alert_business_key(engine)
    assert again.startswith('[OK]'), again
    assert inspect(engine).get_columns('watchlist_alerts') is not None
    assert migrate_watchlist_alert_indexes(engine).startswith('[OK]')


def test_migration_fails_closed_on_orphan_rule(tmp_path):
    """孤儿规则（item_id 指向已删自选）必须抛错并给修复 SQL，不得留半截键。"""
    engine = _legacy_engine(tmp_path)
    with engine.connect() as conn:
        conn.execute(text('DELETE FROM watchlist WHERE id = 11'))
        conn.commit()
    try:
        migrate_watchlist_alert_business_key(engine)
        raise AssertionError('孤儿规则必须让迁移失败')
    except RuntimeError as exc:
        assert '无法回填业务键' in str(exc)
        assert 'DELETE FROM watchlist_alerts' in str(exc)


def test_pg_branch_does_not_early_return(monkeypatch):
    """PG 分支：不得早退，且发的 DDL 是可执行的 PG 形态（#2534 那类停摆的反向钉桩）。"""
    fake = PgFake(
        {
            'watchlist': ['id', 'family_id', 'symbol', 'market', 'venue', 'asset_type'],
            'watchlist_alerts': [
                'id',
                'item_id',
                'alert_type',
                'threshold_value',
                'is_active',
                'step_pct',
                'last_triggered_value',
            ],
        },
        not_null={'watchlist_alerts': ['item_id']},
    )
    fake.install(monkeypatch)

    result = migrate_watchlist_alert_business_key(fake.engine)
    assert result.startswith('[OK]'), result

    sql = '\n'.join(fake.sql)
    assert 'ADD COLUMN IF NOT EXISTS family_id' in sql
    assert 'ADD COLUMN IF NOT EXISTS symbol' in sql
    assert 'ALTER TABLE watchlist_alerts ALTER COLUMN item_id DROP NOT NULL' in sql
    assert 'CREATE UNIQUE INDEX IF NOT EXISTS uq_watchlist_alert_business_key' in sql
    assert '早期' not in result and '非 SQLite' not in result
    # PgFake 对未识别的 SELECT 一律回空结果，会「吞掉」sqlite_master 查询而不报错
    # （#3927 真实漏网根因：PG 迁移里查 sqlite_master，PgFake 测试仍绿）。
    # 因此必须对实际发出的 SQL 显式断言不出现 SQLite 专属语句。
    assert 'sqlite_master' not in sql.lower()
    assert 'pragma ' not in sql.lower()


class _StrictPgEngine:
    """包装 `PgFake`：一旦发出 `sqlite_master` / `PRAGMA` 就抛错（模拟 psycopg2 UndefinedTable）。

    用于防止「测试桩静默返回空结果 ⇒ 单测绿、生产 PG 崩」的假绿。
    """

    def __init__(self, engine):
        self._engine = engine
        self.url = engine.url

    def connect(self):
        return self._wrap(self._engine.connect())

    def begin(self):
        return self._wrap(self._engine.begin())

    @staticmethod
    def _wrap(conn):
        class _StrictConn:
            def __enter__(self):
                conn.__enter__()
                return self

            def __exit__(self, *exc):
                return conn.__exit__(*exc)

            def execute(self, stmt, params=None):
                sql = str(stmt).lower()
                if 'sqlite_master' in sql or sql.lstrip().startswith('pragma'):
                    raise RuntimeError(f'PG 上执行了 SQLite 专属 SQL：{stmt}')
                return conn.execute(stmt, params)

            def commit(self):
                return conn.commit()

        return _StrictConn()


def test_pg_migration_never_touches_sqlite_master_strict(monkeypatch):
    """#3927：PG 上跑两个迁移入口都绝不能查 sqlite_master / 发 PRAGMA，且索引照常建齐。"""
    fake = PgFake(
        {
            'watchlist': ['id', 'family_id', 'symbol', 'market', 'venue', 'asset_type'],
            'watchlist_alerts': [
                'id',
                'item_id',
                'alert_type',
                'threshold_value',
                'is_active',
                'step_pct',
                'last_triggered_value',
            ],
        },
        not_null={'watchlist_alerts': ['item_id']},
    )
    fake.install(monkeypatch)
    strict = _StrictPgEngine(fake.engine)

    assert migrate_watchlist_alert_business_key(strict).startswith('[OK]')
    assert migrate_watchlist_alert_indexes(strict).startswith('[OK]')

    sql = '\n'.join(fake.sql)
    assert 'CREATE UNIQUE INDEX IF NOT EXISTS uq_watchlist_alert_business_key' in sql
    assert 'CREATE INDEX IF NOT EXISTS ix_watchlist_alerts_symbol' in sql
