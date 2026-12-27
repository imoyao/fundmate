# -*- coding: utf-8 -*-
"""经理评分 / 画像（华泰经理评分 + 天天基金画像）判据。

覆盖四件事：

1. **归一化**：华泰 7 条记录 → 7 个维度（含「综合评分」，label 完整中文、percent=(1−top/num)×100）；
   天天基金 → profile / performance / risk_metrics（1/3/5 年 + 半年度 + se），单位与字段对齐；
2. **用户通道门控**：未登录 / 未连接 → ``not_connected`` 且**零上游调用**；
3. **持久化**：已连接首访**先回 pending、后台拉取落库**（2026-12-23：冷启动约 12s，
   不能占着请求等），二次访问读库零调用；refresh 内容变化才追加历史，内容未变不追加；
   拉取失败保留旧快照；同一来源并发不重复拉、失败结论在 TTL 内复用；
4. **重名消歧**：天天基金返回的公司与本地不一致时按候选消歧，消歧不了不猜（empty）。
"""

from __future__ import annotations

import pytest

from app.domains.funds.models import FundCompany, Manager, ManagerScore, ManagerScoreHistory
from app.services.manager import manager_score as score
from app.services.manager import manager_score_sources as sources

HTBR_CODE = '4202a53a90fb'


@pytest.fixture(autouse=True)
def _reset_score_state():
    """进程内「正在拉 / 刚失败」两表是模块级状态，用例之间必须清干净。"""
    score._INFLIGHT.clear()
    score._FAILED.clear()
    yield
    score._INFLIGHT.clear()
    score._FAILED.clear()


def _inline_background(monkeypatch):
    """把后台线程改成同步执行：首访仍回 pending，但落库在本次调用内完成。"""
    monkeypatch.setattr(
        score,
        '_start_background',
        lambda bind, mgr_code, provider, user_id: score._background_fetch(bind, mgr_code, provider, user_id),
    )


def _seed_manager(db, *, code=HTBR_CODE, name='张坤', company='易方达基金'):
    comp = db.query(FundCompany).filter(FundCompany.name == company).first()
    if comp is None:
        comp = FundCompany(code='T9001', name=company)
        db.add(comp)
        db.flush()
    mgr = db.query(Manager).filter(Manager.mgr_code == code).first()
    if mgr is None:
        mgr = Manager(mgr_code=code, name=name, company_id=comp.id)
        db.add(mgr)
        db.flush()
    db.commit()
    return mgr


def _htbr_data():
    """与 2026-12-22 实测响应同形（张坤：7 条记录）。"""
    rows = [
        ('选股', 1568, 1654),
        ('业绩稳定性', 2539, 3158),
        ('盈利能力', 2906, 3161),
        ('综合评价', 1978, 3513),
        ('择时', 856, 1654),
        ('风险控制能力', 768, 3010),
        ('个人能力', 36, 3513),
    ]
    return {
        'recordCount': len(rows),
        'records': [
            {
                'personalcode': 101001615,
                'chinesename': '张坤',
                'enddate': '2026-12-18',
                'typecode': 999,
                'typename': '全部基金',
                'aspect': aspect,
                'aspectscore': 10.0,
                'avgscore': 40.0,
                'num': num,
                'top': top,
                'percent': (1 - top / num) * 100,
            }
            for aspect, top, num in rows
        ],
    }


def _ttfund_raw():
    return {
        'success': True,
        'errorCode': 0,
        'data': {
            'manager_profile': {
                'manager_id': '30189744',
                'manager_name': '张坤',
                'company': '易方达基金管理有限公司',
                'start_date': '2012-09-28 00:00:00',
                'years_of_experience_days': 5198.0,
                'education': '硕士',
                'profile_summary': '张坤先生:理学硕士。',
                'current_fund_count': 6.0,
                'total_fund_count': 8.0,
                'total_aum': 29306700409.56,
                'representative_fund_code': '110011',
                'representative_fund_name': '易方达优质精选混合(QDII)A',
                'representative_fund_type': 'QDII-混合偏股',
                'representative_fund_return_1y': -25.14,
                'representative_fund_manage_return': 470.13,
            },
            'performance_overview': {
                'annualized_return': 6.0094,
                'best_return_since_inception': 306.9989,
                'win_rate_vs_benchmark': 49.2468,
                'max_drawdown': 0.6234,
                'ytd_return': -27.0976,
                'return_3y': -16.3735,
                'return_5y': -45.0801,
                'best_annual_return': '暂无公开数据',
                'risk_metrics': {
                    'max_drawdown': {
                        'half_year': {'value': 14.9779, 'end_date': '2026-11-25'},
                        'year_1': {'value': 34.0461, 'rank': 1081.0, 'rank_total': 1884.0, 'end_date': '2026-11-25'},
                        'year_3': {'value': 36.2603, 'rank': 818.0, 'rank_total': 1367.0, 'end_date': '2026-11-25'},
                        'year_5': {'value': 47.9082, 'rank': 643.0, 'rank_total': 951.0, 'end_date': '2026-11-25'},
                        'se': {'value': 59.9428, 'end_date': '2026-11-25'},
                    },
                    'sharpe': {
                        'year_1': {'value': 2.3443, 'rank': 1884.0, 'rank_total': 1884.0},
                        'year_3': {'value': 0.2816, 'rank': 1316.0, 'rank_total': 1367.0},
                        'year_5': {'value': 0.5849, 'rank': 922.0, 'rank_total': 951.0},
                    },
                    'volatility': {
                        'year_1': {'value': 14.3681, 'rank': 298.0, 'rank_total': 1884.0},
                        'year_3': {'value': 19.1233, 'rank': 409.0, 'rank_total': 1367.0},
                        'year_5': {'value': 19.6409, 'rank': 378.0, 'rank_total': 951.0},
                    },
                },
            },
            'resolution_selected': {
                'code': '30189744',
                'name': '张坤',
                'companyname': '易方达基金',
            },
            'disambiguation_candidates': [
                {'code': '30189744', 'name': '张坤', 'companyname': '易方达基金'},
            ],
            'risk_disclaimer': '风险提示：历史业绩不代表未来表现。',
        },
    }


# ── 1. 归一化 ──


def test_normalize_htbr_maps_seven_dimensions_with_full_labels():
    payload = sources.normalize_htbr(_htbr_data())
    assert payload is not None
    assert payload['provider'] == 'htbr'
    assert payload['channel'] == '华泰柏瑞ETF'
    assert payload['vendor'] == '恒生聚源'
    assert payload['as_of'] == '2026-12-18'
    dims = payload['dimensions']
    assert [d['key'] for d in dims] == [
        'overall',
        'profitability',
        'stability',
        'stock_selection',
        'timing',
        'risk_control',
        'individual',
    ]
    # 完整中文名，不硬压两字
    assert [d['label'] for d in dims] == [
        '综合评分',
        '盈利能力',
        '业绩稳定性',
        '选股能力',
        '择时能力',
        '风险控制',
        '个人能力',
    ]
    overall = dims[0]
    # 综合评价是一条独立记录（池 3513，rank 1978），不是前端加权的总分
    assert overall['peer_count'] == 3513
    assert overall['rank'] == 1978
    assert overall['percent'] == pytest.approx(round((1 - 1978 / 3513) * 100, 2))
    # 各维度同类池大小不同
    assert dims[3]['peer_count'] == 1654


def test_normalize_htbr_rejects_empty_or_bad():
    assert sources.normalize_htbr({}) is None
    assert sources.normalize_htbr({'records': []}) is None
    assert sources.normalize_htbr({'records': [{'aspect': '未知维度', 'num': 10, 'top': 1}]}) is None


def test_normalize_ttfund_profile_performance_and_risk():
    payload = sources.normalize_ttfund(_ttfund_raw())
    assert payload is not None
    assert payload['provider'] == 'ttfund'
    assert payload['manager_id'] == '30189744'
    assert payload['manager_name'] == '张坤'
    assert payload['as_of'] == '2026-11-25'  # 风险指标里最新的 end_date
    prof = payload['profile']
    assert prof['start_date'] == '2012-09-28'
    assert prof['experience_years'] == pytest.approx(round(5198 / 365, 2))
    assert prof['total_aum_yi'] == pytest.approx(round(29306700409.56 / 1e8, 2))
    assert prof['representative_fund_code'] == '110011'
    perf = payload['performance']
    assert perf['annualized_return'] == pytest.approx(6.0094)
    assert perf['return_3y'] == pytest.approx(-16.3735)
    # 量纲不确定的 performance_overview.max_drawdown 不纳入归一化（防误导）
    assert 'max_drawdown' not in perf
    risk = payload['risk_metrics']
    assert set(risk) == {'max_drawdown', 'sharpe', 'volatility'}
    assert risk['max_drawdown']['year_1']['value'] == pytest.approx(34.0461)
    assert risk['max_drawdown']['year_1']['rank'] == 1081
    assert risk['max_drawdown']['year_1']['rank_total'] == 1884
    assert risk['max_drawdown']['half_year']['rank'] is None
    assert risk['sharpe']['year_5']['value'] == pytest.approx(0.5849)
    assert risk['volatility']['year_3']['rank_total'] == 1367


def test_normalize_ttfund_accepts_unwrapped_data_and_rejects_empty():
    unwrapped = _ttfund_raw()['data']
    assert sources.normalize_ttfund(unwrapped)['manager_id'] == '30189744'
    assert sources.normalize_ttfund({'success': True, 'data': {}}) is None
    assert sources.normalize_ttfund(None) is None


# ── 2. 天天基金重名消歧 ──


def test_fetch_ttfund_disambiguates_by_company():
    calls = []
    raw_wrong_company = _ttfund_raw()
    raw_wrong_company['data']['resolution_selected'] = {'code': '999', 'name': '张坤', 'companyname': '其他基金'}
    raw_wrong_company['data']['disambiguation_candidates'] = [
        {'code': '999', 'name': '张坤', 'companyname': '其他基金'},
        {'code': '30189744', 'name': '张坤', 'companyname': '易方达基金'},
    ]
    raw_right = _ttfund_raw()

    def fake_call(user_id, fields):
        calls.append(fields)
        return raw_wrong_company if 'manager_id' not in fields else raw_right

    payload = sources.fetch_ttfund('4', name='张坤', company='易方达基金', invoke=fake_call)
    assert payload['manager_id'] == '30189744'
    assert calls[0] == {'manager_name': '张坤'}
    assert calls[1] == {'manager_id': '30189744'}


def test_fetch_ttfund_ambiguous_company_raises_empty():
    raw = _ttfund_raw()
    raw['data']['resolution_selected'] = {'code': '999', 'name': '张坤', 'companyname': '其他基金'}
    raw['data']['disambiguation_candidates'] = [{'code': '999', 'name': '张坤', 'companyname': '其他基金'}]

    with pytest.raises(sources.ManagerScoreSourceError) as ei:
        sources.fetch_ttfund('4', name='张坤', company='易方达基金', invoke=lambda uid, f: raw)
    assert ei.value.kind == 'empty'
    assert '所属公司与本地不一致' in str(ei.value)


def test_fetch_ttfund_accepts_unique_candidate_without_company():
    """已离任经理：companyname=null / profile.company=''，但候选仅 1 位 ⇒ 无同名可歧义，放行。"""
    raw = _ttfund_raw()
    raw['data']['resolution_selected'] = {'code': '30197570', 'name': '周珊珊', 'companyname': None}
    raw['data']['disambiguation_candidates'] = [{'code': '30197570', 'name': '周珊珊', 'companyname': None}]
    raw['data']['manager_profile']['manager_id'] = '30197570'
    raw['data']['manager_profile']['manager_name'] = '周珊珊'
    raw['data']['manager_profile']['company'] = ''
    raw['data']['manager_profile']['is_present'] = '0'

    payload = sources.fetch_ttfund('4', name='周珊珊', company='交银施罗德基金', invoke=lambda uid, f: raw)
    assert payload['manager_id'] == '30197570'
    assert payload['manager_name'] == '周珊珊'


def test_fetch_ttfund_multiple_candidates_without_company_raises_accurate_message():
    raw = _ttfund_raw()
    raw['data']['resolution_selected'] = {'code': '999', 'name': '张坤', 'companyname': None}
    raw['data']['disambiguation_candidates'] = [
        {'code': '999', 'name': '张坤', 'companyname': None},
        {'code': '30189744', 'name': '张坤', 'companyname': None},
    ]
    raw['data']['manager_profile']['company'] = ''

    with pytest.raises(sources.ManagerScoreSourceError) as ei:
        sources.fetch_ttfund('4', name='张坤', company='易方达基金', invoke=lambda uid, f: raw)
    assert ei.value.kind == 'empty'
    assert '2 位同名基金经理' in str(ei.value)
    assert '未返回所属公司' in str(ei.value)


def test_fetch_ttfund_candidate_company_matches_full_name():
    """候选公司给全称时也要匹配本地简称（与解析结果同一口径）。"""
    calls = []
    raw_wrong_company = _ttfund_raw()
    raw_wrong_company['data']['resolution_selected'] = {'code': '999', 'name': '张坤', 'companyname': '其他基金'}
    raw_wrong_company['data']['disambiguation_candidates'] = [
        {'code': '999', 'name': '张坤', 'companyname': '其他基金'},
        {'code': '30189744', 'name': '张坤', 'companyname': '易方达基金管理有限公司'},
    ]
    raw_right = _ttfund_raw()

    def fake_call(user_id, fields):
        calls.append(fields)
        return raw_wrong_company if 'manager_id' not in fields else raw_right

    payload = sources.fetch_ttfund('4', name='张坤', company='易方达基金', invoke=fake_call)
    assert payload['manager_id'] == '30189744'
    assert calls[-1] == {'manager_id': '30189744'}


def test_fetch_ttfund_explicit_manager_id_skips_company_gate():
    raw = _ttfund_raw()
    raw['data']['resolution_selected'] = {'code': '30197570', 'name': '周珊珊', 'companyname': None}
    raw['data']['disambiguation_candidates'] = [{'code': '30197570', 'name': '周珊珊', 'companyname': None}]
    raw['data']['manager_profile']['company'] = ''
    calls = []

    def fake_call(user_id, fields):
        calls.append(fields)
        return raw

    payload = sources.fetch_ttfund(
        '4', name='周珊珊', company='交银施罗德基金', manager_id='30197570', invoke=fake_call
    )
    assert payload['manager_id'] == '30197570'
    assert calls == [{'manager_id': '30197570'}]


# ── 3. 门控 / 持久化 / 历史 ──


def _patch_connected(monkeypatch, providers):
    monkeypatch.setattr(score, '_connected_set', lambda user_id: frozenset(providers))


def _patch_fetches(monkeypatch, *, htbr=None, ttfund=None):
    monkeypatch.setattr(score, '_resolve_htbr_code', lambda db, manager, user_id: '101001615')
    if htbr is not None:
        monkeypatch.setattr(sources, 'fetch_htbr', htbr)
    if ttfund is not None:
        monkeypatch.setattr(sources, 'fetch_ttfund', ttfund)


def test_not_connected_makes_zero_upstream_calls(monkeypatch, db):
    _seed_manager(db)
    _patch_connected(monkeypatch, [])

    def boom(*a, **k):
        raise AssertionError('未连接时绝不能打上游')

    _patch_fetches(monkeypatch, htbr=boom, ttfund=boom)
    data = score.build_manager_score(db, HTBR_CODE, user_id=1)
    assert data is not None
    assert [s['provider'] for s in data['sources']] == ['htbr', 'ttfund']
    for src in data['sources']:
        assert src['status'] == 'not_connected'
        assert src['connected'] is False
        assert src['payload'] is None
        assert src['connect_card'] == src['provider']


def test_anonymous_user_never_connected(db):
    _seed_manager(db)
    data = score.build_manager_score(db, HTBR_CODE, user_id=None)
    assert all(s['status'] == 'not_connected' for s in data['sources'])


def test_unknown_manager_returns_none(db):
    assert score.build_manager_score(db, 'MGR_NOT_EXIST', user_id=1) is None


def test_first_fetch_persists_current_and_history_then_cache_hit(monkeypatch, db):
    _seed_manager(db)
    _patch_connected(monkeypatch, {'htbr'})
    _inline_background(monkeypatch)
    calls = []

    def fake_htbr(user_id, *, personal_code, invoke=None):
        calls.append(personal_code)
        payload = sources.normalize_htbr(_htbr_data())
        payload['personal_code'] = personal_code
        return payload

    _patch_fetches(monkeypatch, htbr=fake_htbr)

    # 首访：请求里不等上游，直接回 pending（2026-12-23 修「首访必超时、要点重试」）
    cold = score.build_manager_score(db, 'MGR_' + HTBR_CODE.upper(), user_id=1)
    assert cold['sources'][0]['status'] == 'pending'
    assert cold['sources'][0]['payload'] is None

    # 后台拉完落库后，下一次请求命中快照
    first = score.build_manager_score(db, HTBR_CODE, user_id=1)
    htbr_src = first['sources'][0]
    assert htbr_src['status'] == 'ok', htbr_src
    assert htbr_src['payload']['dimensions'][0]['label'] == '综合评分'
    # 内部编号不出现在出参里
    assert 'personal_code' not in htbr_src['payload']
    assert htbr_src['as_of'] == '2026-12-18'
    assert len(calls) == 1

    row = db.query(ManagerScore).filter_by(mgr_code=HTBR_CODE, provider='htbr').first()
    assert row is not None and row.as_of == '2026-12-18'
    assert db.query(ManagerScoreHistory).filter_by(mgr_code=HTBR_CODE, provider='htbr').count() == 1

    # 二次访问：读库命中，不再调用上游
    second = score.build_manager_score(db, HTBR_CODE, user_id=1)
    assert second['sources'][0]['status'] == 'ok'
    assert len(calls) == 1


def test_concurrent_cold_requests_start_only_one_fetch(monkeypatch, db):
    """首访并发（前端轮询 / 多人同开）只许起一次上游拉取，不得重复烧额度。"""
    _seed_manager(db)
    _patch_connected(monkeypatch, {'htbr'})
    started: list = []
    calls: list = []
    monkeypatch.setattr(score, '_start_background', lambda bind, mgr_code, provider, uid: started.append(provider))
    _patch_fetches(monkeypatch, htbr=lambda *a, **k: calls.append(1))

    first = score.build_manager_score(db, HTBR_CODE, user_id=1)
    second = score.build_manager_score(db, HTBR_CODE, user_id=1)

    assert first['sources'][0]['status'] == 'pending'
    assert second['sources'][0]['status'] == 'pending'
    assert started == ['htbr']
    assert calls == []


def test_failure_is_reused_until_ttl(monkeypatch, db):
    """失败结论在 FAILURE_TTL 内复用：轮询不得每 2.5 秒重打一次上游。"""
    _seed_manager(db)
    _patch_connected(monkeypatch, {'htbr'})
    _inline_background(monkeypatch)
    calls: list = []

    def empty_htbr(*a, **k):
        calls.append(1)
        raise sources.ManagerScoreSourceError('华泰未返回该经理的评分记录', kind='empty')

    _patch_fetches(monkeypatch, htbr=empty_htbr)

    score.build_manager_score(db, HTBR_CODE, user_id=1)  # pending + 背景失败
    got = score.build_manager_score(db, HTBR_CODE, user_id=1)
    again = score.build_manager_score(db, HTBR_CODE, user_id=1)

    assert got['sources'][0]['status'] == 'empty'
    assert again['sources'][0]['status'] == 'empty'
    assert len(calls) == 1


def test_history_one_row_per_as_of_and_appends_on_as_of_change(monkeypatch, db):
    """历史口径（2026-12-27）：同 ``(mgr_code, provider, as_of)`` 只留一条；as_of 变了才追加。"""
    _seed_manager(db)
    _patch_connected(monkeypatch, {'htbr'})
    _inline_background(monkeypatch)
    state = {'percent': 99.0, 'as_of': '2026-12-18'}

    def fake_htbr(user_id, *, personal_code, invoke=None):
        payload = sources.normalize_htbr(_htbr_data())
        payload['dimensions'][0]['percent'] = state['percent']
        payload['as_of'] = state['as_of']
        payload['personal_code'] = personal_code
        return payload

    _patch_fetches(monkeypatch, htbr=fake_htbr)

    score.build_manager_score(db, HTBR_CODE, user_id=1)  # 首访 pending
    score.build_manager_score(db, HTBR_CODE, user_id=1)  # 读到后台写好的快照
    # 强制刷新但内容未变 → 不重复记历史
    score.build_manager_score(db, HTBR_CODE, user_id=1, refresh=True)
    assert db.query(ManagerScoreHistory).filter_by(mgr_code=HTBR_CODE, provider='htbr').count() == 1

    # 同 as_of 改值：更新该 as_of 的唯一历史行（修正数据点，不新增同一时点）
    state['percent'] = 88.0
    got = score.build_manager_score(db, HTBR_CODE, user_id=1, refresh=True)
    assert got['sources'][0]['payload']['dimensions'][0]['percent'] == 88.0
    rows = db.query(ManagerScoreHistory).filter_by(mgr_code=HTBR_CODE, provider='htbr').all()
    assert len(rows) == 1
    assert rows[0].payload_json['dimensions'][0]['percent'] == 88.0
    row = db.query(ManagerScore).filter_by(mgr_code=HTBR_CODE, provider='htbr').first()
    assert row.payload_json['dimensions'][0]['percent'] == 88.0

    # as_of 变了（即使数值不变）→ 追加一行历史
    state['as_of'] = '2026-12-25'
    score.build_manager_score(db, HTBR_CODE, user_id=1, refresh=True)
    rows = db.query(ManagerScoreHistory).filter_by(mgr_code=HTBR_CODE, provider='htbr').all()
    assert sorted(r.as_of for r in rows) == ['2026-12-18', '2026-12-25']


def test_snapshot_visible_without_user_connection(monkeypatch, db):
    """批量预取系统 Key 落库后：未连接用户也能直接读快照（零上游调用）。"""
    _seed_manager(db)
    _patch_connected(monkeypatch, set())
    score._persist(db, HTBR_CODE, 'htbr', sources.normalize_htbr(_htbr_data()))

    def boom(*a, **k):
        raise AssertionError('有快照时不得打上游')

    _patch_fetches(monkeypatch, htbr=boom)
    data = score.build_manager_score(db, HTBR_CODE, user_id=1)
    htbr = data['sources'][0]
    assert htbr['status'] == 'ok'
    assert htbr['connected'] is False
    assert htbr['payload']['dimensions'][0]['label'] == '综合评分'


def test_refresh_without_connection_returns_cached_with_hint(monkeypatch, db):
    """未连接但库里有快照时点刷新：展示上次结果并提示连接后可刷新，不发上游请求。"""
    _seed_manager(db)
    _patch_connected(monkeypatch, set())
    score._persist(db, HTBR_CODE, 'htbr', sources.normalize_htbr(_htbr_data()))

    def boom(*a, **k):
        raise AssertionError('未连接用户点刷新不得打上游')

    _patch_fetches(monkeypatch, htbr=boom)
    data = score.build_manager_score(db, HTBR_CODE, user_id=1, refresh=True)
    htbr = data['sources'][0]
    assert htbr['status'] == 'ok'
    assert '连接后可刷新' in htbr['message']


def test_fetch_failure_keeps_old_snapshot_and_never_overwrites(monkeypatch, db):
    _seed_manager(db)
    _patch_connected(monkeypatch, {'htbr'})
    _inline_background(monkeypatch)

    def ok_htbr(user_id, *, personal_code, invoke=None):
        payload = sources.normalize_htbr(_htbr_data())
        payload['personal_code'] = personal_code
        return payload

    _patch_fetches(monkeypatch, htbr=ok_htbr)
    score.build_manager_score(db, HTBR_CODE, user_id=1)  # 首访 pending
    score.build_manager_score(db, HTBR_CODE, user_id=1)  # 快照落地

    def fail_htbr(*a, **k):
        raise sources.ManagerScoreSourceError('上游暂不可用', kind='error')

    monkeypatch.setattr(sources, 'fetch_htbr', fail_htbr)
    got = score.build_manager_score(db, HTBR_CODE, user_id=1, refresh=True)
    src = got['sources'][0]
    assert src['status'] == 'ok'  # 旧快照兜底
    assert src['payload']['dimensions'][0]['label'] == '综合评分'
    assert '展示上次结果' in src['message']


def test_fetch_failure_without_snapshot_is_honest_empty(monkeypatch, db):
    _seed_manager(db)
    _patch_connected(monkeypatch, {'htbr'})
    _inline_background(monkeypatch)

    def empty_htbr(*a, **k):
        raise sources.ManagerScoreSourceError('华泰未返回该经理的评分记录', kind='empty')

    _patch_fetches(monkeypatch, htbr=empty_htbr)
    cold = score.build_manager_score(db, HTBR_CODE, user_id=1)
    got = score.build_manager_score(db, HTBR_CODE, user_id=1)
    assert cold['sources'][0]['status'] == 'pending'
    src = got['sources'][0]
    assert src['status'] == 'empty'
    assert src['payload'] is None
    assert db.query(ManagerScore).count() == 0


def test_auth_error_maps_to_auth_required(monkeypatch, db):
    _seed_manager(db)
    _patch_connected(monkeypatch, {'htbr'})
    _inline_background(monkeypatch)
    from app.services.mcp.errors import McpAuthError

    def expired(*a, **k):
        raise McpAuthError('授权已过期，请重新连接', provider='htbr')

    _patch_fetches(monkeypatch, htbr=expired)
    score.build_manager_score(db, HTBR_CODE, user_id=1)  # 首访 pending
    got = score.build_manager_score(db, HTBR_CODE, user_id=1)
    src = got['sources'][0]
    assert src['status'] == 'auth_required'
    assert src['payload'] is None


def test_ttfund_source_roundtrip(monkeypatch, db):
    _seed_manager(db)
    _patch_connected(monkeypatch, {'ttfund'})
    _inline_background(monkeypatch)

    def fake_ttfund(user_id, *, name, company=None, manager_id=None, invoke=None):
        return sources.normalize_ttfund(_ttfund_raw())

    _patch_fetches(monkeypatch, ttfund=fake_ttfund)
    score.build_manager_score(db, HTBR_CODE, user_id=1)  # 首访 pending
    got = score.build_manager_score(db, HTBR_CODE, user_id=1)
    by_provider = {s['provider']: s for s in got['sources']}
    assert by_provider['htbr']['status'] == 'not_connected'
    tt = by_provider['ttfund']
    assert tt['status'] == 'ok'
    assert tt['payload']['risk_metrics']['max_drawdown']['year_1']['value'] == pytest.approx(34.0461)
    assert tt['as_of'] == '2026-11-25'
