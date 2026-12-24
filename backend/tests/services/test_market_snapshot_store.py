# -*- coding: utf-8 -*-
"""探市大类资产日频快照读写层单测（#1460 P1）。

不依赖网络：直接构造 overview 结构落库再读回，验证：
1. 两张新表注册在 market 域（写读同一库的前提）；
2. save → load 往返结构与实时路径一致（含分位 / 债券轨 / 软占位）；
3. 库里缺任一品种 → load 返回 None（交给实时兜底，绝不返回半份数据）；
4. 同日重复写入幂等（upsert，不产生重复行）。
"""

from datetime import date

from app.core.db_factory import DATA_DOMAIN_REGISTRY, DOMAIN_MARKET
from app.domains.market.models import MarketAssetDaily
from app.services.market.market_service import ASSET_CONFIG
from app.services.market.market_snapshot_store import load_overview_from_db, save_overview_to_db

TRADE_DATE = '2026-09-23'


def test_market_snapshot_tables_registered_as_market():
    """新表必须归 market 域：否则路由会把它们写进应用库，读侧（market_session）读不到。"""
    assert DATA_DOMAIN_REGISTRY.get('market_asset_daily') == DOMAIN_MARKET
    assert DATA_DOMAIN_REGISTRY.get('market_bond_yield_daily') == DOMAIN_MARKET


def _fake_overview(skip_key: str = None) -> dict:
    """按 ASSET_CONFIG 构造一份全量 overview（可跳过某个 key 以模拟不完整）。"""
    groups: dict = {}
    for a in ASSET_CONFIG:
        if skip_key and a['key'] == skip_key:
            continue
        groups.setdefault(a['category'], []).append(
            {
                'key': a['key'],
                'name': a['name'],
                'category': a['category'],
                'available': True,
                'change_pct': 0.85,
                'trade_date': TRADE_DATE,
                'data_asof': f'{TRADE_DATE} 15:00:00',
                'position': {'percentile': 41.2, 'label': '适中', 'basis': '价格分位', 'window': 500},
                'anomaly': None,
                'caliber': a.get('caliber'),
                'reason': None,
            }
        )
    return {
        'groups': [{'category': c, 'assets': assets} for c, assets in groups.items()],
        'bond_yield': {
            'cn_10y': 1.85,
            'cn_10y_change_bp': -2.3,
            'us_10y': 4.12,
            'us_10y_change_bp': 1.1,
            'trade_date': TRADE_DATE,
        },
    }


def test_save_then_load_roundtrip(db):
    save_overview_to_db(db, _fake_overview())
    db.commit()

    loaded = load_overview_from_db(db)
    assert loaded is not None
    assert loaded['from_snapshot'] is True
    assert loaded['snapshot_date'] == TRADE_DATE

    total = sum(len(g['assets']) for g in loaded['groups'])
    assert total == len(ASSET_CONFIG)

    first = loaded['groups'][0]['assets'][0]
    assert first['change_pct'] == 0.85
    assert first['position']['percentile'] == 41.2
    assert first['trade_date'] == TRADE_DATE
    assert loaded['bond_yield']['cn_10y'] == 1.85
    assert loaded['unavailable_count'] == 0


def test_load_returns_none_when_incomplete(db):
    """缺任一品种 → 返回 None，让视图走实时兜底，而不是给用户半份数据。"""
    save_overview_to_db(db, _fake_overview(skip_key=ASSET_CONFIG[0]['key']))
    db.commit()
    assert load_overview_from_db(db) is None


def test_load_returns_none_when_empty(db):
    assert load_overview_from_db(db) is None


def test_cross_market_date_skew_still_hits(db):
    """各市场交易日错开时仍命中快照（#3817 根因回归）。

    美股 12-17 的收盘对应北京时间 12-18，要求「同一天集齐所有品种」在真实交易日
    几乎不可能满足——旧判据据此永远返回 None，于是每请求都实时取数（~1s/次）。
    """
    overview = _fake_overview()
    for group in overview['groups']:
        if group['category'] in ('港股', '海外'):
            for asset in group['assets']:
                asset['trade_date'] = '2026-09-22'
    save_overview_to_db(db, overview)
    db.commit()

    loaded = load_overview_from_db(db)
    assert loaded is not None
    assert loaded['snapshot_date'] == TRADE_DATE  # 取各品种里最新的那一天
    dated = {a['trade_date'] for g in loaded['groups'] for a in g['assets']}
    assert dated == {'2026-09-22', '2026-09-23'}  # 各品种保留自己的交易日，不被强行改写


def test_placeholder_without_date_is_not_written_under_today(db):
    """软占位没有源侧日期时归属日退回真实资产的最新交易日，不写进「今天」。

    旧行为：`_to_date(None)` → 今天 ⇒ max(trade_date) 永远指向只有占位的今天 ⇒
    快照永远判缺 ⇒ 每请求实时取数（#3817 实测 1s/次，且自我锁死）。
    """
    overview = _fake_overview()
    target = overview['groups'][0]['assets'][0]
    target.update({'available': False, 'reason': '取数超时（>20s），已降级', 'trade_date': ''})
    save_overview_to_db(db, overview)
    db.commit()

    rows = db.query(MarketAssetDaily).filter(MarketAssetDaily.asset_key == target['key']).all()
    assert {r.trade_date for r in rows} == {date(2026, 9, 23)}


def test_missing_placeholder_row_still_hits(db):
    """配置里的软占位（available=False）缺行不算「快照不完整」，读侧现场合成占位项。

    探市有 1 个缺源品种（比特币），它的行写不写都不该影响「这一天算不算有快照」。
    """
    placeholder_keys = {a['key'] for a in ASSET_CONFIG if not a.get('available', True)}
    overview = _fake_overview()
    for group in overview['groups']:
        group['assets'] = [a for a in group['assets'] if a['key'] not in placeholder_keys]
    save_overview_to_db(db, overview)
    db.commit()

    loaded = load_overview_from_db(db)
    assert loaded is not None
    keys = {a['key'] for g in loaded['groups'] for a in g['assets']}
    assert placeholder_keys <= keys
    assert loaded['unavailable_count'] == len(placeholder_keys)


def test_degraded_predicate():
    """降级判定：不可取数项多于「配置里本来就缺」的品种数 ⇒ 不写快照（#3817）。

    否则一次瞬时故障（源抖 / 熔断）会把当天锁成「这几张卡一直缺」，只能等次日 job 自愈。
    """
    from app.services.market import market_snapshot_store as store

    assert store.is_degraded({'unavailable_count': store._PLACEHOLDER_COUNT}) is False
    assert store.is_degraded({'unavailable_count': 0}) is False
    assert store.is_degraded({'unavailable_count': store._PLACEHOLDER_COUNT + 1}) is True
    assert store.is_degraded({}) is False


def test_soft_placeholder_persisted(db):
    """软占位（available=false + reason）要原样落库并读回，不能伪装成真实值。"""
    overview = _fake_overview()
    target = overview['groups'][0]['assets'][0]
    target.update({'available': False, 'reason': '取数超时（>20s），已降级', 'change_pct': None})
    save_overview_to_db(db, overview)
    db.commit()

    loaded = load_overview_from_db(db)
    assert loaded is not None  # 软占位也是「完整的一天」，不应触发兜底
    item = next(a for g in loaded['groups'] for a in g['assets'] if a['key'] == target['key'])
    assert item['available'] is False
    assert item['reason'] == '取数超时（>20s），已降级'
    assert item['change_pct'] is None
    assert loaded['unavailable_count'] == 1


def test_upsert_same_day_is_idempotent(db):
    save_overview_to_db(db, _fake_overview())
    db.commit()

    again = _fake_overview()
    again['groups'][0]['assets'][0]['change_pct'] = 1.23
    save_overview_to_db(db, again)
    db.commit()

    rows = db.query(MarketAssetDaily).filter(MarketAssetDaily.trade_date == date(2026, 9, 23)).all()
    assert len(rows) == len(ASSET_CONFIG)  # 重复写入只覆盖，不增行

    loaded = load_overview_from_db(db)
    assert loaded['groups'][0]['assets'][0]['change_pct'] == 1.23
