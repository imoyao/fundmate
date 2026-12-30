# -*- coding: utf-8 -*-
"""基金池优选榜单快照：provider 解析 / 读服务空态与 stale / job 幂等 upsert。

全部 HTTP 均 mock，不打真实网络；DB 用 conftest 的每用例临时文件库。
重点锁住四条契约：
1. 空榜合法、缺字段行跳过、payload 原样（yield_value / count 都不加工）；
2. langya 独立端点（顶层数组）解析、合并首位、失败不影响主 13 榜；
3. 无快照绝不造数，stale 只按最新 as_of 判断；
4. 同 (board_key, fund_code, as_of) 重跑覆盖，不堆行。
"""

from datetime import date, datetime
from unittest.mock import MagicMock

import pytest
from sqlalchemy import inspect

from app.core.database import Base
from app.core.db_factory import DATA_DOMAIN_REGISTRY, DOMAIN_MARKET
from app.domains.funds.models import FundLeaderboardSnapshot
from app.services.fund import fund_leaderboard_provider as provider
from app.services.fund import fund_leaderboard_service as service
from app.services.sync.jobs.fund_leaderboard_job import FundLeaderboardSyncJob


def _response(payload):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def _sample_payload():
    """按实测契约的最小形状：13 榜里取 3 个（含当期空榜 defensive）。"""
    return {
        'success': True,
        'data': {
            'recovery': {
                'title': '回撤修复榜',
                'description': '别人恐慌我贪婪',
                'funds': [
                    {
                        'fund_code': '019141.OF',
                        'fund_name': '易方达电信主题',
                        'rank': 1,
                        'rank_display': '🥇',
                        'yield_value': -0.115306,
                        'max_drawback': -0.15,
                    },
                    {'fund_name': '缺代码行', 'rank': 2},  # 无 fund_code ⇒ 跳过
                ],
            },
            'newhigh': {
                'title': '持续新高榜',
                'description': '偷偷创新高',
                'funds': [{'fund_code': '002376.OF', 'fund_name': '新高基金', 'rank': 1, 'yield_value': 47}],
            },
            'defensive': {'title': '极致抗跌榜', 'description': '守钱', 'funds': []},
        },
    }


def _langya_payload():
    """琅琊榜独立端点：data 是顶层数组，count / ranking_names 原样透出。"""
    return {
        'success': True,
        'data': [
            {
                'fund_code': '021179.OF',
                'fund_name': '易方达产业机遇混合A',
                'count': 3,
                'ranking_names': ['持续新高', '滚动UPI', '步步高升'],
                'rank': 1,
                'rank_display': '🥇',
                'rank_style': 'gold',
                'is_top3': True,
            },
            {'fund_name': '缺代码行', 'count': 1, 'ranking_names': ['UPI榜']},
        ],
    }


class TestProvider:
    def test_parse_payload_keeps_empty_board_and_raw_rows(self):
        boards = provider.parse_payload(_sample_payload())
        assert [b['board_key'] for b in boards] == ['recovery', 'newhigh', 'defensive']
        recovery = boards[0]
        assert recovery['title'] == '回撤修复榜'
        assert len(recovery['funds']) == 1  # 缺 fund_code 的行被跳过
        row = recovery['funds'][0]
        # 整行原样：未抽列、未改 yield_value、未删 rank_display
        assert row['yield_value'] == -0.115306
        assert row['rank_display'] == '🥇'
        assert boards[2]['funds'] == []

    @pytest.mark.parametrize(
        'bad',
        [
            {'success': False, 'data': {}},
            {'success': True, 'data': []},
            {'success': True},
            None,
        ],
    )
    def test_parse_payload_bad_shape_returns_empty(self, bad):
        assert provider.parse_payload(bad) == []

    def test_parse_langya_payload_keeps_count_and_ranking_names(self):
        funds = provider.parse_langya_payload(_langya_payload())
        assert len(funds) == 1  # 缺 fund_code 的行跳过
        row = funds[0]
        assert row['count'] == 3
        assert row['ranking_names'] == ['持续新高', '滚动UPI', '步步高升']
        assert row['rank_display'] == '🥇'

    @pytest.mark.parametrize('bad', [None, {'success': False, 'data': []}, {'success': True, 'data': {}}])
    def test_parse_langya_payload_bad_shape_returns_none(self, bad):
        assert provider.parse_langya_payload(bad) is None

    def test_parse_langya_payload_empty_array_is_valid(self):
        assert provider.parse_langya_payload({'success': True, 'data': []}) == []

    def test_fetch_all_boards_mocks_http_and_merges_langya_first(self, monkeypatch):
        calls = []

        def _fake_get(url, **kwargs):
            calls.append((url, kwargs))
            if url == provider.LANGYA_URL:
                return _response(_langya_payload())
            return _response(_sample_payload())

        monkeypatch.setattr(provider.requests, 'get', _fake_get)
        boards = provider.fetch_all_boards()
        assert [c[0] for c in calls] == [provider.BASE_URL, provider.LANGYA_URL]
        assert all(c[1]['timeout'] == provider.TIMEOUT for c in calls)
        assert [b['board_key'] for b in boards] == [
            'langya',
            'recovery',
            'newhigh',
            'defensive',
        ]
        langya = boards[0]
        assert langya['title'] == '基金琅琊榜'
        assert '不构成推荐' in langya['description']
        assert langya['funds'][0]['count'] == 3
        assert langya['funds'][0]['ranking_names'] == ['持续新高', '滚动UPI', '步步高升']

    def test_langya_failure_does_not_break_main_boards(self, monkeypatch):
        def _fake_get(url, **kwargs):
            if url == provider.LANGYA_URL:
                raise RuntimeError('langya down')
            return _response(_sample_payload())

        monkeypatch.setattr(provider.requests, 'get', _fake_get)
        boards = provider.fetch_all_boards()
        assert [b['board_key'] for b in boards] == ['recovery', 'newhigh', 'defensive']

    def test_empty_langya_array_keeps_empty_board(self, monkeypatch):
        def _fake_get(url, **kwargs):
            if url == provider.LANGYA_URL:
                return _response({'success': True, 'data': []})
            return _response(_sample_payload())

        monkeypatch.setattr(provider.requests, 'get', _fake_get)
        boards = provider.fetch_all_boards()
        assert boards[0]['board_key'] == 'langya'
        assert boards[0]['funds'] == []

    def test_fetch_all_boards_failure_is_silent(self, monkeypatch):
        def _boom(*a, **kw):
            raise RuntimeError('upstream down')

        monkeypatch.setattr(provider.requests, 'get', _boom)
        assert provider.fetch_all_boards() == []

    @pytest.mark.parametrize('raw', ['0', 'false', 'no', 'off', 'OFF'])
    def test_kill_switch_off_skips_http(self, monkeypatch, raw):
        monkeypatch.setenv('FUND_LEADERBOARD_ENABLED', raw)
        monkeypatch.setattr(
            provider.requests,
            'get',
            lambda *a, **kw: pytest.fail('关停后不得发请求'),
        )
        assert provider.enabled() is False
        assert provider.fetch_all_boards() == []

    @pytest.mark.parametrize('raw', ['', '1', 'yes', 'maybe'])
    def test_kill_switch_garbage_keeps_default_on(self, monkeypatch, raw):
        monkeypatch.setenv('FUND_LEADERBOARD_ENABLED', raw)
        assert provider.enabled() is True

    def test_parse_nav_date_tolerant(self):
        assert provider.parse_nav_date('2026-12-15') == date(2026, 12, 15)
        assert provider.parse_nav_date('2026/12/15 00:00:00') == date(2026, 12, 15)
        assert provider.parse_nav_date(datetime(2026, 12, 15, 10, 0)) == date(2026, 12, 15)
        assert provider.parse_nav_date('not-a-date') is None
        assert provider.parse_nav_date(None) is None


class TestReadService:
    def test_empty_db_returns_empty_boards_no_fabrication(self, db):
        result = service.resolve_fund_pool(db)
        assert result == {'as_of': None, 'stale': True, 'boards': []}

    def test_stale_only_depends_on_latest_as_of(self, db, monkeypatch):
        monkeypatch.setattr(service, 'today_shanghai', lambda: date(2026, 12, 16))
        db.add(
            FundLeaderboardSnapshot(
                board_key='recovery',
                fund_code='019141.OF',
                fund_name='A',
                rank=1,
                as_of=date(2026, 12, 12),  # 4 天前 ⇒ 超过 3 天
                payload={'fund_code': '019141.OF', 'yield_value': 0.1},
                fetched_at=datetime(2026, 12, 12, 20, 0),
            )
        )
        db.commit()
        result = service.resolve_fund_pool(db)
        assert result['as_of'] == '2026-12-12'
        assert result['stale'] is True
        assert result['boards'][0]['key'] == 'recovery'
        assert result['boards'][0]['funds'][0]['yield_value'] == 0.1  # 原样透出

        # 同一天重抓（payload 更新）只认最新 as_of 那批：加一条 12-16 的行后不再 stale
        db.add(
            FundLeaderboardSnapshot(
                board_key='newhigh',
                fund_code='002376.OF',
                fund_name='B',
                rank=1,
                as_of=date(2026, 12, 16),
                payload={'fund_code': '002376.OF', 'yield_value': 47},
                fetched_at=datetime(2026, 12, 16, 21, 50),
            )
        )
        db.commit()
        result = service.resolve_fund_pool(db)
        assert result['as_of'] == '2026-12-16'
        assert result['stale'] is False
        assert [b['key'] for b in result['boards']] == ['newhigh']  # 不跨日混拼


class TestSyncJob:
    @pytest.fixture
    def job(self, db):
        return FundLeaderboardSyncJob(db)

    def test_run_is_idempotent_upsert(self, job, db, monkeypatch):
        boards = provider.parse_payload(_sample_payload())

        def _fake_fetch():
            return boards

        monkeypatch.setattr('app.services.sync.jobs.fund_leaderboard_job.fetch_all_boards', _fake_fetch)
        monkeypatch.setattr(
            'app.services.sync.jobs.fund_leaderboard_job.now_shanghai',
            lambda: datetime(2026, 12, 16, 21, 50),
        )
        result1 = job.run()
        db.commit()
        result2 = job.run()
        db.commit()

        assert result1['status'] == result2['status'] == 'success'
        rows = db.query(FundLeaderboardSnapshot).all()
        # 2 条有效行（缺代码行跳过、空榜无行），重跑不堆行
        assert len(rows) == 2
        assert {r.board_key for r in rows} == {'recovery', 'newhigh'}
        assert all(r.as_of == date(2026, 12, 16) for r in rows)  # 无 nav_end ⇒ 抓取日回退
        recovery_row = next(r for r in rows if r.board_key == 'recovery')
        assert recovery_row.payload['yield_value'] == -0.115306
        assert recovery_row.payload['rank_display'] == '🥇'

    def test_nav_end_wins_and_skipped_upstream_is_noop(self, job, db, monkeypatch):
        payload = {
            'success': True,
            'data': {
                'overseas_qdii': {
                    'title': '海外QDII榜',
                    'funds': [
                        {
                            'fund_code': '513000.SH',
                            'fund_name': 'QDII',
                            'rank': 1,
                            'nav_end': '2026-12-15',
                            'yield_value': -0.029469,
                        }
                    ],
                }
            },
        }
        monkeypatch.setattr(
            'app.services.sync.jobs.fund_leaderboard_job.fetch_all_boards',
            lambda: provider.parse_payload(payload),
        )
        job.run()
        db.commit()
        rows = db.query(FundLeaderboardSnapshot).all()
        assert len(rows) == 1
        assert rows[0].as_of == date(2026, 12, 15)  # 行内 nav_end 优先于抓取日

        # 上游失败 ⇒ 不写、不删旧快照
        monkeypatch.setattr('app.services.sync.jobs.fund_leaderboard_job.fetch_all_boards', lambda: [])
        result = job.run()
        db.commit()
        assert result['status'] == 'success'
        assert result['stats']['total'] == 0
        assert db.query(FundLeaderboardSnapshot).count() == 1


class TestApi:
    def test_fund_pool_endpoint_returns_envelope(self, client):
        resp = client.get('/api/market/fund-pool/')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['message'] == 'success'
        assert body['data']['boards'] == []  # 空库走空态，不造数
        assert body['data']['stale'] is True


class TestCreateAll:
    def test_model_registered_in_metadata_and_market_domain(self, db):
        """必须确认 create_all 真能建表：表在 metadata、登记 market 域、库里确实存在。"""
        assert 'fund_leaderboard_snapshots' in Base.metadata.tables
        assert DATA_DOMAIN_REGISTRY['fund_leaderboard_snapshots'] == DOMAIN_MARKET
        assert 'fund_leaderboard_snapshots' in inspect(db.bind).get_table_names()
