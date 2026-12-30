# -*- coding: utf-8 -*-
"""探市「同类百分位前 20% 榜」只读装配（/api/market/manager-score-board/）。

覆盖：空库诚实空态 / 阈值过滤 + 排序 + tie-break / 缺失维度不参与该维度榜 /
limit 截断（total 不截断）/ 经理信息缺失降级 None / 接口信封与非法 limit /
stale 判定 / normalize_htbr 产出的真实 payload 形状。
"""

from datetime import timedelta

from app.core.exceptions import ErrorCode
from app.core.time_utils import today_shanghai
from app.domains.funds.models import FundCompany, Manager, ManagerScore
from app.services.manager.manager_score_board import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    STALE_DAYS,
    TOP_PERCENT,
    resolve_manager_score_board,
)
from app.services.manager.manager_score_sources import HTBR_ASPECTS, normalize_htbr

ALL_KEYS = [key for _aspect, key, _label in HTBR_ASPECTS]
# overall 的榜名是「综合百分位」（不是上游 label「综合评分」——percent 是百分位排名）
TITLE_BY_KEY = {
    key: ('综合百分位' if key == 'overall' else label) for _aspect, key, label in HTBR_ASPECTS
}


def _payload(scores, ranks=None, peers=None):
    """按归一化后的 payload 形状造 dimensions（7 条并列记录的子集）。"""
    ranks = ranks or {}
    peers = peers or {}
    dimensions = [
        {
            'key': key,
            'label': TITLE_BY_KEY[key],
            'percent': scores[key],
            'rank': ranks.get(key),
            'peer_count': peers.get(key),
        }
        for key in ALL_KEYS
        if key in scores
    ]
    return {'provider': 'htbr', 'dimensions': dimensions}


def _add_score(db, mgr_code, payload, as_of=None):
    db.add(ManagerScore(mgr_code=mgr_code, provider='htbr', payload_json=payload, as_of=as_of))


def _board(data, key):
    return next(board for board in data['boards'] if board['key'] == key)


def _codes(data, key):
    return [row['mgr_code'] for row in _board(data, key)['managers']]


def test_empty_db_returns_honest_empty_state(db):
    data = resolve_manager_score_board(db)
    assert data['as_of'] is None
    assert data['stale'] is True
    assert data['total_scored'] == 0
    assert data['boards'] == []
    assert data['empty_message'] == '暂无同类百分位数据'
    assert data['threshold'] == TOP_PERCENT == 80.0


def test_only_htbr_provider_rows_are_counted(db):
    _add_score(db, 'scored', _payload({'overall': 90.0}), as_of='2026-12-18')
    db.add(
        ManagerScore(
            mgr_code='ttfundonly',
            provider='ttfund',
            payload_json={'profile': {'manager_name': '某人'}},
            as_of='2026-12-18',
        )
    )
    db.commit()
    data = resolve_manager_score_board(db)
    assert data['total_scored'] == 1
    assert _codes(data, 'overall') == ['scored']


def test_threshold_ordering_and_tie_break(db):
    # 5 位经理：overall 95 并列两位（mgr_code 升序决定先后）、90、88、70（不过阈值）
    _add_score(
        db,
        'aaa111',
        _payload({'overall': 90.0, 'profitability': 85.0}, ranks={'overall': 30}, peers={'overall': 3500}),
        as_of='2026-12-18',
    )
    _add_score(db, 'bbb222', _payload({'overall': 95.0, 'profitability': 85.0}, ranks={'overall': 20}))
    _add_score(db, 'eee555', _payload({'overall': 95.0, 'profitability': 85.0}, ranks={'overall': 21}))
    _add_score(db, 'ccc333', _payload({'overall': 70.0, 'profitability': 90.0}), as_of='2026-12-20')
    _add_score(db, 'ddd444', _payload({'overall': 88.0, 'profitability': 79.9}), as_of='2026-12-18')
    db.commit()

    data = resolve_manager_score_board(db)
    assert [board['key'] for board in data['boards']] == ALL_KEYS
    assert [board['title'] for board in data['boards']] == [TITLE_BY_KEY[key] for key in ALL_KEYS]
    assert data['total_scored'] == 5
    assert data['as_of'] == '2026-12-20'
    assert data['empty_message'] == ''

    overall = _board(data, 'overall')
    # percent 降序 → overall 并列时按 mgr_code 升序；70 分不进榜
    assert overall['total'] == 4
    assert [row['mgr_code'] for row in overall['managers']] == ['bbb222', 'eee555', 'aaa111', 'ddd444']
    assert overall['managers'][0]['scores']['overall'] == 95.0

    profitability = _board(data, 'profitability')
    # 79.9 < 80 不进榜；85 分两位按 overall 降序 → mgr_code 升序；90 分的 ccc333 排第一
    assert profitability['total'] == 4
    assert [row['mgr_code'] for row in profitability['managers']] == ['ccc333', 'bbb222', 'eee555', 'aaa111']

    top_row = overall['managers'][2]  # aaa111
    assert list(top_row['scores']) == ALL_KEYS
    assert top_row['overall_rank'] == 30
    assert top_row['overall_peer_count'] == 3500
    assert top_row['as_of'] == '2026-12-18'


def test_missing_dimension_skips_board_but_keeps_null_score(db):
    _add_score(db, 'hasstock', _payload({'overall': 90.0, 'stock_selection': 95.0}))
    _add_score(db, 'nostock', _payload({'overall': 85.0}))
    db.commit()

    data = resolve_manager_score_board(db)
    stock = _board(data, 'stock_selection')
    assert stock['total'] == 1
    assert [row['mgr_code'] for row in stock['managers']] == ['hasstock']

    # 缺失维度的经理仍在其它维度榜里，行内该键为 None（不写 0）
    overall = _board(data, 'overall')
    assert [row['mgr_code'] for row in overall['managers']] == ['hasstock', 'nostock']
    row = next(item for item in overall['managers'] if item['mgr_code'] == 'nostock')
    assert row['scores']['stock_selection'] is None
    assert row['scores']['overall'] == 85.0
    assert list(row['scores']) == ALL_KEYS
    # 完全没人有该维度的榜仍交出榜壳、只是空榜
    assert _board(data, 'timing')['total'] == 0
    assert _board(data, 'timing')['managers'] == []


def test_limit_truncates_managers_but_not_total(db):
    for index in range(5):
        _add_score(db, f'mgr_{index}', _payload({'overall': 99.0 - index}))
    db.commit()

    data = resolve_manager_score_board(db, limit=2)
    overall = _board(data, 'overall')
    assert overall['total'] == 5
    assert [row['mgr_code'] for row in overall['managers']] == ['mgr_0', 'mgr_1']

    # 兜底夹取：limit 下限 1、上限 MAX_LIMIT（不抛错、不越界）
    assert len(_board(resolve_manager_score_board(db, limit=0), 'overall')['managers']) == 1
    assert len(_board(resolve_manager_score_board(db, limit=MAX_LIMIT * 10), 'overall')['managers']) == 5


def test_manager_identity_from_managers_and_company(db):
    company = FundCompany(code='80000229', name='易方达基金')
    db.add(company)
    db.flush()
    db.add(Manager(mgr_code='mgrfound', name='张坤', company_id=company.id))
    _add_score(db, 'mgrfound', _payload({'overall': 99.0}), as_of='2026-12-18')
    _add_score(db, 'orphan01', _payload({'overall': 98.0}), as_of='2026-12-18')
    db.commit()

    data = resolve_manager_score_board(db)
    rows = _board(data, 'overall')['managers']
    assert [row['mgr_code'] for row in rows] == ['mgrfound', 'orphan01']
    # managers 表有对应行：带姓名与公司
    assert rows[0]['manager_name'] == '张坤'
    assert rows[0]['company_name'] == '易方达基金'
    # managers 表查不到：不丢行、不造名
    assert rows[1]['manager_name'] is None
    assert rows[1]['company_name'] is None


def test_stale_flag_uses_as_of_age(db):
    old = (today_shanghai() - timedelta(days=STALE_DAYS + 1)).isoformat()
    _add_score(db, 'staleone', _payload({'overall': 90.0}), as_of=old)
    db.commit()
    data = resolve_manager_score_board(db)
    assert data['as_of'] == old
    assert data['stale'] is True

    fresh = today_shanghai().isoformat()
    db.query(ManagerScore).filter(ManagerScore.mgr_code == 'staleone').update({'as_of': fresh})
    db.commit()
    data = resolve_manager_score_board(db)
    assert data['as_of'] == fresh
    assert data['stale'] is False


def test_accepts_payload_produced_by_normalize_htbr(db):
    payload = normalize_htbr(
        {
            'records': [
                {'aspect': '综合评价', 'top': 10, 'num': 1000, 'typename': '普通股票型'},
                {'aspect': '盈利能力', 'top': 5, 'num': 1000},
            ]
        }
    )
    assert payload is not None
    db.add(ManagerScore(mgr_code='normalized', provider='htbr', payload_json=payload, as_of='2026-12-18'))
    db.commit()

    data = resolve_manager_score_board(db)
    row = _board(data, 'overall')['managers'][0]
    assert row['mgr_code'] == 'normalized'
    assert row['scores']['overall'] == 99.0
    assert row['scores']['profitability'] == 99.5
    assert row['scores']['timing'] is None
    assert row['overall_rank'] == 10
    assert row['overall_peer_count'] == 1000


def _seed_endpoint_rows(db):
    company = FundCompany(code='80000229', name='易方达基金')
    db.add(company)
    db.flush()
    db.add(Manager(mgr_code='ep_a', name='甲经理', company_id=company.id))
    _add_score(db, 'ep_a', _payload({'overall': 99.0, 'profitability': 96.0}), as_of='2026-12-18')
    _add_score(db, 'ep_b', _payload({'overall': 97.0, 'profitability': 92.0}), as_of='2026-12-18')
    _add_score(db, 'ep_c', _payload({'overall': 95.0, 'profitability': 90.0}), as_of='2026-12-18')
    db.commit()


def test_endpoint_returns_envelope(client, db):
    _seed_endpoint_rows(db)
    resp = client.get('/api/market/manager-score-board/')
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['message'] == 'success'
    data = body['data']
    assert data['total_scored'] == 3
    assert data['threshold'] == 80.0
    assert [board['key'] for board in data['boards']] == ALL_KEYS
    assert len(_board(data, 'overall')['managers']) == 3


def test_endpoint_limit_param_truncates(client, db):
    _seed_endpoint_rows(db)
    resp = client.get('/api/market/manager-score-board/?limit=1')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    overall = _board(data, 'overall')
    assert overall['total'] == 3
    assert [row['mgr_code'] for row in overall['managers']] == ['ep_a']


def test_endpoint_rejects_non_integer_limit(client, db):
    resp = client.get('/api/market/manager-score-board/?limit=abc')
    assert resp.status_code == 400
    body = resp.get_json()
    assert body['error_code'] == ErrorCode.INVALID_PARAMS.code
    assert body['message'] == 'limit 必须是整数'


def test_endpoint_default_limit_matches_service(client, db):
    _seed_endpoint_rows(db)
    resp = client.get('/api/market/manager-score-board/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert len(_board(data, 'overall')['managers']) == min(DEFAULT_LIMIT, 3)
