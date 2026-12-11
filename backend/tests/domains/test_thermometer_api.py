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
