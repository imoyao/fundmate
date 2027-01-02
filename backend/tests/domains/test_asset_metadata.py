# -*- coding: utf-8 -*-
"""资产元数据按业务键归属（#3855）：持仓无自选行也能写笔记/标签/分组/特别关注。

口径：元数据的宿主是**标的**（业务键），不是「用户的某条自选」——
所以同一只标的在「持仓」与「自选」两侧命中的是同一行，删自选也不丢元数据。
"""

from datetime import date

from app.domains.asset_metadata.models import AssetMetadata
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem
from app.services.asset import asset_metadata as svc


def _holding(db, symbol='SH600519', asset_type='stock', family_id=1):
    pos = Position(
        symbol=symbol,
        name='贵州茅台',
        asset_type=asset_type,
        family_id=family_id,
        quantity=1_000_000,
        avg_price=1_000_000,
        current_price=1_000_000,
        ownership_status='active',
    )
    db.add(pos)
    db.commit()
    return pos


def _item(db, symbol='SH600519', asset_type='stock', market='', venue='EXCHANGE'):
    item = WatchlistItem(
        symbol=symbol,
        name='贵州茅台',
        family_id=1,
        asset_type=asset_type,
        market=market,
        venue=venue,
        status='HOLDING',
    )
    db.add(item)
    db.commit()
    return item


def test_holding_metadata_without_watchlist_item(db):
    """没有自选行，持仓也能写元数据并回读（停用「持仓即自选」后的能力由它承载）。"""
    _holding(db)
    identity = svc.metadata_identity('SH600519', '', 'EXCHANGE', 'stock')

    row = svc.upsert_metadata(
        db,
        1,
        identity,
        favorite=True,
        notes='持仓笔记',
        add_reason='长期观察',
        next_review_date=date(2027, 1, 4),
    )
    assert row.notes == '持仓笔记'
    assert db.query(WatchlistItem).count() == 0, '写元数据不得顺带创建自选行'

    again = svc.get_metadata(db, 1, identity)
    assert again is not None
    assert again.favorite is True
    assert again.favorite_at is not None
    assert again.notes == '持仓笔记'
    assert again.add_reason == '长期观察'
    assert again.next_review_date == date(2027, 1, 4)


def test_asset_metadata_shared_between_holding_and_watchlist(db):
    """同一只标的：自选侧身份（market 空串）与持仓侧身份（由代码推出）命中同一行。"""
    _item(db, market='')  # 存量自选行的空 market 形态
    item_identity = svc.metadata_identity('SH600519', '', 'EXCHANGE', 'stock')
    holding_identity = svc.metadata_identity('SH600519', 'SH', 'EXCHANGE', 'stock')
    assert svc.identity_key(item_identity) == svc.identity_key(holding_identity)

    svc.upsert_metadata(db, 1, item_identity, notes='自选里写的笔记')
    _holding(db)

    row = svc.get_metadata(db, 1, holding_identity)
    assert row is not None and row.notes == '自选里写的笔记'
    assert db.query(AssetMetadata).count() == 1, '两侧必须共用一行，不是两份元数据'

    # 批量读（列表装配用）也按同一身份命中
    loaded = svc.load_for_identities(db, 1, [item_identity, holding_identity])
    assert len(loaded) == 1


def test_metadata_groups_and_tags_replace(db):
    """分组 / 标签是整组替换语义（传空列表即清空，不传则不动）。"""
    from app.domains.watchlist.models import WatchlistGroup, WatchlistTagDef

    group = WatchlistGroup(name='核心仓', family_id=1)
    tag = WatchlistTagDef(name='长期', family_id=1)
    db.add_all([group, tag])
    db.commit()

    identity = svc.metadata_identity('SH600519', '', 'EXCHANGE', 'stock')
    svc.upsert_metadata(db, 1, identity, notes='x')
    svc.upsert_metadata(db, 1, identity, group_ids=[group.id], tag_ids=[tag.id])

    payload = svc.metadata_payload(svc.get_metadata(db, 1, identity), identity)
    assert payload['exists'] is True
    assert payload['group_ids'] == [group.id]
    assert payload['tag_ids'] == [tag.id]
    assert payload['notes'] == 'x', '不传的字段不得被覆盖'

    svc.upsert_metadata(db, 1, identity, group_ids=[], tag_ids=[])
    cleared = svc.metadata_payload(svc.get_metadata(db, 1, identity), identity)
    assert cleared['group_ids'] == [] and cleared['tag_ids'] == []


def test_legacy_item_endpoint_dual_writes_metadata(client, db):
    """旧 item 端点改元数据时**双写**到业务键元数据表（否则展示层双读会把它遮住）。"""
    item = _item(db, market='SH')
    identity = svc.metadata_identity('SH600519', 'SH', 'EXCHANGE', 'stock')
    svc.upsert_metadata(db, 1, identity, notes='旧笔记')
    db.commit()

    resp = client.patch(f'/api/watchlist/items/{item.id}/', json={'notes': '新笔记'})
    assert resp.status_code == 200, resp.get_json()

    row = svc.get_metadata(db, 1, identity)
    assert row is not None and row.notes == '新笔记', '旧端点写入必须同步到元数据表'

    # 特别关注同样双写
    assert client.post(f'/api/watchlist/items/{item.id}/favorite/').status_code == 200
    db.expire_all()
    assert svc.get_metadata(db, 1, identity).favorite is True


def test_audit_reports_candidates_without_mutating(db):
    """只读盘点：列出疑似「持仓自动入自选」的行，且**一行都不动**。"""
    from app.services.watchlist.watchlist_audit import audit_auto_join_candidates

    _holding(db)
    _holding(db, symbol='SZ000001')
    # 候选：HOLDING + 有活跃持仓 + 四个元数据字段全空 + 无分组/标签
    candidate = WatchlistItem(
        symbol='SH600519', name='贵州茅台', family_id=1, asset_type='stock', venue='EXCHANGE', status='HOLDING'
    )
    # 用户认领过的行（有备注）：不是候选
    claimed = WatchlistItem(
        symbol='SZ000001',
        name='平安银行',
        family_id=1,
        asset_type='stock',
        venue='EXCHANGE',
        status='HOLDING',
        notes='我自己写的笔记',
    )
    # 观察中的行（无活跃持仓）：不是候选
    watching = WatchlistItem(
        symbol='110022', name='测试债基', family_id=1, asset_type='fund', venue='OTC', status='WATCHING'
    )
    db.add_all([candidate, claimed, watching])
    db.commit()
    before = {row.id: (row.status, row.notes, row.favorite) for row in db.query(WatchlistItem).all()}

    report = audit_auto_join_candidates(db, 1)

    assert report['mutated'] is False
    assert report['total_holdings_rows'] == 2  # candidate + claimed
    assert report['candidate_count'] == 1
    assert [row['symbol'] for row in report['candidates']] == ['SH600519']

    after = {row.id: (row.status, row.notes, row.favorite) for row in db.query(WatchlistItem).all()}
    assert after == before, '盘点不得改动任何行'
    assert db.query(WatchlistItem).count() == 3, '盘点不得删行'


def test_holding_row_reads_metadata_without_watchlist_item(db):
    """展示层双读：持仓虚拟行**没有自选行**时也带元数据，并下发 `metadata_key`。"""
    from app.services.watchlist_display.holdings import list_holding_items

    _holding(db)
    svc.upsert_metadata(
        db,
        1,
        svc.metadata_identity('SH600519', 'SH', 'EXCHANGE', 'stock'),
        favorite=True,
        notes='持仓笔记',
    )
    db.commit()

    rows = list_holding_items(db, 1)
    row = next(item for item in rows if item['symbol'] == 'SH600519')
    assert row['id'] is None, '没有自选行时 id 仍为空（前端据此不再禁用编辑，改用 metadata_key）'
    assert row['metadata_key'] == 'SH600519|CN_A|EXCHANGE|stock', 'key 用归一后的身份，前端 PUT 才不会写到另一个键上'
    assert row['metadata_identity']['market'] == 'CN_A'
    assert row['notes'] == '持仓笔记'
    assert row['favorite'] is True


def test_put_endpoint_writes_metadata_without_watchlist_item(client, db):
    """接口层：持仓无自选行也能写元数据；未写过的标的返回空结构（不是 404）。"""
    _holding(db)
    resp = client.put(
        '/api/asset-metadata/',
        json={
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'notes': '接口写的笔记',
            'favorite': True,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['notes'] == '接口写的笔记'
    assert data['favorite'] is True
    assert db.query(WatchlistItem).count() == 0, '写元数据不得顺带创建自选行'

    got = client.get('/api/asset-metadata/?symbols=SH600519').get_json()['data']['items'][0]
    assert got['exists'] is True
    assert got['notes'] == '接口写的笔记'

    empty = client.get('/api/asset-metadata/?symbols=SZ000001').get_json()['data']['items'][0]
    assert empty['exists'] is False
    assert empty['favorite'] is False
    assert empty['group_ids'] == []


def test_put_endpoint_rejects_foreign_family_group(client, db):
    """分组归属校验：他人家庭的分组一律 422（不泄漏「存在但不属于你」）。"""
    from app.domains.watchlist.models import WatchlistGroup

    other = WatchlistGroup(name='别人家庭的分组', family_id=2, entity_type='ASSET')
    db.add(other)
    db.commit()

    resp = client.put(
        '/api/asset-metadata/',
        json={'symbol': 'SH600519', 'market': 'SH', 'venue': 'EXCHANGE', 'group_ids': [other.id]},
    )
    assert resp.status_code == 422
    assert resp.get_json()['message']
    assert db.query(AssetMetadata).count() == 0, '拒绝时不得留下半截写入'


def test_metadata_payload_without_row_is_empty_not_none(db):
    """没有元数据行时下发**空结构**（前端不必区分两套形状）。"""
    identity = svc.metadata_identity('SZ000001', '', 'EXCHANGE', 'stock')
    payload = svc.metadata_payload(None, identity)
    assert payload['exists'] is False
    assert payload['favorite'] is False
    assert payload['notes'] is None
    assert payload['group_ids'] == []
    assert db.query(AssetMetadata).count() == 0
