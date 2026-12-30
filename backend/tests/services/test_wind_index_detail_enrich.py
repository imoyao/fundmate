# -*- coding: utf-8 -*-
"""万得系指数详情页填充的读路径判据。

1. `.WI` 后缀在估值候选里（否则万得估值落库也读不到）；
2. 档案字段（发布机构/基期/基点/成份数）经 latest_index_valuation 并入返回值；
3. 中证指数（source≠wind）不受档案覆盖影响——不以裸码误伤权威快照；
4. 本地 index_daily 收益兜底只对 source='wind' 的码生效，且不跨源拼接。
"""

from contextlib import closing
from datetime import date, timedelta

from app.core.db_factory import market_session_factory
from app.domains.indices.models import IndexCatalog, IndexDaily
from app.domains.temperature.models import MarketMultiItem
from app.services.adapters.wind_index_profile import SOURCE as PROFILE_SOURCE
from app.services.index.index_local_daily import fetch_daily_series
from app.services.index.index_valuation_lookup import latest_index_valuation, latest_wind_valuation
from app.services.thermometer.wind_valuation import WIND_VALUATION_SOURCE

_CODE_PROFILE = '881001'
_CODE_CONTROL = '000300'
_CODE_NO_PROFILE = '881003'


def _db():
    return market_session_factory()()


def _cleanup():
    with closing(_db()) as db:
        for code in (_CODE_PROFILE, _CODE_CONTROL, _CODE_NO_PROFILE):
            db.query(MarketMultiItem).filter(MarketMultiItem.item_code.in_([code, code + '.WI'])).delete(
                synchronize_session=False
            )
            db.query(IndexCatalog).filter(IndexCatalog.index_code == code).delete(synchronize_session=False)
            db.query(IndexDaily).filter(IndexDaily.index_code.in_([code, code + '.WI'])).delete(
                synchronize_session=False
            )
        db.commit()


def _seed(db, *, code, name, publisher, profile=None, valuation=None, daily=None):
    db.add(
        IndexCatalog(
            index_code=code, name=name, source='wind' if publisher == 'WIND' else 'csindex', publisher=publisher
        )
    )
    if profile:
        db.add(
            MarketMultiItem(
                source=PROFILE_SOURCE,
                item_type='index',
                item_code=code,
                item_name=name,
                data=profile,
                collected_at=date.today(),
                stale=False,
            )
        )
    if valuation:
        db.add(
            MarketMultiItem(
                source=WIND_VALUATION_SOURCE,
                item_type='index',
                item_code=code + '.WI',
                item_name=name,
                data=valuation,
                collected_at=date.today(),
                stale=False,
            )
        )
    if daily:
        db.add(
            IndexDaily(
                index_code=code + '.WI',
                trade_date=date.today() - timedelta(days=1),
                close=daily,
                source='jiucaishuo',
                price_mode='anchored',
            )
        )
    db.commit()


def setup_function():
    _cleanup()


def teardown_function():
    _cleanup()


def test_wind_valuation_wi_suffix_is_readable():
    """估值落库为 881001.WI，裸码查询必须读到（.WI 在候选后缀里）。"""
    with closing(_db()) as db:
        _seed(
            db,
            code=_CODE_PROFILE,
            name='万得全A',
            publisher='WIND',
            valuation={
                'pe': 19.6668,
                'dividend_yield': 2.0801,
                'pe_percentile': 36.3636,
                'valuation_date': '2026-12-18',
            },
        )
        got = latest_wind_valuation(db, _CODE_PROFILE)
    assert got is not None and got['pe'] == 19.6668


def test_profile_fields_merged_for_wind_code():
    """万得码：档案的基期/成份数并入估值返回，前端 publish_date/cons_number 有值。"""
    with closing(_db()) as db:
        _seed(
            db,
            code=_CODE_PROFILE,
            name='万得全A',
            publisher='WIND',
            valuation={'pe': 19.6668, 'dividend_yield': 2.0801, 'pe_percentile': 36.36, 'valuation_date': '2026-12-18'},
            profile={
                'publisher_full_name': '万得信息技术股份有限公司',
                'base_date': '1999-12-30',
                'base_point': 1000.0,
                'constituent_count': 5580,
            },
        )
        got = latest_index_valuation(db, _CODE_PROFILE)
    assert got['publish_date'] == '1999-12-30'
    assert got['cons_number'] == 5580
    assert got['pe'] == 19.6668


def test_official_index_not_overwritten_by_profile():
    """非 wind 码没有档案行：latest_index_valuation 不引入 publish_date/cons_number 键。"""
    with closing(_db()) as db:
        _seed(db, code=_CODE_CONTROL, name='沪深300', publisher='CSI')
        got = latest_index_valuation(db, _CODE_CONTROL)
    assert 'publish_date' not in got
    assert 'cons_number' not in got


def test_local_daily_fallback_only_for_wind_catalog(monkeypatch):
    """万得码两路直连空时读本地 index_daily；非 wind 码不读（不跨源拼接）。"""
    import app.services.index.index_local_daily as ild

    # 两路直连一律空：只验证兜底分支，不打真实上游（项目测试纪律）。
    monkeypatch.setattr(ild.direct_feeds, 'fetch_daily_csindex', lambda code: [])
    monkeypatch.setattr(ild.direct_feeds, 'fetch_daily_tencent', lambda symbol: [])
    with closing(_db()) as db:
        _seed(db, code=_CODE_PROFILE, name='万得全A', publisher='WIND', daily=6457.3)
        rows, source = fetch_daily_series(db, _CODE_PROFILE, None)
        assert source == 'index_daily'
        assert len(rows) == 1
        rows2, source2 = fetch_daily_series(db, _CODE_CONTROL, None)
        assert source2 is None and rows2 == []
