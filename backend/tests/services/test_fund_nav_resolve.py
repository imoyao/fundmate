# -*- coding: utf-8 -*-
"""基金净值解析（`resolve_unit_nav`）与 lsjz 区间取数 —— 口径与边界。

锁六件事：

1. 库内精确命中 → `exact=True`；
2. 库内只有更早的净值 → 用它、`exact=False`（周末 / 节假日不得判「没有净值」）；
3. 库内什么都没有 → **一次**远程窗口，取 ≤ 目标日的最近一条；
4. 远程给出晚于目标日的记录不得被采用（未来净值泄漏，历史事故）；
5. **解析不出返回 None，绝不编 1.0**（006717 事故：1000 元被记成 1000 份）；
6. 落库口径：`unit_nav` / `acc_nav` 各写各的，且 `nav_date >= 今天` 不落（#824 T 日不回填）。
"""

from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest

from app.core.time_utils import now_shanghai
from app.domains.funds.models import DailyWorth
from app.services.fund import fund_nav_resolve
from app.services.fund.fund_nav_resolve import resolve_unit_nav

CODE = '006717'


def _seed(db, day, nav, acc=None):
    db.add(DailyWorth(fund_code=CODE, date=day, unit_nav=nav, acc_nav=acc))
    db.commit()


def _stub_remote(monkeypatch, records):
    calls = []

    def _fake(code, target, window_days):
        calls.append((code, target, window_days))
        return records

    monkeypatch.setattr(fund_nav_resolve, '_fetch_remote_window', _fake)
    return calls


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """默认无远程（东财 / 新浪两条腿都断）：需要远程的用例显式覆盖。"""
    monkeypatch.setattr(fund_nav_resolve, '_fetch_remote_window', lambda *a, **k: [])
    monkeypatch.setattr(fund_nav_resolve, '_fetch_sina_latest', lambda *a, **k: {})
    fund_nav_resolve.clear_miss_cache()
    yield
    fund_nav_resolve.clear_miss_cache()


class TestResolveOrder:
    def test_exact_db_hit(self, db):
        _seed(db, date(2020, 5, 8), '1.1761', '1.1761')
        hit = resolve_unit_nav(db, CODE, date(2020, 5, 8))
        assert hit is not None
        assert hit.source == 'db'
        assert hit.exact is True
        assert float(hit.unit_nav) == pytest.approx(1.1761)
        assert hit.nav_date == date(2020, 5, 8)

    def test_at_or_before_db_hit(self, db):
        """目标日（周六）无净值 → 取 5/8，不得判成「无可用净值」。"""
        _seed(db, date(2020, 5, 8), '1.1761')
        hit = resolve_unit_nav(db, CODE, date(2020, 5, 9))
        assert hit is not None
        assert hit.source == 'db'
        assert hit.exact is False
        assert hit.nav_date == date(2020, 5, 8)
        assert float(hit.unit_nav) == pytest.approx(1.1761)

    def test_remote_window_used_when_db_empty(self, db, monkeypatch):
        calls = _stub_remote(
            monkeypatch,
            [
                {'date': date(2020, 5, 8), 'unit_nav': 1.1761, 'acc_nav': 1.1761},
                {'date': date(2020, 5, 6), 'unit_nav': 1.1777, 'acc_nav': 1.1777},
            ],
        )
        hit = resolve_unit_nav(db, CODE, date(2020, 5, 9))
        assert hit is not None
        assert hit.source == 'eastmoney'
        assert hit.exact is False
        assert hit.nav_date == date(2020, 5, 8)
        assert len(calls) == 1, '远程只允许一次窗口请求'

    def test_future_remote_record_not_used(self, db, monkeypatch):
        """晚于目标日的净值不得被采用（历史「未来净值泄漏」）。"""
        _stub_remote(monkeypatch, [{'date': date(2020, 5, 11), 'unit_nav': 1.1753}])
        assert resolve_unit_nav(db, CODE, date(2020, 5, 9)) is None

    def test_nothing_returns_none_never_one(self, db):
        """本地与远程都没有 → None。**绝不返回 1.0**（006717 事故口径）。"""
        assert resolve_unit_nav(db, CODE, date(2020, 5, 9)) is None

    def test_allow_remote_false_does_not_call_remote(self, db, monkeypatch):
        calls = _stub_remote(monkeypatch, [{'date': date(2020, 5, 8), 'unit_nav': 1.1761}])
        assert resolve_unit_nav(db, CODE, date(2020, 5, 9), allow_remote=False) is None
        assert calls == []

    def test_bad_date_or_code(self, db):
        assert resolve_unit_nav(db, CODE, '不是一个日期') is None
        assert resolve_unit_nav(db, '', date(2020, 5, 8)) is None


class TestPersist:
    def test_persist_splits_unit_and_acc(self, db, monkeypatch):
        """回写时 unit_nav 与 acc_nav 各写各的（不得像 _persist_navs 那样共用一值）。"""
        target = now_shanghai().date() - timedelta(days=3)
        _stub_remote(monkeypatch, [{'date': target, 'unit_nav': 1.3318, 'acc_nav': 1.3818}])
        hit = resolve_unit_nav(db, CODE, now_shanghai().date(), persist=True)
        assert hit is not None

        row = db.query(DailyWorth).filter_by(fund_code=CODE, date=target).one()
        assert float(row.unit_nav) == pytest.approx(1.3318)
        assert float(row.acc_nav) == pytest.approx(1.3818)

    def test_today_not_persisted(self, db, monkeypatch):
        """T 日不回填（#824）：当日净值尚未成立，不得提前落库。"""
        today = now_shanghai().date()
        _stub_remote(monkeypatch, [{'date': today, 'unit_nav': 1.3401}])
        hit = resolve_unit_nav(db, CODE, today, persist=True)
        assert hit is not None and hit.exact is True
        assert db.query(DailyWorth).filter_by(fund_code=CODE, date=today).count() == 0

    def test_default_does_not_write(self, db, monkeypatch):
        """写入路径默认 persist=False：不在用户事务里插净值。"""
        target = now_shanghai().date() - timedelta(days=3)
        _stub_remote(monkeypatch, [{'date': target, 'unit_nav': 1.3318}])
        resolve_unit_nav(db, CODE, now_shanghai().date())
        assert db.query(DailyWorth).filter_by(fund_code=CODE, date=target).count() == 0


class TestResolveEndpoint:
    """`GET /api/funds/<code>/nav/resolve/`：只读端点 + 错误信封 + 不编造。"""

    def test_returns_nearest_nav_with_nav_date(self, client, db):
        _seed(db, date(2020, 5, 8), '1.1761', '1.1761')
        resp = client.get('/api/funds/006717/nav/resolve/?date=2020-05-09')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['nav_date'] == '2020-05-08'
        assert data['exact'] is False
        assert data['unit_nav'] == pytest.approx(1.1761)
        assert data['source'] == 'db'

    def test_exact_hit_marks_exact(self, client, db):
        _seed(db, date(2020, 5, 11), '1.1753')
        data = client.get('/api/funds/006717/nav/resolve/?date=2020-05-11').get_json()['data']
        assert data['exact'] is True

    def test_no_nav_returns_null_not_a_price(self, client, db):
        resp = client.get('/api/funds/006717/nav/resolve/?date=2015-01-01')
        assert resp.status_code == 200
        assert resp.get_json()['data'] is None, '解析不出就回 null，绝不编 1.0'

    def test_bad_date_returns_400_envelope(self, client, db):
        resp = client.get('/api/funds/006717/nav/resolve/?date=not-a-date')
        assert resp.status_code == 400
        body = resp.get_json()
        assert body['error_code'] == 1001
        assert set(body) == {'data', 'message', 'error_code'}


class TestFetchBetween:
    """lsjz 区间取数：货基不得被编成 1.0，脏行丢弃，按日期升序。"""

    @patch('app.services.fund.fund_nav_resolve.requests.get')
    def test_money_fund_returns_empty_not_one(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200,
            json=MagicMock(
                return_value={
                    'Data': {
                        'SYType': '每万份收益',
                        'LSJZList': [{'FSRQ': '2020-05-08', 'DWJZ': '0.6201', 'LJJZ': '0.6201'}],
                    }
                }
            ),
        )
        records = fund_nav_resolve.fetch_nav_between(CODE, date(2020, 5, 1), date(2020, 5, 9))
        assert records == [], '货基没有单位净值：返回空，绝不返回 1.0'

    @patch('app.services.fund.fund_nav_resolve.requests.get')
    def test_parses_sorts_and_drops_bad_rows(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200,
            json=MagicMock(
                return_value={
                    'Data': {
                        'LSJZList': [
                            {'FSRQ': '2020-05-08', 'DWJZ': '1.1761', 'LJJZ': '1.1761'},
                            {'FSRQ': '2020-05-06', 'DWJZ': '1.1777', 'LJJZ': None},
                            {'FSRQ': '坏日期', 'DWJZ': '1.2', 'LJJZ': '1.2'},
                            {'FSRQ': '2020-05-07', 'DWJZ': '', 'LJJZ': ''},
                            {'FSRQ': '2020-05-05', 'DWJZ': '0', 'LJJZ': '1.1'},
                        ]
                    }
                }
            ),
        )
        records = fund_nav_resolve.fetch_nav_between(CODE, date(2020, 5, 1), date(2020, 5, 9))
        assert [r['date'] for r in records] == [date(2020, 5, 6), date(2020, 5, 8)]
        assert float(records[0]['unit_nav']) == pytest.approx(1.1777)
        assert records[0]['acc_nav'] is None, 'LJJZ 缺失时留 None，不拿 unit_nav 顶替'

    @patch('app.services.fund.fund_nav_resolve.requests.get')
    def test_request_failure_returns_empty(self, mock_get):
        mock_get.side_effect = RuntimeError('boom')
        assert fund_nav_resolve.fetch_nav_between(CODE, date(2020, 5, 1), date(2020, 5, 9)) == []
