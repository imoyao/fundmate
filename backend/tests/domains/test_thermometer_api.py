# -*- coding: utf-8 -*-
"""温度计矩阵端点：路由可达、匿名/登录两条路径都不 500。"""


def _seed_watchlist(db, name, symbol='000001', tags=()):
    from app.domains.watchlist.models import WatchlistItem, WatchlistItemTag, WatchlistTagDef

    item = WatchlistItem(
        family_id=1, symbol=symbol, name=name, market='', venue='', asset_type='fund', status='WATCHING'
    )
    db.add(item)
    db.flush()
    for tag_name in tags:
        tag = WatchlistTagDef(family_id=1, name=tag_name)
        db.add(tag)
        db.flush()
        db.add(WatchlistItemTag(item_id=item.id, tag_id=tag.id))
    db.commit()
    return item


#: 开发态身份旁路：可选登录端点匿名请求不会回退默认家庭（刻意如此），
#: 故要验绑定必须显式带身份头。
AUTH = {'X-User-Id': '1'}


def test_list_thermometers_returns_matrix_and_bindings(client, db):
    _seed_watchlist(db, '华泰柏瑞红利低波ETF联接A', symbol='000002')
    resp = client.get('/api/thermometers/', headers=AUTH)
    assert resp.status_code == 200
    data = resp.json['data']
    keys = [item['key'] for item in data['items']]
    assert 'dividend' in keys and 'composite' in keys
    assert data['bindings']['dividend']['count'] >= 1
    # 没有数据源时必须是「暂无数据」，不能是 0（0 会被读成「超低温」）
    dividend = next(item for item in data['items'] if item['key'] == 'dividend')
    assert dividend['value'] is None
    assert dividend['level'] == '暂无数据'


def test_anonymous_request_gets_no_family_bindings(client, db):
    """公共温度人人可看，但「我持有什么」不能因匿名而漏出（默认家庭不算证据）。"""
    _seed_watchlist(db, '华泰柏瑞红利低波ETF联接A', symbol='000004')
    data = client.get('/api/thermometers/').json['data']
    assert data['products'] == []
    assert data['bindings'] == {}


def test_list_thermometers_is_public(client):
    """未登录也能看到公共温度（探市页免登录，D4）。"""
    resp = client.get('/api/thermometers/')
    assert resp.status_code == 200
    assert resp.json['data']['items']


def test_unknown_thermometer_returns_404(client):
    resp = client.get('/api/thermometers/not-exist/')
    assert resp.status_code == 404


def test_detail_returns_series_contract(client, db):
    _seed_watchlist(db, '某某主题A', symbol='000003')
    resp = client.get('/api/thermometers/dividend/?days=30', headers=AUTH)
    assert resp.status_code == 200
    data = resp.json['data']
    assert data['key'] == 'dividend'
    assert len(data['dates']) == len(data['values'])
    assert isinstance(data['zone_distribution'], dict)
    assert [zone['label'] for zone in data['zones']][:1] == ['超低温']


# ── 持仓拥挤度（CNB `#37` / GitHub #967）─────────────────────────────────────


def test_portfolio_crowding_card_is_anonymous_empty(client, db):
    """匿名请求：卡在矩阵里但值为 None（不因匿名漏出任何家庭持仓读数）。"""
    data = client.get('/api/thermometers/').json['data']
    card = next(item for item in data['items'] if item['key'] == 'portfolio_crowding')
    assert card['value'] is None
    assert card['level'] == '暂无数据'
    assert card['has_history'] is False
    assert card['zone_scheme'] == 'generic'


def test_portfolio_crowding_is_computed_for_logged_in_family(client, db, make_position):
    """登录后按家庭持仓现算：行业映射 + 拥挤度分位 → 卡上的加权值。"""
    from datetime import date

    from app.domains.securities.models import SecurityIndustryMap
    from app.domains.temperature.models import MarketMultiItem

    make_position(symbol='990931', asset_type='stock', name='直持甲', quantity=10, current_price=1.0)
    db.add(
        SecurityIndustryMap(
            symbol='990931', scheme='sw1', industry_code='801780', industry_name='银行', source='swsresearch'
        )
    )
    db.add(
        MarketMultiItem(
            source='industry_crowding',
            item_type='industry',
            item_code='801780',
            item_name='银行',
            data={'crowding_pct': 77.0},
            collected_at=date.today(),
            stale=False,
        )
    )
    db.commit()

    data = client.get('/api/thermometers/', headers=AUTH).json['data']
    card = next(item for item in data['items'] if item['key'] == 'portfolio_crowding')
    assert card['value'] == 77.0
    assert card['zone'] == '高温'
    assert card['extra']['basis'] == 'crowding_pct'
    assert card['extra']['mapped_ratio'] == 1.0


def test_portfolio_crowding_endpoint_anonymous_returns_null(client, db):
    """匿名：data=null（不是 401，也不造假数据）。"""
    resp = client.get('/api/thermometers/portfolio-crowding/')
    assert resp.status_code == 200
    assert resp.json['data'] is None


def test_portfolio_crowding_endpoint_logged_in_shape(client, db, make_position):
    """登录：返回逐行业 / 集中度 / 覆盖率 / 未覆盖清单。"""
    from datetime import date

    from app.domains.securities.models import SecurityIndustryMap
    from app.domains.temperature.models import MarketMultiItem

    make_position(symbol='990932', asset_type='stock', name='直持甲', quantity=10, current_price=2.0)
    db.add(
        SecurityIndustryMap(
            symbol='990932', scheme='sw1', industry_code='801780', industry_name='银行', source='swsresearch'
        )
    )
    db.add(
        MarketMultiItem(
            source='industry_crowding',
            item_type='industry',
            item_code='801780',
            item_name='银行',
            data={'crowding_pct': 45.0},
            collected_at=date.today(),
            stale=False,
        )
    )
    db.commit()

    resp = client.get('/api/thermometers/portfolio-crowding/', headers=AUTH)
    assert resp.status_code == 200
    data = resp.json['data']
    assert data['industries'][0]['code'] == '801780'
    assert data['industries'][0]['crowding'] == 45.0
    assert data['crowding']['value'] == 45.0
    assert data['concentration']['top_industry'] == '银行'
    assert data['notes']
