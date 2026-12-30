# -*- coding: utf-8 -*-
"""自选同步 S1 的行为判据（口径见 ``services/watchlist/watchlist_sync.py`` 模块 docstring）。

四条硬边界各一条用例，另加两条解析/校验用例：

1. 超容量**预览就拦**、``apply`` 一行都不写（不允许「取前 N 条」）；
2. 正常导入是**一次批量写**，重跑幂等；
3. ``detach`` 默认**只停止跟随**（数据保留），``purge`` 才删且只删该来源；
4. 上游产品类型未登记时**跳过但不静默**（保留其它类型）。
"""

import pytest

from app.domains.watchlist.models import WatchlistItem
from app.services.watchlist import watchlist_sync as sync

FAMILY = 1


def _items(n: int, prefix: str = 'F') -> list:
    return [
        sync.FollowItem(code=f'{prefix}{i:04d}', name=f'基金{i}', asset_type='fund', market='', venue='OTC')
        for i in range(n)
    ]


def _fetch(items):
    return lambda provider, user_id, follow_type: list(items)


def _manual(db, symbol='M0001'):
    db.add(
        WatchlistItem(
            family_id=FAMILY,
            symbol=symbol,
            name='手加',
            market='',
            venue='OTC',
            asset_type='fund',
        )
    )
    db.commit()


def test_preview_blocks_when_over_capacity(db, monkeypatch):
    """超出剩余名额 ⇒ need_selection，且把「还能加几个」明确报出来。"""
    monkeypatch.setattr(sync, 'FREE_TOTAL_LIMIT', 3)
    _manual(db)
    _manual(db, 'M0002')  # 当前 2 条，剩 1 个名额

    out = sync.preview(db, FAMILY, 'qieman', fetch=_fetch(_items(3)))

    assert out['decision'] == 'need_selection'
    assert out['current_total'] == 2
    assert out['remaining_slots'] == 1
    assert out['would_add'] == 3
    assert out['overflow'] == 2


def test_apply_refuses_instead_of_partial_write(db, monkeypatch):
    """超容量时**一行都不写**：部分写入会让「哪些进了」变成没人说得清的状态。"""
    monkeypatch.setattr(sync, 'FREE_TOTAL_LIMIT', 2)
    _manual(db)

    out = sync.apply(db, FAMILY, 'qieman', fetch=_fetch(_items(3)))

    assert out['decision'] == 'need_selection'
    assert out['applied'] == 0
    assert db.query(WatchlistItem).filter(WatchlistItem.source == 'mcp:qieman').count() == 0


def test_apply_dedupes_upstream_duplicates(db):
    """上游同一只基金可能出现在多个分组里（真机 377 条就撞过 UNIQUE）。

    批量 INSERT 不像逐条 add 能静默忽略冲突，所以必须写入前按唯一键去重。
    """
    item = sync.FollowItem(code='011452', name='华泰柏瑞', asset_type='fund', market='', venue='OTC')
    dup = sync.FollowItem(code='011452', name='华泰柏瑞', asset_type='fund', market='', venue='OTC')

    out = sync.apply(db, FAMILY, 'ttfund', fetch=_fetch([item, dup, item]))

    assert out['applied'] == 1
    assert db.query(WatchlistItem).filter(WatchlistItem.source == 'connector:ttfund').count() == 1


def test_apply_writes_batch_and_is_idempotent(db):
    """正常导入写进来路标记，重跑不重复（已存在的键不计新增）。"""
    items = _items(2)

    first = sync.apply(db, FAMILY, 'qieman', fetch=_fetch(items))
    assert first['applied'] == 2

    rows = db.query(WatchlistItem).filter(WatchlistItem.source == 'mcp:qieman').all()
    assert len(rows) == 2
    assert {r.symbol for r in rows} == {i.code for i in items}
    assert all(r.sync_state == sync.SYNC_ACTIVE for r in rows)
    assert all(r.external_code == r.symbol for r in rows)

    second = sync.apply(db, FAMILY, 'qieman', fetch=_fetch(items))
    assert second['applied'] == 0
    assert db.query(WatchlistItem).filter(WatchlistItem.source == 'mcp:qieman').count() == 2


def test_detach_keeps_rows_and_purge_only_touches_its_own_source(db):
    """解除同步默认保留数据；purge 只删该来源，手工条目绝不能被动到。"""
    sync.apply(db, FAMILY, 'qieman', fetch=_fetch(_items(2)))
    _manual(db, 'HAND001')

    out = sync.detach(db, FAMILY, 'qieman')
    assert out == {'provider': 'qieman', 'source': 'mcp:qieman', 'purged': False, 'affected': 2}

    db.expire_all()
    kept = db.query(WatchlistItem).filter(WatchlistItem.source == 'mcp:qieman').all()
    assert len(kept) == 2, '解除同步不得删数据'
    assert all(r.sync_state == sync.SYNC_DETACHED and r.detached_at for r in kept)

    purged = sync.detach(db, FAMILY, 'qieman', purge=True)
    assert purged['affected'] == 2
    db.expire_all()
    assert db.query(WatchlistItem).filter(WatchlistItem.source == 'mcp:qieman').count() == 0
    assert db.query(WatchlistItem).filter(WatchlistItem.symbol == 'HAND001').count() == 1


def test_parse_follows_maps_po_and_fund_and_skips_unknown():
    text = (
        '{"content": [{"code": "ZH013136", "name": "组合", "prodType": "PO"},'
        ' {"code": "000001", "name": "基金", "prodType": "FUND"},'
        ' {"code": "ZZ1", "name": "未知", "prodType": "WEIRD"}], "totalElements": 3}'
    )
    items = sync.parse_follows_payload(text)

    assert [i.asset_type for i in items] == ['portfolio', 'fund']
    assert items[0].market == '' and items[0].venue == ''
    assert items[1].venue == 'OTC'


def test_unknown_provider_is_rejected_before_network():
    with pytest.raises(sync.WatchlistSyncError):
        sync.source_of('somewhere-else')


def test_parse_ttfund_zx_and_tg_shapes():
    """天天基金自选的两种清单：``zx_query`` 基金（有名称）/ ``tg_query`` 投顾（无名称）。"""
    zx = {
        'raw_result': {
            'body': {
                'query_result': {
                    'data': {
                        'zxActionResponse': {
                            'zxlist': [
                                {'fcode': '000001', 'shortname': '示例基金A', 'setTop': False},
                                {'fcode': '110022', 'shortname': '示例基金B', 'setTop': True},
                            ]
                        }
                    }
                }
            }
        }
    }
    tg = {'raw_result': {'body': {'tg_query_result': {'data': {'tgList': [{'fcode': 'FP14LGN', 'setTop': False}]}}}}}

    funds = sync.parse_ttfund_zx(zx)
    assert [(i.code, i.asset_type, i.venue) for i in funds] == [
        ('000001', 'fund', 'OTC'),
        ('110022', 'fund', 'OTC'),
    ]
    assert funds[0].name == '示例基金A'

    plans = sync.parse_ttfund_tg(tg)
    assert [(i.code, i.asset_type, i.name) for i in plans] == [('FP14LGN', 'portfolio', '')]


def test_parse_ttfund_tolerates_empty_and_garbage():
    """上游结构缺失时返回空列表，不抛异常（由上层按「0 条」呈现）。"""
    assert sync.parse_ttfund_zx({}) == []
    assert sync.parse_ttfund_tg({'raw_result': {'body': {}}}) == []


def test_parse_ttfund_tg_uses_upstream_name_when_present():
    """上游若直接带了名称字段，解析阶段就用，不再打公开接口补查。"""
    tg = {
        'raw_result': {
            'body': {'tg_query_result': {'data': {'tgList': [{'fcode': 'FP14LGN', 'name': '司南绝对收益组合'}]}}}
        }
    }
    assert sync.parse_ttfund_tg(tg)[0].name == '司南绝对收益组合'


def test_resolve_ttfund_advisor_names_local_first_then_fetch_and_cache(db, monkeypatch):
    """本地目录命中不打外网；缺失按需查公开接口并回填目录（展示链随之可用）。"""
    from app.domains.funds.models import AdvisorPortfolio
    from app.services.watchlist import watchlist_sync_advisor_names as names

    db.add(AdvisorPortfolio(code='XCOVSEX', platform='TIANTIAN', name='越海'))
    db.commit()
    called = []

    def fake_fetch(code):
        called.append(code)
        return {'FP14LGN': '司南绝对收益组合', 'UNAVAIL': None}.get(code)

    monkeypatch.setattr(names, 'fetch_ttfund_advisor_name', fake_fetch)

    out = names.resolve_ttfund_advisor_names(db, ['XCOVSEX', 'FP14LGN', 'UNAVAIL'])

    assert out == {'XCOVSEX': '越海', 'FP14LGN': '司南绝对收益组合'}
    assert called == ['FP14LGN', 'UNAVAIL']
    cached = db.query(AdvisorPortfolio).filter_by(code='FP14LGN').one()
    assert cached.name == '司南绝对收益组合' and cached.platform == 'TIANTIAN'
    assert db.query(AdvisorPortfolio).filter_by(code='UNAVAIL').count() == 0


def test_fetch_ttfund_follows_enriches_tg_names_and_apply_writes_them(db, monkeypatch):
    """天天自选导入端到端：投顾码补成名称后落库，预览与自选列表都不再显示编码。"""
    from app.services.connectors import registry
    from app.services.watchlist import watchlist_sync_advisor_names as names

    zx = {
        'raw_result': {
            'body': {
                'query_result': {
                    'data': {'zxActionResponse': {'zxlist': [{'fcode': '000001', 'shortname': '华夏成长'}]}}
                }
            }
        }
    }
    tg = {'raw_result': {'body': {'tg_query_result': {'data': {'tgList': [{'fcode': 'FP14LGN'}]}}}}}

    class FakeConnector:
        def invoke(self, user_id, skill_id, action, fields=None):
            return zx if 'zx_query' in (fields or {}) else tg

    monkeypatch.setattr(registry, 'get_connector', lambda _name: FakeConnector())
    monkeypatch.setattr(names, 'fetch_ttfund_advisor_name', lambda code: '司南绝对收益组合')

    follows = sync.fetch_ttfund_follows(1, db=db)
    assert {(i.code, i.name, i.asset_type) for i in follows} == {
        ('000001', '华夏成长', 'fund'),
        ('FP14LGN', '司南绝对收益组合', 'portfolio'),
    }

    preview = sync.preview(db, FAMILY, 'ttfund', user_id=1)
    assert {i['name'] for i in preview['items']} == {'华夏成长', '司南绝对收益组合'}

    sync.apply(db, FAMILY, 'ttfund', user_id=1)
    row = db.query(WatchlistItem).filter_by(symbol='FP14LGN').one()
    assert row.name == '司南绝对收益组合'


def test_backfill_empty_advisor_names_fills_snapshot_and_catalog(db, monkeypatch):
    """存量空名称的天天投顾行回填快照 + 目录，手工条目不被动，幂等。"""
    from app.domains.funds.models import AdvisorPortfolio
    from app.services.watchlist import watchlist_sync_advisor_names as names

    db.add(
        WatchlistItem(
            family_id=FAMILY,
            symbol='FP14LGN',
            name='',
            market='',
            venue='',
            asset_type='portfolio',
            source='connector:ttfund',
        )
    )
    db.add(
        WatchlistItem(
            family_id=FAMILY,
            symbol='HAND001',
            name='',
            market='',
            venue='',
            asset_type='portfolio',
            source='manual',
        )
    )
    db.commit()
    called = []
    monkeypatch.setattr(
        names,
        'fetch_ttfund_advisor_name',
        lambda code: (called.append(code), '司南绝对收益组合')[1],
    )

    out = names.backfill_empty_advisor_names(db, family_id=FAMILY, commit=True)

    assert out == {'scanned': 1, 'filled': 1}
    assert called == ['FP14LGN']
    assert db.query(WatchlistItem).filter_by(symbol='FP14LGN').one().name == '司南绝对收益组合'
    assert db.query(WatchlistItem).filter_by(symbol='HAND001').one().name == ''
    assert db.query(AdvisorPortfolio).filter_by(code='FP14LGN').one().platform == 'TIANTIAN'

    # 幂等：重跑不再打外网、不再回填
    called.clear()
    assert names.backfill_empty_advisor_names(db, family_id=FAMILY, commit=True) == {'scanned': 0, 'filled': 0}
    assert called == []


def test_apply_heals_existing_empty_name_advisor_rows(db, monkeypatch):
    """补名模块上线前落库的空名称行，重同步一次即自愈。"""
    from app.services.watchlist import watchlist_sync_advisor_names as names

    db.add(
        WatchlistItem(
            family_id=FAMILY,
            symbol='FP14LGN',
            name='',
            market='',
            venue='',
            asset_type='portfolio',
            source='connector:ttfund',
            sync_state=sync.SYNC_ACTIVE,
            external_code='FP14LGN',
        )
    )
    db.commit()
    monkeypatch.setattr(names, 'fetch_ttfund_advisor_name', lambda code: '司南绝对收益组合')

    sync.apply(db, FAMILY, 'ttfund', fetch=_fetch([]))

    assert db.query(WatchlistItem).filter_by(symbol='FP14LGN').one().name == '司南绝对收益组合'
