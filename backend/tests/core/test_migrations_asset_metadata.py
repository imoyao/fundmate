# -*- coding: utf-8 -*-
"""存量自选元数据 → 业务键元数据表的复制迁移（#3855）。

三条口径各一条判据：
1. **复制到位**：字段与两张关联表都搬过去，且身份按业务键归一（空 `market` 由 symbol 推出）；
2. **幂等**：重复执行第二遍不新增行（返回 `[SKIP]`）；
3. **按需复制**：没有任何元数据的自选行**不产生**空元数据行（避免把「按需存」变成全量堆）。
"""

from sqlalchemy import create_engine, text

# 注册模型（create_all 才能建出这些表）
import app.domains.asset_metadata.models  # noqa: F401,E402
import app.domains.watchlist.models  # noqa: F401,E402
from app.core.database import Base
from app.core.migrations_asset_metadata import migrate_asset_metadata_copy


def _engine(tmp_path):
    engine = create_engine(f'sqlite:///{(tmp_path / "meta-copy.db").as_posix()}')
    Base.metadata.create_all(engine)
    return engine


def _seed(engine):
    with engine.connect() as conn:
        conn.execute(
            text(
                'INSERT INTO watchlist (id, family_id, symbol, name, market, asset_type, venue, status, '
                'favorite, favorite_at, is_pinned, add_reason, notes) '
                "VALUES (1, 1, 'SH600519', '贵州茅台', '', 'stock', 'EXCHANGE', 'HOLDING', "
                "1, '2026-12-01', 0, '长期观察', '白酒龙头')"
            )
        )
        # 无元数据行：不应被复制
        conn.execute(
            text(
                'INSERT INTO watchlist (id, family_id, symbol, name, market, asset_type, venue, status) '
                "VALUES (2, 1, 'SZ000001', '平安银行', 'SZ', 'stock', 'EXCHANGE', 'WATCHING')"
            )
        )
        conn.execute(
            text("INSERT INTO watchlist_groups (id, family_id, name, entity_type) VALUES (7, 1, '核心仓', 'ASSET')")
        )
        conn.execute(text("INSERT INTO watchlist_tag_defs (id, family_id, name) VALUES (9, 1, '长期')"))
        conn.execute(text('INSERT INTO watchlist_item_group (item_id, group_id) VALUES (1, 7)'))
        conn.execute(text('INSERT INTO watchlist_item_tags (item_id, tag_id) VALUES (1, 9)'))
        conn.commit()


def test_copy_watchlist_metadata_to_business_key(tmp_path):
    engine = _engine(tmp_path)
    _seed(engine)

    result = migrate_asset_metadata_copy(engine)
    assert result.startswith('[OK]'), result

    with engine.connect() as conn:
        rows = conn.execute(
            text('SELECT family_id, symbol, market, venue, asset_type, favorite, notes, add_reason FROM asset_metadata')
        ).fetchall()
        groups = conn.execute(text('SELECT metadata_id, group_id FROM asset_metadata_groups')).fetchall()
        tags = conn.execute(text('SELECT metadata_id, tag_id FROM asset_metadata_tags')).fetchall()

    assert len(rows) == 1, '没有元数据的自选行不得产生空元数据行'
    row = rows[0]
    assert row.symbol == 'SH600519'
    # 身份归一：存量空 market 由 symbol 推出并收编为契约市场（否则与持仓侧是两个键）
    assert row.market == 'CN_A'
    assert row.venue == 'EXCHANGE'
    assert row.asset_type == 'stock'
    assert row.favorite in (1, True)
    assert row.notes == '白酒龙头'
    assert row.add_reason == '长期观察'
    assert len(groups) == 1 and groups[0][1] == 7
    assert len(tags) == 1 and tags[0][1] == 9

    # 幂等：第二遍什么都不做
    again = migrate_asset_metadata_copy(engine)
    assert again.startswith('[SKIP]'), again
    with engine.connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM asset_metadata')).scalar() == 1
        assert conn.execute(text('SELECT COUNT(*) FROM asset_metadata_groups')).scalar() == 1
        assert conn.execute(text('SELECT COUNT(*) FROM asset_metadata_tags')).scalar() == 1


def test_copy_fills_blank_fields_without_overwriting(tmp_path):
    """目标行已存在时只补空字段：用户在新表上改过的值不被旧数据覆盖。"""
    engine = _engine(tmp_path)
    _seed(engine)
    with engine.connect() as conn:
        conn.execute(
            text(
                'INSERT INTO asset_metadata (family_id, symbol, market, venue, asset_type, notes, add_reason) '
                "VALUES (1, 'SH600519', 'CN_A', 'EXCHANGE', 'stock', '新表上写的笔记', NULL)"
            )
        )
        conn.commit()

    migrate_asset_metadata_copy(engine)

    with engine.connect() as conn:
        notes, add_reason = conn.execute(
            text('SELECT notes, add_reason FROM asset_metadata WHERE symbol = :s'), {'s': 'SH600519'}
        ).one()
    assert notes == '新表上写的笔记', '已有值不得被旧数据覆盖'
    assert add_reason == '长期观察', '空字段应被补齐'
