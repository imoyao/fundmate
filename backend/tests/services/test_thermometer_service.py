# -*- coding: utf-8 -*-
"""
temperature service 层补充测试（离线、确定性）：覆盖
  - get_history：单值分支 / 复合分支（composite_temperature）/ days>365 截断
  - get_multi_items：最新日期 / 指定日期 / 空源
  - get_overview：multi 分支（bias / industry_crowding 多维列表聚合）
不依赖真实外部数据源。
"""

from datetime import date, timedelta

from app.core.time_utils import today_shanghai
from app.domains.temperature.models import (
    MarketComposite,
    MarketMultiItem,
    MarketSingleValue,
)
from app.services.thermometer.constants import FRESHNESS_THRESHOLD_DAYS
from app.services.thermometer.service import TemperatureService


def test_get_history_single_value(db):
    base = date.today()
    for i in range(5):
        db.add(
            MarketSingleValue(
                source='eastmoney_volume',
                name='全市场成交额',
                value=1000.0 + i,
                label='温和',
                unit='亿',
                collected_at=base - timedelta(days=i),
            )
        )
    db.commit()

    result = TemperatureService.get_history('eastmoney_volume', days=90)
    assert result['source'] == 'eastmoney_volume'
    assert len(result['dates']) == 5
    assert len(result['values']) == 5
    assert len(result['labels']) == 5
    # 按日期升序返回
    assert result['dates'] == sorted(result['dates'])
    # 最早日期排在首位（i=4 -> base-4）
    assert result['dates'][0] == (base - timedelta(days=4)).strftime('%Y-%m-%d')
    # 数值与日期对应（升序时最早日期对应 value=1004.0）
    assert result['values'][0] == 1004.0


def test_get_history_composite_temperature(db):
    """#3568：综合温度从不落库，history 改为按 6 分项源当日值回算。

    插两天的分项值：第一天 6 源齐全=50，第二天缺 4 源仅 fear=80 → 80。
    验证按日回算、日期升序、缺源归一（不再查 market_composites 的落库行）。
    """
    base = date.today()
    for day, fear in ((base - timedelta(days=1), 50.0), (base, 80.0)):
        db.add(MarketSingleValue(source='jiucaishuo_fear', name='恐贪', value=fear, collected_at=day))
        if fear == 50.0:  # 仅第一天给齐全分项，综合温度 = 50
            for src in ('qieman', 'youzhiyouxing', 'jiucaishuo_medium'):
                db.add(MarketSingleValue(source=src, name=src, value=50.0, collected_at=day))
            db.add(MarketComposite(source='self_calc', collected_at=day, data={'percent': 50.0}))
            db.add(MarketComposite(source='jisilu_indicator', collected_at=day, data={'median_pe_temperature': 50.0}))
    db.commit()

    result = TemperatureService.get_history('composite_temperature', days=90)
    assert result['source'] == 'composite_temperature'
    assert result['dates'] == [
        (base - timedelta(days=1)).strftime('%Y-%m-%d'),
        base.strftime('%Y-%m-%d'),
    ]
    assert result['values'] == [50.0, 80.0]
    assert result['levels'] == ['适中', '偏高']


def test_get_history_composite_ignores_legacy_stored_rows(db):
    """#3568：即便库里残留旧的 composite_temperature 行，也不再被读取。"""
    db.add(
        MarketComposite(
            source='composite_temperature',
            collected_at=date.today(),
            data={'value': 55.0, 'level': '适中'},
        )
    )
    db.commit()

    result = TemperatureService.get_history('composite_temperature', days=90)
    assert result['dates'] == []  # 无分项源 → 回算不出点，旧行不出现


def test_get_history_days_capped_at_365(db):
    # days>365 时被截断为 365，返回条数不超过 365
    base = date.today()
    for i in range(366):
        db.add(
            MarketSingleValue(
                source='eastmoney_volume',
                name='成交额',
                value=float(i),
                collected_at=base - timedelta(days=i),
            )
        )
    db.commit()

    result = TemperatureService.get_history('eastmoney_volume', days=999)
    assert len(result['dates']) == 365


def test_get_multi_items_latest_when_no_date(db):
    base = date.today()
    # 旧日期一批
    for code in ['A', 'B']:
        db.add(
            MarketMultiItem(
                source='bias',
                item_type='industry',
                item_code=code,
                item_name=code,
                data={'bias': 1.0},
                collected_at=base - timedelta(days=3),
            )
        )
    # 最新日期一批（含一个 stale）
    for code, stale in [('A', False), ('B', True)]:
        db.add(
            MarketMultiItem(
                source='bias',
                item_type='industry',
                item_code=code,
                item_name=code,
                data={'bias': 2.0},
                collected_at=base,
                stale=stale,
            )
        )
    db.commit()

    result = TemperatureService.get_multi_items('bias')
    assert result['source'] == 'bias'
    assert result['date'] == base.strftime('%Y-%m-%d')
    assert len(result['items']) == 2
    # 顶层 stale：任一记录滞后即整体滞后
    assert result['stale'] is True
    assert {it['item_code'] for it in result['items']} == {'A', 'B'}


def test_get_multi_items_by_specific_date(db):
    base = date.today()
    db.add(
        MarketMultiItem(
            source='bias',
            item_type='industry',
            item_code='A',
            item_name='A',
            data={'bias': 1.0},
            collected_at=base - timedelta(days=5),
        )
    )
    db.add(
        MarketMultiItem(
            source='bias',
            item_type='industry',
            item_code='A',
            item_name='A',
            data={'bias': 2.0},
            collected_at=base,
        )
    )
    db.commit()

    result = TemperatureService.get_multi_items('bias', base - timedelta(days=5))
    assert result['date'] == (base - timedelta(days=5)).strftime('%Y-%m-%d')
    assert len(result['items']) == 1
    assert result['items'][0]['data']['bias'] == 1.0
    assert result['stale'] is False


def test_get_multi_items_empty_source(db):
    # 用「不存在的 source」验空态形状；别拿 sector_flow 当占位——它已被判伪需求不建（D181）
    result = TemperatureService.get_multi_items('not_a_source')
    assert result == {'source': 'not_a_source', 'date': None, 'items': [], 'stale': False}


def test_get_overview_multi_branch(db):
    db.add(
        MarketMultiItem(
            source='bias',
            item_type='industry',
            item_code='801010',
            item_name='农林牧渔',
            data={'bias': 3.5},
            collected_at=date.today(),
        )
    )
    db.add(
        MarketMultiItem(
            source='industry_crowding',
            item_type='industry',
            item_code='801020',
            item_name='采掘',
            data={'crowding': 0.8},
            collected_at=date.today(),
        )
    )
    db.commit()

    data = TemperatureService.get_overview()
    multi = data.get('multi', {})
    assert 'bias' in multi
    assert 'industry_crowding' in multi
    assert any(it['item_code'] == '801010' for it in multi['bias'])
    # 每条记录含标准字段
    for it in multi['bias']:
        assert {'item_type', 'item_code', 'item_name', 'data', 'stale'} <= set(it)


# ─────────────────── #1431 数据新鲜度守卫 ───────────────────


def test_get_overview_freshness_stale_when_old(db, monkeypatch):
    """最新数据跨交易日未更新时，overview 须带 freshness.stale=True（显式提示，不静默展示旧值）。

    固定「今天为交易日」以保证确定性（周末跑 CI 时自然日口径会漂移）。
    """
    monkeypatch.setattr('app.services.thermometer.service.is_trading_day', lambda d: True)
    old = today_shanghai() - timedelta(days=30)
    db.add(
        MarketSingleValue(
            source='eastmoney_volume',
            name='全市场成交额',
            value=10000.0,
            label='温和',
            unit='亿',
            collected_at=old,
            stale=False,
        )
    )
    db.commit()

    fr = TemperatureService.get_overview()['freshness']
    assert fr['stale'] is True
    assert fr['latest'] == old.isoformat()
    assert fr['age_days'] == 30
    assert fr['threshold_days'] == FRESHNESS_THRESHOLD_DAYS


def test_get_overview_freshness_fresh_when_recent(db):
    """数据新鲜时 freshness.stale=False，且 latest 取三表最大 collected_at。"""
    db.add(
        MarketSingleValue(
            source='eastmoney_volume',
            name='全市场成交额',
            value=10000.0,
            label='温和',
            unit='亿',
            collected_at=today_shanghai(),
            stale=False,
        )
    )
    db.commit()

    fr = TemperatureService.get_overview()['freshness']
    assert fr['stale'] is False
    assert fr['age_days'] == 0
    assert fr['latest'] == today_shanghai().isoformat()


def test_get_overview_freshness_empty_db_not_stale(db):
    """空库时 age_days/latest 为 None，且不得误判为 stale。"""
    fr = TemperatureService.get_overview()['freshness']
    assert fr['latest'] is None
    assert fr['age_days'] is None
    assert fr['stale'] is False


def test_get_overview_freshness_non_trading_day_not_stale(db, monkeypatch):
    """今天非交易日时，数据停留上一交易日属正常，不得误报 stale（#1720）。"""
    monkeypatch.setattr('app.services.thermometer.service.is_trading_day', lambda d: False)
    db.add(
        MarketSingleValue(
            source='eastmoney_volume',
            name='全市场成交额',
            value=10000.0,
            label='温和',
            unit='亿',
            collected_at=today_shanghai() - timedelta(days=1),
            stale=False,
        )
    )
    db.commit()
    fr = TemperatureService.get_overview()['freshness']
    assert fr['stale'] is False
