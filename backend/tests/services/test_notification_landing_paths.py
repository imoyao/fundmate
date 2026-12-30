# -*- coding: utf-8 -*-
"""消息落点回归：自选提醒直达产品详情页区块（2026-12-28 用户拍板）。

判据：
1. 回撤提醒：基金落 `?section=performance`（本轮回撤 / 最大回撤），其它有行情品类落 `?section=trend`；
2. 持有收益率：落 `?section=position`；
3. 到价 / 单日涨跌 / 其它：落 `?section=trend`（默认 3M 走势）；
4. 品类未知 / 不在详情页白名单：返回 None（列表接口保留 `/watchlist` 兜底）。
"""

from datetime import date

from app.core import message_specs
from app.domains.watchlist.models import WatchlistItem
from app.services.alerts import rules as alert_rules
from app.services.notification import notification_service as ns
from app.services.notification.notification_context import watchlist_alert_path


def test_drawdown_fund_lands_performance_section():
    assert watchlist_alert_path('519770', 'fund', alert_rules.ALERT_DRAWDOWN) == '/fund/519770?section=performance'


def test_drawdown_non_fund_lands_trend_section():
    assert watchlist_alert_path('SZ159915', 'etf', alert_rules.ALERT_DRAWDOWN) == '/etf/SZ159915?section=trend'
    assert watchlist_alert_path('SH600519', 'stock', alert_rules.ALERT_DRAWDOWN) == '/stock/SH600519?section=trend'


def test_holding_return_lands_position_section():
    assert (
        watchlist_alert_path('110020', 'fund', alert_rules.ALERT_HOLDING_RETURN_DOWN) == '/fund/110020?section=position'
    )


def test_price_and_change_alerts_land_trend_section():
    for alert_type in (
        alert_rules.ALERT_PRICE_UP,
        alert_rules.ALERT_PRICE_DOWN,
        alert_rules.ALERT_CHANGE_PCT,
        alert_rules.ALERT_CHANGE_UP,
    ):
        assert watchlist_alert_path('519690', 'fund', alert_type) == '/fund/519690?section=trend'


def test_unknown_asset_type_falls_back_to_none():
    assert watchlist_alert_path('519690', '', alert_rules.ALERT_DRAWDOWN) is None
    assert watchlist_alert_path('519690', 'portfolio', alert_rules.ALERT_DRAWDOWN) is None
    assert watchlist_alert_path('', 'fund', alert_rules.ALERT_DRAWDOWN) is None


def test_list_api_rewrites_watchlist_alert_action_path(client, db):
    """列表接口把 watchlist_alert 的兜底 /watchlist 改写为详情页深链。"""
    db.add(
        WatchlistItem(
            family_id=1,
            symbol='519770',
            name='中欧时代先锋',
            asset_type='fund',
            market='',
            venue='',
            status='WATCHING',
        )
    )
    db.flush()
    ns.emit_many(
        db,
        1,
        [
            {
                'level': 'P1',
                'category': 'watchlist',
                'title': '回撤提醒：中欧时代先锋 自近 90 日高点回撤 25%（你设的线 15%）',
                'body': '回撤是持续状态，同一周内只提醒一次。',
                'dedup_key': ns.build_dedup_key('watchlist_alert', '519770:dd', date(2026, 12, 27)),
                'source_type': 'watchlist_alert',
                'source_key': '519770',
            }
        ],
    )
    db.commit()

    res = client.get('/api/notifications/')
    assert res.status_code == 200
    items = res.get_json()['data']['items']
    target = next(item for item in items if item['source_type'] == 'watchlist_alert')
    assert target['action_path'] == '/fund/519770?section=performance'
    assert target['action_label'] == '看详情'


def test_list_api_keeps_watchlist_fallback_when_identity_unknown(client, db):
    """历史 / 无法识别品类的自选提醒：保留 /watchlist 兜底，不构造假落点。"""
    ns.emit_many(
        db,
        1,
        [
            {
                'level': 'P1',
                'category': 'watchlist',
                'title': '到价提醒：未知标的',
                'body': '现价触及你设的线。',
                'dedup_key': ns.build_dedup_key('watchlist_alert', 'UNKNOWN:price:1', date(2026, 12, 27)),
                'source_type': 'watchlist_alert',
                'source_key': 'UNKNOWN',
            }
        ],
    )
    db.commit()

    res = client.get('/api/notifications/')
    items = res.get_json()['data']['items']
    target = next(item for item in items if item['source_type'] == 'watchlist_alert')
    assert target['action_path'] == '/watchlist'


def test_rebalance_action_path_includes_adjusts_anchor():
    assert message_specs.action_path('advisor_rebalance', 'ZH012926') == '/portfolio/ZH012926?section=advisor-adjusts'
