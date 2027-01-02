# -*- coding: utf-8 -*-
"""提醒规则与自选解耦（#3854）：持仓可独立配规则、删自选不丢规则、业务键端点。

与 `tests/domains/test_watchlist_alerts.py` 的分工：
- 那个文件守**既有语义**（家庭默认、一次性到价、周去重、配额、旧端点兼容）；
- 本文件守**解耦后的新契约**：没有自选行也能配 / 触发、删自选规则仍在、
  旧 item 端点折算业务键、无行情品类拒绝创建。
"""

from datetime import date, datetime

import pytest

from app.domains.notification.models import Notification
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import Security
from app.domains.watchlist.models import WatchlistAlert, WatchlistItem
from app.services.alerts import service as svc

BASE = '/api/watchlist'
ALERTS = '/api/alerts'


def _make_item(db, symbol='SH600519', name='贵州茅台', family_id=1, asset_type='stock', venue='EXCHANGE'):
    item = WatchlistItem(symbol=symbol, name=name, family_id=family_id, asset_type=asset_type, venue=venue)
    db.add(item)
    db.commit()
    return item


def _make_position(db, symbol='SH600519', quantity=1_000_000, avg_price=1_000_000, family_id=1):
    from app.domains.positions.models import Position

    pos = Position(
        symbol=symbol,
        name='测试持仓',
        asset_type='stock',
        family_id=family_id,
        quantity=quantity,
        avg_price=avg_price,
        current_price=avg_price,
        ownership_status='active',
    )
    db.add(pos)
    db.commit()
    return pos


def _make_prices(db, symbol='SH600519', closes=(('2026-11-06', 105.0), ('2026-11-07', 110.0))):
    security = db.query(Security).filter(Security.symbol == symbol).first()
    if security is None:
        security = Security(symbol=symbol, name='测试证券', market='CN_A', type='stock')
        db.add(security)
        db.flush()
    for iso_day, close in closes:
        db.add(
            PriceHistory(
                security_id=security.id,
                symbol=symbol,
                trade_date=date.fromisoformat(iso_day),
                close=close,
            )
        )
    db.commit()


def test_single_target_detail_for_product_detail(client, db):
    """产品详情页的单标的详情（#3934）：标的既不在自选也无持仓，也能拿到规则口径与报价。"""
    _make_prices(db)  # SH600519：1600 → 110 区间由默认参数给
    resp = client.get(
        f'{ALERTS}/target/',
        query_string={'symbol': 'SH600519', 'market': 'SH', 'venue': 'EXCHANGE', 'asset_type': 'stock'},
    )
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['item']['symbol'] == 'SH600519'
    assert data['item']['id'] is None, '不在自选里时 id 为空——前端仍可据此建规则'
    assert data['item']['key'] == 'SH600519|CN_A|EXCHANGE|stock'
    assert data['rules'] == []
    assert data['has_quote'] is True
    assert data['quote']['latest'] is not None
    assert data['effective']['CHANGE_PCT']['source'] in ('family', 'off')
    assert data['holding']['has_holding'] is False

    # 建一条规则后再取：规则出现在同一形态里（详情页摘要与提醒中心同源）
    created = client.post(
        f'{ALERTS}/',
        json={
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'PRICE_UP',
            'threshold_value': 1500,
        },
    ).get_json()['data']
    again = client.get(f'{ALERTS}/target/', query_string={'symbol': 'SH600519'}).get_json()['data']
    assert [row['id'] for row in again['rules']] == [created['id']]
    assert again['effective']['CHANGE_PCT']['source'] in ('family', 'off')


def test_single_target_detail_requires_symbol(client, db):
    """缺代码是 400，不是「返回整页空态」（详情页据此不渲染入口）。"""
    assert client.get(f'{ALERTS}/target/').status_code == 400


def test_single_target_detail_infers_asset_type_from_rule(client, db):
    """只给代码（详情页拿到品类前的兜底）：从已有规则反推品类，报价与 `has_quote` 才对。"""
    _make_prices(db)
    client.post(
        f'{ALERTS}/',
        json={
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'PRICE_UP',
            'threshold_value': 1500,
        },
    )
    data = client.get(f'{ALERTS}/target/', query_string={'symbol': 'SH600519'}).get_json()['data']
    assert data['item']['asset_type'] == 'stock'
    assert data['quote']['latest'] is not None


def test_single_target_detail_marks_no_quote_type(client, db):
    """无行情品类（指数 / 经理 / 组合）：`has_quote=False`，详情页据此不渲染入口。"""
    resp = client.get(
        f'{ALERTS}/target/',
        query_string={'symbol': 'SH000300', 'market': 'CN_A', 'venue': 'EXCHANGE', 'asset_type': 'index'},
    )
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['has_quote'] is False
    assert data['quote']['latest'] is None


def test_holding_alert_without_watchlist_item(client, db):
    """只有持仓、一条自选都没有，也能建规则并被扫描投递（本卡的核心判据）。"""
    _make_position(db)  # 成本 100 元
    _make_prices(db)
    assert db.query(WatchlistItem).count() == 0

    resp = client.post(
        f'{ALERTS}/',
        json={
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'HOLDING_RETURN_UP',
            'threshold_value': 8,
            'step_pct': 5,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    created = resp.get_json()['data']
    assert created['item_id'] is None, '没有自选行时兼容列必须为 NULL（不是伪造一个 id）'
    assert created['symbol'] == 'SH600519'
    assert created['asset_type'] == 'stock'

    stats = svc.refresh_alerts(db, 1)
    assert stats['created'] == 1
    assert '持有收益率' in db.query(Notification).one().title


def test_deleting_watchlist_item_keeps_rule(client, db):
    """删自选只删自选：规则仍在（旧结构下 ON DELETE CASCADE 会把它一起删掉）。"""
    item = _make_item(db)
    _make_position(db)
    _make_prices(db)
    created = client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'HOLDING_RETURN_UP', 'threshold_value': 8, 'step_pct': 5},
    ).get_json()['data']

    assert client.delete(f'{BASE}/items/{item.id}/').status_code == 200
    assert db.query(WatchlistItem).count() == 0
    assert db.query(WatchlistAlert).count() == 1, '删自选不得级联删规则'

    rules = client.get(f'{ALERTS}/').get_json()['data']['items']
    assert [row['id'] for row in rules] == [created['id']]
    # 规则仍可触发（持仓还在）
    assert svc.refresh_alerts(db, 1)['created'] == 1


def test_legacy_item_endpoint_resolves_business_key(client, db):
    """旧 item 端点兼容一版：写入的规则必须带上业务键四段（不是只剩 item_id）。"""
    item = _make_item(db)
    resp = client.post(f'{BASE}/items/{item.id}/alerts/', json={'alert_type': 'PRICE_UP', 'threshold_value': 1800})
    assert resp.status_code == 200
    created = resp.get_json()['data']
    assert (created['symbol'], created['market'], created['venue'], created['asset_type']) == (
        'SH600519',
        'CN_A',
        'EXCHANGE',
        'stock',
    )
    assert created['item_id'] == item.id

    row = db.query(WatchlistAlert).one()
    assert row.family_id == 1
    assert row.symbol == 'SH600519'
    # 新资源读得到同一条（两套端点共用同一行，不是两份数据）
    assert client.get(f'{ALERTS}/').get_json()['data']['items'][0]['id'] == created['id']


def test_rule_only_target_is_listed_and_scanned(client, db):
    """既不在自选也不在持仓的标的：规则写进去了，就要能在一览里看到、并被扫描评估（源 CNB #1877）。

    此前读 / 扫描路径只遍历「自选 ∪ 持仓」⇒ 规则写进去却永不评估（配了永不响）。
    """
    _make_prices(db)  # 有行情，但既无自选行也无持仓
    assert db.query(WatchlistItem).count() == 0
    assert db.query(Position).count() == 0

    resp = client.post(
        f'{ALERTS}/',
        json={
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'PRICE_UP',
            'threshold_value': 105,
        },
    )
    assert resp.status_code == 200, resp.get_json()

    # 一覧里能看到这一行（source='alert'），且带着刚设的规则
    items = client.get('/api/alerts/overview/').get_json()['data']['items']
    assert [row['item']['symbol'] for row in items] == ['SH600519']
    assert items[0]['item']['source'] == 'alert'
    assert [r['alert_type'] for r in items[0]['rules']] == ['PRICE_UP']

    # 扫描也要评估它 ⇒ 触发并投递通知
    stats = svc.refresh_alerts(db, 1)
    assert stats['created'] == 1
    assert '涨到' in db.query(Notification).one().title


def test_rule_only_target_not_duplicated_when_also_in_watchlist(client, db):
    """同一业务键既在自选又有规则时，标的池只留一行（第三份是 `setdefault`，不重复）。"""
    _make_item(db)
    client.post(
        f'{ALERTS}/',
        json={
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'PRICE_UP',
            'threshold_value': 110,
        },
    )
    items = client.get('/api/alerts/overview/').get_json()['data']['items']
    assert len(items) == 1
    assert items[0]['item']['source'] == 'watchlist'


@pytest.mark.parametrize('asset_type', ['index', 'manager', 'portfolio'])
def test_unsupported_asset_type_rejected_with_reason(client, db, asset_type):
    """无行情品类拒绝建规则，且**说明原因**（否则用户看到的只是「保存失败」）。"""
    resp = client.post(
        f'{ALERTS}/',
        json={
            'symbol': 'SH000300',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': asset_type,
            'alert_type': 'PRICE_UP',
            'threshold_value': 4000,
        },
    )
    assert resp.status_code == 422
    message = resp.get_json()['message']
    assert '行情' in message and asset_type in message
    assert db.query(WatchlistAlert).count() == 0


# ── 套用预设模板批量端点（源 CNB #1877 P2：一次请求 + 一个事务、只补空缺） ──


def _preset_body(symbols: list[str], rules_: list[dict] | None = None) -> dict:
    return {
        'targets': [{'symbol': s, 'market': 'SH', 'venue': 'EXCHANGE', 'asset_type': 'stock'} for s in symbols],
        'rules': rules_ or [{'alert_type': 'CHANGE_PCT', 'threshold_value': 5}],
    }


def test_preset_apply_batch_creates_rules_in_one_request(client, db):
    """批量端点：一次请求给多只标的建规则（前端不再 for 循环串行发 150 次请求）。"""
    _make_item(db, symbol='SH600519')
    _make_item(db, symbol='SH601318', name='中国平安')
    resp = client.post(f'{ALERTS}/preset-apply/', json=_preset_body(['SH600519', 'SH601318']))
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['applied_items'] == 2
    assert data['created'] == 2
    assert db.query(WatchlistAlert).count() == 2
    assert sorted(row.alert_type for row in db.query(WatchlistAlert).all()) == ['CHANGE_PCT', 'CHANGE_PCT']


def test_preset_apply_batch_skips_existing_rules_without_overwriting(client, db):
    """只补空缺：已有同类规则（含停用 / 已触发）→ 跳过，不动用户自设的阈值与触发记录。"""
    _make_item(db, symbol='SH600519')
    _make_item(db, symbol='SH601318', name='中国平安')
    client.post(
        f'{ALERTS}/',
        json={
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'CHANGE_PCT',
            'threshold_value': 9,
        },
    )
    before = db.query(WatchlistAlert).filter(WatchlistAlert.symbol == 'SH600519').one()
    before_id, before_threshold = before.id, float(before.threshold_value)

    resp = client.post(f'{ALERTS}/preset-apply/', json=_preset_body(['SH600519', 'SH601318']))
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['skipped'] == 1
    assert data['created'] == 1
    assert data['applied_items'] == 1

    kept = db.query(WatchlistAlert).filter(WatchlistAlert.symbol == 'SH600519').one()
    assert kept.id == before_id
    assert float(kept.threshold_value) == before_threshold, '不得覆盖用户自设的阈值'
    assert db.query(WatchlistAlert).filter(WatchlistAlert.symbol == 'SH601318').count() == 1


def test_preset_apply_batch_quota_exceeded_rolls_back_whole_batch(client, db):
    """配额超限整批拒绝（429 / 3006）且**一行都不写**——半批写入补不回来。"""
    _make_item(db, symbol='SH600519')
    _make_item(db, symbol='SH601318', name='中国平安')
    _make_item(db, symbol='SZ000001', name='平安银行')
    # 先把额度用到 9/10：整批要新增 3 条 ⇒ 超限
    for index in range(9):
        client.post(
            f'{ALERTS}/',
            json={
                'symbol': f'SH60{index:04d}',
                'market': 'SH',
                'venue': 'EXCHANGE',
                'asset_type': 'stock',
                'alert_type': 'PRICE_UP',
                'threshold_value': 10 + index,
            },
        )
    assert db.query(WatchlistAlert).count() == 9

    resp = client.post(
        f'{ALERTS}/preset-apply/',
        json=_preset_body(['SH600519', 'SH601318', 'SZ000001']),
    )
    assert resp.status_code == 429, resp.get_json()
    assert resp.get_json()['error_code'] == 3006
    assert db.query(WatchlistAlert).count() == 9, '整批回滚：一条也不许新增'


def test_preset_apply_batch_skips_unsupported_asset_type_without_failing(client, db):
    """无行情品类（经理 / 投顾组合 / 指数）跳过并计数，不整批失败。"""
    _make_item(db, symbol='SH600519')
    body = {
        'targets': [
            {'symbol': 'SH600519', 'market': 'SH', 'venue': 'EXCHANGE', 'asset_type': 'stock'},
            {'symbol': 'SH000300', 'market': 'SH', 'venue': 'EXCHANGE', 'asset_type': 'index'},
        ],
        'rules': [{'alert_type': 'CHANGE_PCT', 'threshold_value': 5}],
    }
    resp = client.post(f'{ALERTS}/preset-apply/', json=body)
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['skipped_unsupported'] == 1
    assert data['created'] == 1
    assert data['applied_items'] == 1
    assert db.query(WatchlistAlert).count() == 1


# ── 批量操作端点（POST /api/alerts/batch/：一次请求 + 一个事务）──
#
# 覆盖面：混合 op、陈旧 / 跨家庭 id 计 skipped、配额与校验失败整批回滚、schema 边界。


def _batch(client, operations: list[dict]):
    return client.post(f'{ALERTS}/batch/', json={'operations': operations})


def _upsert_op(symbol='SH600519', alert_type='PRICE_UP', threshold_value=1500, **extra) -> dict:
    op = {
        'op': 'upsert',
        'symbol': symbol,
        'market': 'SH',
        'venue': 'EXCHANGE',
        'asset_type': 'stock',
        'alert_type': alert_type,
        'threshold_value': threshold_value,
    }
    op.update(extra)
    return op


def _create_rule(client, symbol='SH600519', alert_type='PRICE_UP', threshold_value=1500) -> dict:
    resp = client.post(
        f'{ALERTS}/',
        json={
            'symbol': symbol,
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': alert_type,
            'threshold_value': threshold_value,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()['data']


def test_batch_mixed_operations_in_one_request(client, db):
    """一次请求混合 4 种操作：upsert 新建 + 同键 upsert 覆盖 + patch 启停 + delete。"""
    patched = _create_rule(client, symbol='SH601318', alert_type='CHANGE_PCT', threshold_value=5)
    deleted = _create_rule(client, symbol='SZ000002', alert_type='PRICE_DOWN', threshold_value=10)
    fired_at = datetime(2026, 12, 1, 9, 30, 0)
    row = db.query(WatchlistAlert).filter(WatchlistAlert.id == patched['id']).one()
    row.last_triggered_at = fired_at
    db.commit()

    resp = _batch(
        client,
        [
            _upsert_op(symbol='SH600519', alert_type='PRICE_UP', threshold_value=1500),
            _upsert_op(symbol='SH600519', alert_type='PRICE_UP', threshold_value=1600),
            {'op': 'patch', 'id': patched['id'], 'is_active': False},
            {'op': 'delete', 'id': deleted['id']},
        ],
    )
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()['data'] == {'applied': 4, 'skipped': 0}

    db.expire_all()
    upserts = db.query(WatchlistAlert).filter(WatchlistAlert.symbol == 'SH600519').all()
    assert len(upserts) == 1, '同业务键同类型 upsert 是覆盖，不是新增第二行'
    assert float(upserts[0].threshold_value) == 1600.0

    kept = db.query(WatchlistAlert).filter(WatchlistAlert.id == patched['id']).one()
    assert not kept.is_active
    assert kept.last_triggered_at == fired_at, 'patch 走 update，不得清掉触发记录'
    assert db.query(WatchlistAlert).filter(WatchlistAlert.id == deleted['id']).first() is None


def test_batch_skips_stale_or_foreign_ids_without_failing(client, db):
    """陈旧 UI 的 id（不存在 / 不属本家庭）计入 skipped：不 404、不整批失败、原行不变。"""
    mine = _create_rule(client, symbol='SH600519', alert_type='PRICE_UP', threshold_value=1500)
    foreign = WatchlistAlert(
        family_id=2,
        symbol='SH601318',
        market='SH',
        venue='EXCHANGE',
        asset_type='stock',
        alert_type='PRICE_UP',
        threshold_value=12,
        is_active=True,
    )
    db.add(foreign)
    db.commit()
    foreign_id = foreign.id

    resp = _batch(
        client,
        [
            {'op': 'patch', 'id': mine['id'], 'threshold_value': 1550},
            {'op': 'patch', 'id': foreign_id, 'threshold_value': 99},
            {'op': 'delete', 'id': foreign_id},
            {'op': 'patch', 'id': 987654, 'is_active': False},
            {'op': 'delete', 'id': 987654},
        ],
    )
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()['data'] == {'applied': 1, 'skipped': 4}

    db.expire_all()
    kept = db.query(WatchlistAlert).filter(WatchlistAlert.id == mine['id']).one()
    assert float(kept.threshold_value) == 1550.0
    untouched = db.query(WatchlistAlert).filter(WatchlistAlert.id == foreign_id).one()
    assert untouched.family_id == 2
    assert float(untouched.threshold_value) == 12.0, '跨家庭行不得被改'
    assert bool(untouched.is_active) is True


def test_batch_quota_exceeded_rolls_back_whole_batch(client, db):
    """配额超限（免费 10 条）：429 / 3006 且**整批回滚**（前一条已 upsert 的也不留下）。"""
    for index in range(9):
        _create_rule(client, symbol=f'SH60{index:04d}', alert_type='PRICE_UP', threshold_value=10 + index)
    assert db.query(WatchlistAlert).count() == 9

    resp = _batch(
        client,
        [
            _upsert_op(symbol='SH600519', alert_type='PRICE_UP', threshold_value=1500),
            _upsert_op(symbol='SH601318', alert_type='PRICE_UP', threshold_value=1500),
        ],
    )
    assert resp.status_code == 429, resp.get_json()
    assert resp.get_json()['error_code'] == 3006
    db.expire_all()
    assert db.query(WatchlistAlert).count() == 9, '整批回滚：一条也不许新增'
    assert db.query(WatchlistAlert).filter(WatchlistAlert.symbol == 'SH600519').count() == 0


@pytest.mark.parametrize(
    'bad_op',
    [
        # 无行情品类（指数）
        {
            'op': 'upsert',
            'symbol': 'SH000300',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'index',
            'alert_type': 'PRICE_UP',
            'threshold_value': 4000,
        },
        # 阈值越界（到价上限 1_000_000 元）
        {
            'op': 'upsert',
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'PRICE_UP',
            'threshold_value': 2_000_000,
        },
        # 非持有收益率类却传了 step_pct
        {
            'op': 'upsert',
            'symbol': 'SH600519',
            'market': 'SH',
            'venue': 'EXCHANGE',
            'asset_type': 'stock',
            'alert_type': 'PRICE_UP',
            'threshold_value': 1500,
            'step_pct': 5,
        },
    ],
)
def test_batch_invalid_upsert_rolls_back_whole_batch(client, db, bad_op):
    """任一条 upsert 校验失败 → 422 且整批回滚（排在前面的合法 op 不得留下）。"""
    resp = _batch(client, [_upsert_op(symbol='SH601318', alert_type='PRICE_UP', threshold_value=1500), bad_op])
    assert resp.status_code == 422, resp.get_json()
    db.expire_all()
    assert db.query(WatchlistAlert).count() == 0, '整批回滚：前一条也不许留下'


def test_batch_invalid_patch_rolls_back_whole_batch(client, db):
    """patch 校验失败（非持有收益率类传 step_pct）→ 422 且前一条 patch 一并回滚。"""
    rule = _create_rule(client, symbol='SH600519', alert_type='PRICE_UP', threshold_value=1500)
    resp = _batch(
        client,
        [
            {'op': 'patch', 'id': rule['id'], 'threshold_value': 1600},
            {'op': 'patch', 'id': rule['id'], 'step_pct': 5},
        ],
    )
    assert resp.status_code == 422, resp.get_json()
    db.expire_all()
    kept = db.query(WatchlistAlert).filter(WatchlistAlert.id == rule['id']).one()
    assert float(kept.threshold_value) == 1500.0, '整批回滚：前一条 patch 也不生效'


def test_batch_schema_rejects_empty_oversized_and_unknown_op(client, db):
    """schema 边界：空数组 / 超 64 条 / 未知 op → 422；恰好 64 条合法。"""
    assert _batch(client, []).status_code == 422
    assert _batch(client, [{'op': 'nope', 'id': 1}]).status_code == 422
    oversized = [
        _upsert_op(symbol=f'SH60{index:04d}', alert_type='PRICE_UP', threshold_value=10 + index) for index in range(65)
    ]
    assert _batch(client, oversized).status_code == 422
    db.expire_all()
    assert db.query(WatchlistAlert).count() == 0, 'schema 拒绝时一行都不该写'

    # 恰好 64 条合法（用全部 skip 的 delete 避免撞配额）
    boundary = [{'op': 'delete', 'id': 900000 + index} for index in range(64)]
    resp = _batch(client, boundary)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()['data'] == {'applied': 0, 'skipped': 64}
