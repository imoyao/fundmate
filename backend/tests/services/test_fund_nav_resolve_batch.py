# -*- coding: utf-8 -*-
"""批量净值解析（`resolve_unit_nav_batch`）与 `/api/funds/nav/resolve/` 端点。

锁七件事：
1. `exact` 只认当天；`at_or_before` 取当日或之前最近一条（同一批库内数据两种口径给出不同答案）；
2. 东财窗口覆盖不到时走**新浪最新**兜底，且只用 `nav_date <= target` 的那条（未来值不得泄漏）；
3. 新浪也只给未来日期 ⇒ 该代码不出现在结果里（不编数）；
4. 整批最多对 `MAX_REMOTE_CODES` 只发远程请求，其余本次缺席（限流护栏）；
5. 负缓存：同一 (code, target, mode) 第二次调用不再发远程；
6. 端点校验：>50 只 / 非法 mode / window_days 越界 → 400 或 422，不静默按缺省跑；
7. 批量端点落库：远程命中 `nav_date < 今天` 才写 `daily_worth`（T 日不回填 #824）。
"""

from datetime import date, timedelta

import pytest

from app.core.time_utils import now_shanghai
from app.domains.funds.models import DailyWorth
from app.services.fund import fund_nav_resolve
from app.services.fund.fund_nav_resolve import (
    AT_OR_BEFORE,
    EXACT,
    MAX_REMOTE_CODES,
    clear_miss_cache,
    resolve_unit_nav_batch,
)

TODAY = now_shanghai().date()


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    clear_miss_cache()
    monkeypatch.setattr(fund_nav_resolve, '_fetch_remote_window', lambda *a, **k: [])
    monkeypatch.setattr(fund_nav_resolve, '_fetch_sina_latest', lambda *a, **k: {})
    yield
    clear_miss_cache()


def _seed(db, code, day, nav, acc=None):
    db.add(DailyWorth(fund_code=code, date=day, unit_nav=nav, acc_nav=acc))
    db.commit()


def _sina(monkeypatch, payload, calls=None):
    def _fake(codes):
        if calls is not None:
            calls.append(list(codes))
        return payload

    monkeypatch.setattr(fund_nav_resolve, '_fetch_sina_latest', _fake)


class TestModes:
    def test_exact_requires_same_day(self, db):
        _seed(db, '006717', date(2020, 5, 8), '1.1761')
        hits = resolve_unit_nav_batch(db, ['006717'], date(2020, 5, 9), mode=EXACT)
        assert hits == {}, 'exact 口径下 5/8 的净值不能当作 5/9 的'

    def test_at_or_before_falls_back(self, db):
        _seed(db, '006717', date(2020, 5, 8), '1.1761', '1.1761')
        hits = resolve_unit_nav_batch(db, ['006717'], date(2020, 5, 9), mode=AT_OR_BEFORE)
        assert hits['006717'].nav_date == date(2020, 5, 8)
        assert hits['006717'].exact is False
        assert float(hits['006717'].unit_nav) == pytest.approx(1.1761)
        assert hits['006717'].source == 'db'

    def test_invalid_mode_raises(self, db):
        with pytest.raises(ValueError):
            resolve_unit_nav_batch(db, ['006717'], TODAY, mode='whatever')


class TestRemoteFallback:
    def test_sina_used_when_eastmoney_empty(self, db, monkeypatch):
        calls = []
        _sina(monkeypatch, {'006717': {'nav_date': date(2020, 5, 8), 'unit_nav': 1.1761, 'acc_nav': 1.1761}}, calls)

        hits = resolve_unit_nav_batch(db, ['006717'], date(2020, 5, 9), mode=AT_OR_BEFORE)
        assert hits['006717'].source == 'sina'
        assert hits['006717'].nav_date == date(2020, 5, 8)
        assert calls and calls[0] == ['006717'], '东财取不到才该走新浪'

    def test_sina_future_date_rejected(self, db, monkeypatch):
        _sina(monkeypatch, {'006717': {'nav_date': date(2020, 5, 11), 'unit_nav': 1.1753}})
        hits = resolve_unit_nav_batch(db, ['006717'], date(2020, 5, 9), mode=AT_OR_BEFORE)
        assert hits == {}, '晚于目标日的净值不得被当作历史值'

    def test_eastmoney_hit_skips_sina(self, db, monkeypatch):
        calls = []
        _sina(monkeypatch, {'006717': {'nav_date': date(2020, 5, 8), 'unit_nav': 1.1761}}, calls)
        monkeypatch.setattr(
            fund_nav_resolve,
            '_fetch_remote_window',
            lambda code, target, days: [{'date': date(2020, 5, 8), 'unit_nav': 1.1761, 'acc_nav': 1.1761}],
        )

        hits = resolve_unit_nav_batch(db, ['006717'], date(2020, 5, 9), mode=AT_OR_BEFORE)
        assert hits['006717'].source == 'eastmoney'
        assert calls == [], '东财命中就不该再打新浪'

    def test_remote_cap_and_miss_cache(self, db, monkeypatch):
        calls = []
        monkeypatch.setattr(
            fund_nav_resolve,
            '_fetch_remote_window',
            lambda code, target, days: calls.append(code) or [],
        )
        codes = [f'{i:06d}' for i in range(1, MAX_REMOTE_CODES + 6)]

        hits = resolve_unit_nav_batch(db, codes, date(2020, 5, 9), mode=AT_OR_BEFORE)
        assert hits == {}
        assert len(calls) == MAX_REMOTE_CODES, '单批发往东财的代码数必须受限'

        # 超出上限的那几只在下一批才被尝试（限流护栏是「每批」而不是「每代码一次」）
        calls.clear()
        resolve_unit_nav_batch(db, codes, date(2020, 5, 9), mode=AT_OR_BEFORE)
        assert len(calls) == len(codes) - MAX_REMOTE_CODES

        calls.clear()
        resolve_unit_nav_batch(db, codes, date(2020, 5, 9), mode=AT_OR_BEFORE)
        assert calls == [], '取不到的 (code, 日期, 口径) 命中负缓存，不再重打源'


class TestPersistence:
    def test_remote_hit_persisted_except_today(self, db, monkeypatch):
        old = TODAY - timedelta(days=5)
        _sina(monkeypatch, {'006717': {'nav_date': old, 'unit_nav': 1.31, 'acc_nav': 1.36}}, None)

        resolve_unit_nav_batch(db, ['006717'], TODAY, mode=AT_OR_BEFORE, persist=True)
        row = db.query(DailyWorth).filter_by(fund_code='006717', date=old).one()
        assert float(row.unit_nav) == pytest.approx(1.31)
        assert float(row.acc_nav) == pytest.approx(1.36)

    def test_today_not_persisted(self, db, monkeypatch):
        _sina(monkeypatch, {'006717': {'nav_date': TODAY, 'unit_nav': 1.34}}, None)
        resolve_unit_nav_batch(db, ['006717'], TODAY, mode=AT_OR_BEFORE, persist=True)
        assert db.query(DailyWorth).filter_by(fund_code='006717', date=TODAY).count() == 0


class TestEndpoint:
    def test_batch_endpoint_returns_hits_in_input_order(self, client, db):
        _seed(db, '006717', date(2020, 5, 8), '1.1761', '1.1761')
        _seed(db, '000001', date(2020, 5, 6), '1.0100')

        resp = client.post(
            '/api/funds/nav/resolve/',
            json={'symbols': ['000001', '006717', '999999'], 'date': '2020-05-09'},
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert [item['fund_code'] for item in data] == ['000001', '006717'], '取不到的代码不得出现'
        assert data[0]['nav_date'] == '2020-05-06'
        assert data[1]['nav_date'] == '2020-05-08'
        assert data[1]['exact'] is False

    def test_exact_mode_over_http(self, client, db):
        _seed(db, '006717', date(2020, 5, 8), '1.1761')
        data = client.post(
            '/api/funds/nav/resolve/',
            json={'symbols': ['006717'], 'date': '2020-05-09', 'mode': 'exact'},
        ).get_json()['data']
        assert data == []

    def test_bad_mode_returns_400_envelope(self, client, db):
        resp = client.post('/api/funds/nav/resolve/', json={'symbols': ['006717'], 'mode': 'nope'})
        assert resp.status_code == 400
        body = resp.get_json()
        assert body['error_code'] == 1001
        assert set(body) == {'data', 'message', 'error_code'}

    def test_too_many_symbols_rejected(self, client, db):
        resp = client.post(
            '/api/funds/nav/resolve/',
            json={'symbols': [f'{i:06d}' for i in range(51)]},
        )
        assert resp.status_code == 422

    def test_window_days_out_of_range_rejected(self, client, db):
        resp = client.post('/api/funds/nav/resolve/', json={'symbols': ['006717'], 'window_days': 999})
        assert resp.status_code == 422
