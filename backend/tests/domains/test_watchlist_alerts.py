# -*- coding: utf-8 -*-
"""自选提醒：家庭设置 / 逐标的 CRUD / 扫描投递契约。

分层：
- 触发判据的纯函数回归在 `tests/services/test_watchlist_alert_rules.py`；
- 本文件测编排与接口：多租户隔离、一次性语义、按行情日期去重、按周去重。
"""

from datetime import date, timedelta

import pytest

from app.domains.notification.models import Notification
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import Security
from app.domains.watchlist.models import WatchlistAlert, WatchlistAlertSettings, WatchlistItem
from app.services.alerts import service as svc
from app.services.alerts.business_key import canonical_identity

BASE = '/api/watchlist'


def _make_item(db, symbol='SH600519', name='贵州茅台', family_id=1, asset_type='stock', venue='EXCHANGE'):
    item = WatchlistItem(symbol=symbol, name=name, family_id=family_id, asset_type=asset_type, venue=venue)
    db.add(item)
    db.commit()  # 请求会话是另一个连接，必须提交才可见
    return item


def _make_prices(db, symbol='SH600519', closes=(('2026-11-06', 1600.0), ('2026-11-07', 1500.0))):
    """造价格历史：closes 按日期升序给 (iso_date, close)。"""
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


def _rule(db, item, alert_type, threshold_value, **kwargs):
    """造规则行：业务键取自自选行（#3854 起规则不再要求 item_id，但测试仍以自选行当宿主）。"""
    # 业务键按 `business_key.canonical_identity` 归一：服务层写入走的是同一条归一，
    # 这里直接构造行也必须一致（存量自选行的 market 可能是空串）。
    symbol, market, venue, asset_type = canonical_identity(item.symbol, item.market, item.venue, item.asset_type)
    row = WatchlistAlert(
        item_id=item.id,
        family_id=item.family_id,
        symbol=symbol,
        market=market,
        venue=venue,
        asset_type=asset_type,
        alert_type=alert_type,
        threshold_value=threshold_value,
        **kwargs,
    )
    db.add(row)
    db.flush()
    return row


# ── 家庭设置 ──


def test_settings_defaults_are_not_persisted(client, db):
    """没有任何配置行时，GET 返回代码默认值且标 is_customized=False。"""
    resp = client.get(f'{BASE}/alerts/settings/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    by_type = {item['alert_type']: item for item in data['items']}
    assert by_type['CHANGE_PCT']['is_enabled'] is False
    assert by_type['CHANGE_PCT']['is_customized'] is False
    assert by_type['DRAWDOWN']['window_days'] == 60
    assert db.query(WatchlistAlertSettings).count() == 0


def test_settings_update_roundtrip(client, db):
    """PUT 落库后可读回，且只影响提交的类型。"""
    resp = client.put(
        f'{BASE}/alerts/settings/',
        json={
            'items': [
                {'alert_type': 'CHANGE_PCT', 'is_enabled': True, 'threshold_value': 3.5},
                {'alert_type': 'DRAWDOWN', 'is_enabled': True, 'threshold_value': 12, 'window_days': 120},
            ]
        },
    )
    assert resp.status_code == 200
    by_type = {item['alert_type']: item for item in resp.get_json()['data']['items']}
    assert by_type['CHANGE_PCT']['threshold_value'] == 3.5
    assert by_type['CHANGE_PCT']['is_customized'] is True
    assert by_type['DRAWDOWN']['window_days'] == 120
    assert db.query(WatchlistAlertSettings).count() == 2


@pytest.mark.parametrize(
    'payload',
    [
        {'alert_type': 'CHANGE_PCT', 'is_enabled': True, 'threshold_value': 0.1},  # 低于下界
        {'alert_type': 'CHANGE_PCT', 'is_enabled': True, 'threshold_value': 99},  # 高于上界
        {'alert_type': 'PRICE_UP', 'is_enabled': True, 'threshold_value': 5},  # 到价不设家庭默认
        {'alert_type': 'DRAWDOWN', 'is_enabled': True, 'threshold_value': 10, 'window_days': 2},
    ],
)
def test_settings_rejects_out_of_range(client, payload):
    """越界一律 422 + 统一信封（error_code=1001），不静默回落默认值。"""
    resp = client.put(f'{BASE}/alerts/settings/', json={'items': [payload]})
    assert resp.status_code == 422
    body = resp.get_json()
    assert body['error_code'] == 1001
    assert body['message']


# ── 逐标的规则 + 多租户隔离 ──


def test_item_alert_crud(client, db):
    item = _make_item(db)
    resp = client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'PRICE_UP', 'threshold_value': 1800},
    )
    assert resp.status_code == 200
    created = resp.get_json()['data']
    assert created['alert_type'] == 'PRICE_UP'
    assert created['is_active'] is True

    # 再次提交同类型 → 覆盖而不是新增
    again = client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'PRICE_UP', 'threshold_value': 1750},
    )
    assert again.status_code == 200
    assert again.get_json()['data']['id'] == created['id']
    assert db.query(WatchlistAlert).count() == 1

    patched = client.patch(f'{BASE}/alerts/{created["id"]}/', json={'is_active': False})
    assert patched.status_code == 200
    assert patched.get_json()['data']['is_active'] is False

    detail = client.get(f'{BASE}/items/{item.id}/alerts/')
    assert detail.status_code == 200
    body = detail.get_json()['data']
    assert body['item']['symbol'] == 'SH600519'
    assert len(body['rules']) == 1
    assert body['effective']['CHANGE_PCT']['source'] == 'off'

    deleted = client.delete(f'{BASE}/alerts/{created["id"]}/')
    assert deleted.status_code == 200
    assert db.query(WatchlistAlert).count() == 0


def test_cross_family_access_is_404(client, db):
    """他家庭的标的与规则一律 404（不泄漏「存在但不属于你」）。"""
    other = _make_item(db, symbol='SZ000001', name='平安银行', family_id=2)
    other_rule = _rule(db, other, alert_type='PRICE_DOWN', threshold_value=9.0)
    db.add(other_rule)
    db.commit()

    assert client.get(f'{BASE}/items/{other.id}/alerts/').status_code == 404
    assert (
        client.post(
            f'{BASE}/items/{other.id}/alerts/', json={'alert_type': 'PRICE_UP', 'threshold_value': 10}
        ).status_code
        == 404
    )
    assert client.patch(f'{BASE}/alerts/{other_rule.id}/', json={'is_active': False}).status_code == 404
    assert client.delete(f'{BASE}/alerts/{other_rule.id}/').status_code == 404


def test_item_alert_rejects_bad_threshold(client, db):
    item = _make_item(db)
    resp = client.post(f'{BASE}/items/{item.id}/alerts/', json={'alert_type': 'CHANGE_PCT', 'threshold_value': 200})
    assert resp.status_code == 422
    assert resp.get_json()['error_code'] == 1001


# ── 扫描投递 ──


def test_price_alert_fires_once_then_auto_disables(client, db):
    item = _make_item(db)
    _rule(db, item, alert_type='PRICE_UP', threshold_value=1500.0)
    _make_prices(db, closes=(('2026-11-06', 1600.0), ('2026-11-07', 1520.0)))
    db.flush()

    first = svc.refresh_alerts(db, 1)
    assert first['created'] == 1
    note = db.query(Notification).filter(Notification.family_id == 1).one()
    assert note.category == 'watchlist'
    assert note.level == 'P1'
    assert '到价提醒' in note.title

    rule = db.query(WatchlistAlert).one()
    assert rule.is_active is False
    assert rule.last_triggered_at is not None

    # 已自动停用 → 再扫不产生新消息
    assert svc.refresh_alerts(db, 1)['created'] == 0


def test_pct_alert_dedups_by_quote_date_not_today(client, db):
    """跌幅去重锚点是行情日期：同一份行情跨天不重复提醒。"""
    item = _make_item(db)
    _rule(db, item, alert_type='CHANGE_PCT', threshold_value=5.0)
    _make_prices(db, closes=(('2026-11-06', 100.0), ('2026-11-07', 94.0)))
    db.flush()

    assert svc.refresh_alerts(db, 1)['created'] == 1
    # 换一个「今天」仍然不该重复
    assert svc.refresh_alerts(db, 1, today=date(2026, 11, 8))['created'] == 0
    assert svc.refresh_alerts(db, 1, today=date(2026, 11, 9))['created'] == 0

    # 新的下跌行情（新日期）→ 新的提醒
    _make_prices(db, closes=(('2026-11-10', 88.0),))
    assert svc.refresh_alerts(db, 1)['created'] == 1


def test_pct_alert_ignores_rise(client, db):
    """只报下跌：涨 8% 不触发「跌幅提醒」。"""
    item = _make_item(db)
    _rule(db, item, alert_type='CHANGE_PCT', threshold_value=5.0)
    _make_prices(db, closes=(('2026-11-06', 100.0), ('2026-11-07', 108.0)))
    db.flush()
    assert svc.refresh_alerts(db, 1)['created'] == 0


def test_family_default_applies_to_all_items_and_item_rule_overrides(client, db):
    """家庭默认对全部自选生效；单标的规则覆盖阈值。"""
    item_a = _make_item(db, symbol='SH600519', name='茅台')
    item_b = _make_item(db, symbol='SZ000001', name='平安')
    _rule(db, item_b, alert_type='CHANGE_PCT', threshold_value=9.0)
    db.add(WatchlistAlertSettings(family_id=1, alert_type='CHANGE_PCT', is_enabled=True, threshold_value=5.0))
    _make_prices(db, symbol='SH600519', closes=(('2026-11-06', 100.0), ('2026-11-07', 94.0)))
    _make_prices(db, symbol='SZ000001', closes=(('2026-11-06', 10.0), ('2026-11-07', 9.4)))
    db.flush()

    stats = svc.refresh_alerts(db, 1)
    # 茅台走家庭默认 5% → 触发；平安有自己的 9% 线 → 不触发
    assert stats['created'] == 1
    note = db.query(Notification).one()
    assert 'SH600519' in note.source_key


def test_drawdown_alert_weekly_dedup(client, db):
    """回撤按「周」去重：同一周内只提醒一次，跨周新行情再提醒。"""
    item = _make_item(db)
    _rule(db, item, alert_type='DRAWDOWN', threshold_value=10.0)
    db.add(
        WatchlistAlertSettings(
            family_id=1, alert_type='DRAWDOWN', is_enabled=False, threshold_value=10.0, window_days=60
        )
    )
    _make_prices(db, closes=(('2026-11-02', 100.0), ('2026-11-03', 85.0)))
    db.flush()

    assert svc.refresh_alerts(db, 1)['created'] == 1
    assert svc.refresh_alerts(db, 1)['created'] == 0

    # 下一周的行情（仍是破线状态）→ 新的一周，允许再提醒一次
    _make_prices(db, closes=(('2026-11-10', 84.0),))
    assert svc.refresh_alerts(db, 1)['created'] == 1


def test_no_rules_no_scan(client, db):
    """没有任何提醒配置时扫描直接短路，不查行情、不写通知。"""
    _make_item(db)
    _make_prices(db, closes=(('2026-11-06', 100.0), ('2026-11-07', 90.0)))
    db.flush()
    stats = svc.refresh_alerts(db, 1)
    assert stats == {'evaluated': 0, 'created': 0, 'triggered': []}
    assert db.query(Notification).count() == 0


def test_scan_only_touches_own_family(client, db):
    """扫描只对本家庭生效：他家庭的规则不会被触发、不会写他家庭的通知。"""
    mine = _make_item(db, symbol='SH600519', family_id=1)
    other = _make_item(db, symbol='SZ000001', name='平安', family_id=2)
    _rule(db, other, alert_type='PRICE_UP', threshold_value=9.0)
    _make_prices(db, symbol='SH600519', closes=(('2026-11-06', 1600.0), ('2026-11-07', 1500.0)))
    _make_prices(db, symbol='SZ000001', closes=(('2026-11-06', 10.0), ('2026-11-07', 9.5)))
    db.flush()

    assert svc.refresh_alerts(db, 1)['created'] == 0
    assert db.query(Notification).count() == 0
    assert db.query(WatchlistAlert).filter(WatchlistAlert.item_id == other.id).one().is_active is True
    assert db.query(WatchlistAlert).filter(WatchlistAlert.item_id == mine.id).count() == 0


def test_quote_window_high_limits_false_positive(client, db):
    """窗口高点之外的旧高点不参与回撤：窗口 5 日时，半年前的高点不算。"""
    item = _make_item(db)
    _rule(db, item, alert_type='DRAWDOWN', threshold_value=10.0)
    db.add(
        WatchlistAlertSettings(
            family_id=1, alert_type='DRAWDOWN', is_enabled=False, threshold_value=10.0, window_days=5
        )
    )
    old_day = (date.today() - timedelta(days=200)).isoformat()
    recent = (date.today() - timedelta(days=2)).isoformat()
    _make_prices(db, closes=((old_day, 100.0), (recent, 95.0)))
    db.flush()

    assert svc.refresh_alerts(db, 1)['created'] == 0


# ── 提醒中心一览（源 CNB #1684） ──


def test_alerts_overview_lists_all_items_with_rules_and_quote(client, db):
    """overview = 全部自选（含未设规则的）+ 规则 + 生效口径 + 最新报价；只读不扫描。"""
    item = _make_item(db)
    _rule(db, item, alert_type='PRICE_UP', threshold_value=1500.0)
    _make_prices(db, closes=(('2026-11-06', 1600.0), ('2026-11-07', 1520.0)))
    db.flush()

    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert len(data['items']) == 1
    row = data['items'][0]
    assert row['item']['symbol'] == 'SH600519'
    assert row['has_quote'] is True
    assert row['quote']['latest'] == 1520.0
    assert row['quote']['as_of'] == '2026-11-07'
    assert [r['alert_type'] for r in row['rules']] == ['PRICE_UP']
    assert row['effective']['CHANGE_PCT']['source'] == 'off'
    assert 'defaults' in data and 'settings' in data
    # 只读：不触发扫描（没有通知产生、规则未被停用）
    assert db.query(Notification).count() == 0
    assert db.query(WatchlistAlert).one().is_active is True


def test_alerts_overview_is_family_scoped(client, db):
    """他家庭的自选不出现在本人 overview 里。"""
    _make_item(db, symbol='SH600519', family_id=1)
    _make_item(db, symbol='SZ000001', name='平安银行', family_id=2)
    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.status_code == 200
    symbols = [row['item']['symbol'] for row in resp.get_json()['data']['items']]
    assert symbols == ['SH600519']


def test_alerts_overview_marks_no_quote_type(client, db):
    """经理/投顾组合没有行情：has_quote=False，报价字段为 null（不拿 0 兜底）。"""
    db.add(WatchlistItem(symbol='MGR_0001', name='某经理', family_id=1, asset_type='manager', venue='', market=''))
    db.commit()
    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.status_code == 200
    row = resp.get_json()['data']['items'][0]
    assert row['has_quote'] is False
    assert row['quote']['latest'] is None


# ── 展示名（源 CNB #1684 二轮：名称显示成编码） ──


def test_overview_resolves_name_from_catalog_when_snapshot_missing(client, db):
    """快照缺失（历史导入 / 买入自动入自选无 name）时走反查链，不回退成编码。"""
    item = WatchlistItem(symbol='SH600519', name=None, family_id=1, asset_type='stock', venue='EXCHANGE')
    db.add(item)
    db.commit()
    security = db.query(Security).filter(Security.symbol == 'SH600519').first()
    if security is None:
        security = Security(symbol='SH600519', name='贵州茅台', market='CN_A', type='stock')
        db.add(security)
        db.commit()

    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['items'][0]['item']['name'] == '贵州茅台'


def test_overview_prefers_name_snapshot_over_catalog(client, db):
    """快照优先（#1508）：库里有名字就用它，不去反查（防同码撞错名）。"""
    _make_item(db, symbol='SH600519', name='我自己的叫法')
    db.add(Security(symbol='SH600519', name='贵州茅台', market='CN_A', type='stock'))
    db.commit()
    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.get_json()['data']['items'][0]['item']['name'] == '我自己的叫法'


def test_overview_falls_back_to_symbol_when_nothing_known(client, db):
    """快照与名录都查不到 ⇒ symbol 兜底（不造一个假名字）。"""
    _make_item(db, symbol='SH999999', name=None)
    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.get_json()['data']['items'][0]['item']['name'] == 'SH999999'


def test_item_alerts_resolves_name_too(client, db):
    """抽屉那条端点同口径（否则抽屉与中心页两处名字不一致）。"""
    item = _make_item(db, symbol='SH600519', name=None)
    db.add(Security(symbol='SH600519', name='贵州茅台', market='CN_A', type='stock'))
    db.commit()
    resp = client.get(f'{BASE}/items/{item.id}/alerts/')
    assert resp.status_code == 200
    assert resp.get_json()['data']['item']['name'] == '贵州茅台'


# ── 配额（免费 10 条 / 付费不限，源 CNB #1684 二轮） ──


def _grant_any_entitlement(db, family_id=1):
    """给家庭一条权益 ⇒ 视为付费（与 product_pro_status 的 paywall_required 同源）。"""
    from datetime import datetime

    from app.domains.entitlements.models import Entitlement

    db.merge(
        Entitlement(
            family_id=family_id,
            feature='pro-insight',
            granted=True,
            granted_at=datetime.utcnow(),
            source='test',
        )
    )
    db.commit()


def test_overview_reports_quota_free(client, db):
    _make_item(db)
    data = client.get(f'{BASE}/alerts/overview/').get_json()['data']
    assert data['quota']['limit'] == 10
    assert data['quota']['used'] == 0
    assert data['quota']['is_paid'] is False


def test_overview_reports_unlimited_quota_for_paid_family(client, db):
    _make_item(db)
    _grant_any_entitlement(db)
    data = client.get(f'{BASE}/alerts/overview/').get_json()['data']
    assert data['quota']['limit'] is None
    assert data['quota']['is_paid'] is True


def test_free_family_blocked_at_ten_rules(client, db):
    """免费家庭第 11 条被拦（429 + 专用错误码），且不落库。"""
    items = []
    for i in range(11):
        items.append(_make_item(db, symbol=f'SH60{i:04d}', name=f'标的{i}'))
    # 前 10 条：分散到 3 只标的 × 各类型
    combos = [
        (items[0], 'PRICE_UP', 100.0),
        (items[0], 'PRICE_DOWN', 90.0),
        (items[0], 'CHANGE_PCT', 5.0),
        (items[0], 'DRAWDOWN', 10.0),
        (items[1], 'PRICE_UP', 100.0),
        (items[1], 'PRICE_DOWN', 90.0),
        (items[1], 'CHANGE_PCT', 5.0),
        (items[1], 'DRAWDOWN', 10.0),
        (items[2], 'PRICE_UP', 100.0),
        (items[2], 'PRICE_DOWN', 90.0),
    ]
    for item, alert_type, threshold in combos:
        resp = client.post(
            f'{BASE}/items/{item.id}/alerts/',
            json={'alert_type': alert_type, 'threshold_value': threshold},
        )
        assert resp.status_code == 200, resp.get_json()
    assert db.query(WatchlistAlert).count() == 10

    over = client.post(
        f'{BASE}/items/{items[2].id}/alerts/',
        json={'alert_type': 'CHANGE_PCT', 'threshold_value': 5.0},
    )
    assert over.status_code == 429
    body = over.get_json()
    assert body['error_code'] == 3006
    assert db.query(WatchlistAlert).count() == 10  # 超限不落库


def test_paid_family_not_blocked(client, db):
    """付费家庭（任一权益 granted）不受 10 条限制。"""
    _make_item(db)
    _grant_any_entitlement(db)
    for i in range(12):
        symbol = f'SH61{i:04d}'
        item = _make_item(db, symbol=symbol, name=f'标的{i}')
        resp = client.post(
            f'{BASE}/items/{item.id}/alerts/',
            json={'alert_type': 'PRICE_UP', 'threshold_value': 100.0},
        )
        assert resp.status_code == 200, resp.get_json()
    assert db.query(WatchlistAlert).count() == 12


def test_updating_existing_rule_does_not_consume_quota(client, db):
    """改阈值 / 覆盖既有规则不增条数 ⇒ 到上限后仍可改。"""
    item = _make_item(db)
    for alert_type, threshold in (
        ('PRICE_UP', 100.0),
        ('PRICE_DOWN', 90.0),
        ('CHANGE_PCT', 5.0),
        ('DRAWDOWN', 10.0),
    ):
        client.post(
            f'{BASE}/items/{item.id}/alerts/',
            json={'alert_type': alert_type, 'threshold_value': threshold},
        )
    for i in range(6):
        other = _make_item(db, symbol=f'SH62{i:04d}', name=f'标的{i}')
        client.post(
            f'{BASE}/items/{other.id}/alerts/',
            json={'alert_type': 'PRICE_UP', 'threshold_value': 100.0},
        )
    assert db.query(WatchlistAlert).count() == 10
    # 覆盖既有规则（改阈值）仍 200
    again = client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'PRICE_UP', 'threshold_value': 120.0},
    )
    assert again.status_code == 200
    assert db.query(WatchlistAlert).count() == 10


def test_disabled_rule_still_counts(client, db):
    """停用的规则仍占额度（否则「关掉再新增」能绕过上限）。"""
    from app.services.alerts import quota as alert_quota

    item = _make_item(db)
    client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'PRICE_UP', 'threshold_value': 100.0, 'is_active': False},
    )
    assert alert_quota.count_rules(db, 1) == 1


def test_notification_title_uses_resolved_name(client, db):
    """扫描投递的标题也用解析后的名字（此前是编码）。"""
    item = _make_item(db, symbol='SH600519', name=None)
    _rule(db, item, alert_type='PRICE_UP', threshold_value=1500.0)
    _make_prices(db, closes=(('2026-11-06', 1600.0), ('2026-11-07', 1520.0)))
    # _make_prices 已建 securities 行，这里把名字改成正式名（原快照缺失）
    sec = db.query(Security).filter(Security.symbol == 'SH600519').one()
    sec.name = '贵州茅台'
    db.commit()

    svc.refresh_alerts(db, 1)
    note = db.query(Notification).first()
    assert note is not None
    assert '贵州茅台' in note.title


def test_overview_uses_index_catalog_for_index_and_no_fund_fallback(client, db):
    """指数只认 index_catalog（#1497）：不回退 funds，查不到就显示代码而不是错名。"""
    from app.domains.funds.models import Fund
    from app.domains.indices.models import IndexCatalog

    db.add(Fund(fund_code='000300', name='德邦德利货币A'))
    db.add(IndexCatalog(index_code='000300', name='沪深300'))
    _make_item(db, symbol='SH000300', name=None, asset_type='index')
    db.commit()
    data = client.get(f'{BASE}/alerts/overview/').get_json()['data']
    assert data['items'][0]['item']['name'] == '沪深300'


def test_overview_uses_bare_code_fallback_for_exchange_fund(client, db):
    """场内 ETF 带前缀码，funds 按裸码存名 ⇒ 裸码回退（#1497），否则名称退化成代码。"""
    from app.domains.funds.models import Fund

    db.add(Fund(fund_code='159857', name='光伏ETF'))
    _make_item(db, symbol='SZ159857', name=None, asset_type='etf')
    db.commit()
    data = client.get(f'{BASE}/alerts/overview/').get_json()['data']
    assert data['items'][0]['item']['name'] == '光伏ETF'


def test_overview_resolves_manager_name(client, db):
    """基金经理（MGR_ 前缀）的名称只读 managers 表，此前会显示 sha256 派生码。"""
    from app.domains.funds.models import Manager

    db.add(Manager(mgr_code='1234567', name='张三'))
    _make_item(db, symbol='MGR_1234567', name=None, asset_type='manager', venue='')
    db.commit()
    data = client.get(f'{BASE}/alerts/overview/').get_json()['data']
    assert data['items'][0]['item']['name'] == '张三'


# ── 2026-12-19：单日涨幅 / 持有收益率步进 / 触发记录 / 持仓与预设分类 ──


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


def test_change_up_triggers_on_rise_only(client, db):
    item = _make_item(db)
    _rule(db, item, alert_type='CHANGE_UP', threshold_value=5.0)
    _make_prices(db, closes=(('2026-11-06', 100.0), ('2026-11-07', 108.0)))
    db.flush()
    assert svc.refresh_alerts(db, 1)['created'] == 1
    note = db.query(Notification).one()
    assert '单日涨幅' in note.title

    # 下跌不触发
    other = _make_item(db, symbol='SZ000001', name='平安')
    _rule(db, other, alert_type='CHANGE_UP', threshold_value=5.0)
    _make_prices(db, symbol='SZ000001', closes=(('2026-11-06', 10.0), ('2026-11-07', 9.0)))
    db.flush()
    assert svc.refresh_alerts(db, 1)['created'] == 0


def test_change_up_family_default_settings(client, db):
    resp = client.put(
        f'{BASE}/alerts/settings/',
        json={'items': [{'alert_type': 'CHANGE_UP', 'is_enabled': True, 'threshold_value': 4}]},
    )
    assert resp.status_code == 200
    by_type = {item['alert_type']: item for item in resp.get_json()['data']['items']}
    assert by_type['CHANGE_UP']['threshold_value'] == 4.0


def test_holding_return_alert_steps_and_resets(client, db):
    item = _make_item(db)
    _make_position(db)  # 成本 100 元
    _rule(db, item, 'HOLDING_RETURN_UP', 8.0, step_pct=5.0)
    _make_prices(db, closes=(('2026-11-06', 105.0), ('2026-11-07', 110.0)))  # +10%
    db.flush()

    assert svc.refresh_alerts(db, 1)['created'] == 1
    rule = db.query(WatchlistAlert).one()
    assert rule.is_active is True
    assert rule.last_triggered_value == pytest.approx(10.0)
    assert rule.last_triggered_at is not None
    assert db.query(Notification).one().level == 'P2'

    # 同一份行情不重复
    assert svc.refresh_alerts(db, 1)['created'] == 0
    # 再涨 4 个百分点（未到步进 5）→ 不重复
    _make_prices(db, closes=(('2026-11-08', 114.0),))
    assert svc.refresh_alerts(db, 1)['created'] == 0
    # 再涨到 +16%（相对上次 +6）→ 再次提醒
    _make_prices(db, closes=(('2026-11-09', 116.0),))
    assert svc.refresh_alerts(db, 1)['created'] == 1
    db.refresh(rule)
    assert rule.last_triggered_value == pytest.approx(16.0)

    # 回落到阈值以下 → 重置步进状态；再次越线重新提醒
    _make_prices(db, closes=(('2026-11-10', 105.0),))
    assert svc.refresh_alerts(db, 1)['created'] == 0
    db.refresh(rule)
    assert rule.last_triggered_value is None
    _make_prices(db, closes=(('2026-11-11', 110.0),))
    assert svc.refresh_alerts(db, 1)['created'] == 1


def test_holding_return_alert_skips_symbols_without_holdings(client, db):
    item = _make_item(db)
    _rule(db, item, alert_type='HOLDING_RETURN_UP', threshold_value=8.0, step_pct=5.0)
    _make_prices(db, closes=(('2026-11-06', 105.0), ('2026-11-07', 120.0)))
    db.flush()
    assert svc.refresh_alerts(db, 1)['created'] == 0


def test_holding_return_step_pct_roundtrip_and_bounds(client, db):
    item = _make_item(db)
    bad = client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'HOLDING_RETURN_UP', 'threshold_value': 20, 'step_pct': 0.1},
    )
    assert bad.status_code == 422
    ok = client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'HOLDING_RETURN_UP', 'threshold_value': 20, 'step_pct': 5},
    )
    assert ok.status_code == 200
    data = ok.get_json()['data']
    assert data['step_pct'] == 5.0
    assert data['last_triggered_value'] is None

    patched = client.patch(f'{BASE}/alerts/{data["id"]}/', json={'step_pct': 8})
    assert patched.status_code == 200
    assert patched.get_json()['data']['step_pct'] == 8.0

    other = client.post(
        f'{BASE}/items/{item.id}/alerts/',
        json={'alert_type': 'PRICE_UP', 'threshold_value': 1500, 'step_pct': 5},
    )
    assert other.status_code == 200
    assert other.get_json()['data']['step_pct'] is None


def test_alerts_history_returns_recent_triggers_family_scoped(client, db):
    mine = _make_item(db)
    _rule(db, mine, alert_type='PRICE_UP', threshold_value=1500.0)
    _make_prices(db, closes=(('2026-11-06', 1600.0), ('2026-11-07', 1520.0)))
    other = _make_item(db, symbol='SZ000001', name='平安', family_id=2)
    db.add(
        Notification(
            family_id=2,
            level='P1',
            category='watchlist',
            title='他家庭提醒',
            body='x',
            dedup_key='watchlist:other:1',
            source_type='watchlist_alert',
            source_key='SZ000001',
        )
    )
    db.flush()
    assert svc.refresh_alerts(db, 1)['created'] == 1
    db.commit()

    resp = client.get(f'{BASE}/alerts/history/')
    assert resp.status_code == 200
    items = resp.get_json()['data']['items']
    assert len(items) == 1
    assert '到价提醒' in items[0]['title']
    assert items[0]['source_key'] == 'SH600519'
    assert items[0]['created_at']

    limited = client.get(f'{BASE}/alerts/history/?limit=1')
    assert limited.status_code == 200
    assert limited.get_json()['data']['limit'] == 1


def test_overview_includes_holding_return_and_preset_category(client, db):
    item = _make_item(db)
    _make_position(db)
    _make_prices(db, closes=(('2026-11-06', 105.0), ('2026-11-07', 110.0)))
    db.flush()
    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.status_code == 200
    row = resp.get_json()['data']['items'][0]
    assert row['holding']['has_holding'] is True
    assert row['holding']['cost_price'] == pytest.approx(100.0)
    assert row['holding']['return_pct'] == pytest.approx(10.0)
    assert row['item']['preset_category'] == 'stock'


def test_overview_preset_category_for_fund_types(client, db):
    from app.domains.funds.models import Fund, FundType, FundVariety

    variety = FundVariety(name='债券型')
    db.add(variety)
    db.flush()
    ftype = FundType(name='债券型-长期纯债', variety_id=variety.id)
    db.add(ftype)
    db.flush()
    db.add(Fund(fund_code='110022', name='测试债基', fund_type_id=ftype.id, fund_variety_id=variety.id))
    db.add(WatchlistItem(symbol='110022', name='测试债基', family_id=1, asset_type='fund', venue='OTC'))
    db.commit()

    resp = client.get(f'{BASE}/alerts/overview/')
    assert resp.status_code == 200
    row = resp.get_json()['data']['items'][0]
    assert row['item']['preset_category'] == 'bond'
