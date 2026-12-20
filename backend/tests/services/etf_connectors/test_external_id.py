# -*- coding: utf-8 -*-
"""跨源外部 ID 解析缓存（external_id_mapping）与原理解析编排判据（2026-12-19）。

红线：
- 缓存只是投影：只落真实 resolve 接口返回，计划外不猜值；
- 经理重名不自动挑人、不落库；唯一命中才缓存，30 天 stale 重拉；
- ``status='error'`` 不覆盖既有好数据；
- 华泰 ``fund-resolve`` 多内码/零命中不猜，策展种子（source='seed'）仅兜底。
"""

from datetime import timedelta

from app.core.time_utils import now_shanghai
from app.domains.funds.models import ExternalIdMapping
from app.services.etf_connectors import external_id as ext


def _candidate(code, name='张坤', company='易方达基金'):
    return {
        'personalCode': code,
        'chineseName': name,
        'companyAbbrName': company,
        'gender': '男',
        'education': '硕士',
        'experienceTime': 12,
    }


def _manager_resp(*candidates):
    return {'matchCount': len(candidates), 'candidates': list(candidates)}


# ---- 经理解析 ----


def test_manager_resolve_unique_hit_caches_and_reuses(db):
    calls = []

    def fake_invoke(capability, params, *, user_id=None):
        calls.append((capability, params, user_id))
        return _manager_resp(_candidate('101001615'))

    first = ext.resolve_manager(db, '张坤', invoke=fake_invoke, user_id=7)
    assert first['resolved'] == '101001615'
    assert first['personalCode'] == '101001615'  # #3829 plan 引用别名
    assert first['resolvedPersonalCodes'] == ['101001615']
    assert first['fromCache'] is False
    assert first['matchCount'] == 1
    assert calls == [('htbr_manager_resolve', {'managerName': '张坤'}, '7')]

    row = db.query(ExternalIdMapping).one()
    assert (row.platform, row.entity_type, row.name, row.company) == (
        'htbr',
        'manager',
        '张坤',
        '易方达基金',
    )
    assert row.external_id == '101001615'
    assert row.source == 'resolve'
    assert row.status == 'ok'

    second = ext.resolve_manager(db, '张坤', invoke=fake_invoke, user_id=7)
    assert second['resolved'] == '101001615'
    assert second['fromCache'] is True
    assert len(calls) == 1

    third = ext.resolve_manager(db, '张坤', '易方达基金', invoke=fake_invoke, user_id=7)
    assert third['resolved'] == '101001615'
    assert third['fromCache'] is True
    assert len(calls) == 1


def test_manager_resolve_stale_cache_refetches_and_updates_single_row(db):
    old = now_shanghai() - timedelta(days=ext.CACHE_TTL_DAYS + 1)
    ext.upsert_external_id(
        db,
        platform='htbr',
        entity_type='manager',
        name='张坤',
        company='易方达基金',
        external_id='old',
        fetched_at=old,
    )

    def fake_invoke(capability, params, *, user_id=None):
        return _manager_resp(_candidate('new'))

    result = ext.resolve_manager(db, '张坤', invoke=fake_invoke)
    assert result['fromCache'] is False
    assert result['resolved'] == 'new'
    rows = db.query(ExternalIdMapping).all()
    assert len(rows) == 1
    assert rows[0].external_id == 'new'
    assert rows[0].source == 'resolve'


def test_manager_resolve_duplicate_name_requires_company_and_never_autopicks(db):
    payload = _manager_resp(
        _candidate('101', company='易方达基金'),
        _candidate('202', company='华夏基金'),
    )
    result = ext.resolve_manager(db, '张坤', invoke=lambda *a, **k: payload)
    assert result['resolved'] is None
    assert result['personalCode'] is None  # 重名不自动挑人，引用别名同样为空
    assert result['resolvedPersonalCodes'] == []
    assert result['matchCount'] == 2
    assert len(result['candidates']) == 2
    assert '不要自动挑' in result['note']
    assert db.query(ExternalIdMapping).count() == 0

    picked = ext.resolve_manager(db, '张坤', '华夏基金', invoke=lambda *a, **k: payload)
    assert picked['resolved'] == '202'
    row = db.query(ExternalIdMapping).one()
    assert row.company == '华夏基金'
    assert row.external_id == '202'

    def fail_if_called(*a, **k):
        raise AssertionError('同姓名+公司命中缓存后不应再调上游')

    cached = ext.resolve_manager(db, '张坤', '华夏基金', invoke=fail_if_called)
    assert cached['fromCache'] is True
    assert cached['resolved'] == '202'

    other = ext.resolve_manager(db, '张坤', '嘉实基金', invoke=lambda *a, **k: payload)
    assert other['resolved'] is None
    assert other['matchCount'] == 0
    assert db.query(ExternalIdMapping).count() == 1


def test_manager_resolve_zero_hit_is_not_cached(db):
    result = ext.resolve_manager(
        db,
        '查无此人',
        invoke=lambda *a, **k: {'matchCount': 0, 'candidates': []},
    )
    assert result['matchCount'] == 0
    assert result['resolved'] is None
    assert result['candidates'] == []
    assert '不得用相近姓名猜测' in result['note']
    assert db.query(ExternalIdMapping).count() == 0


def test_error_status_does_not_overwrite_ok_mapping(db):
    ext.upsert_external_id(
        db,
        platform='htbr',
        entity_type='manager',
        name='张坤',
        company='易方达基金',
        external_id='good',
        payload_json={'matchCount': 1},
    )
    ext.upsert_external_id(
        db,
        platform='htbr',
        entity_type='manager',
        name='张坤',
        company='易方达基金',
        external_id='bad',
        payload_json={'matchCount': 0},
        status='error',
    )
    row = db.query(ExternalIdMapping).one()
    assert row.external_id == 'good'
    assert row.status == 'ok'
    assert row.payload_json == {'matchCount': 1}


def test_platform_partition_keeps_ttfund_and_htbr_codes_separate(db):
    ext.upsert_external_id(
        db,
        platform='ttfund',
        entity_type='manager',
        name='张坤',
        company='',
        external_id='30189744',
    )
    ext.upsert_external_id(
        db,
        platform='htbr',
        entity_type='manager',
        name='张坤',
        company='易方达基金',
        external_id='101001615',
    )
    # 查华泰缓存只能看到华泰内码，天天经理 ID 不会被当成华泰命中
    assert ext.lookup_manager_cache(db, '张坤')['resolved'] == '101001615'
    rows = db.query(ExternalIdMapping).filter(ExternalIdMapping.platform == 'ttfund').all()
    assert [r.external_id for r in rows] == ['30189744']


# ---- 基金解析 ----


def _fund_resp(*codes):
    return {
        'matchCount': len(codes),
        'candidates': [
            {'innerCode': code, 'secuCode': '510300', 'gilCode': '510300.OF', 'matchedNames': ['沪深300ETF']}
            for code in codes
        ],
    }


def test_fund_resolve_caches_unique_inner_code(db):
    calls = []

    def fake_invoke(capability, params, *, user_id=None):
        calls.append((capability, params, user_id))
        return _fund_resp('16930')

    inner = ext.resolve_fund_inner_code(db, '510300', invoke=fake_invoke)
    assert inner == '16930'
    assert calls == [('htbr_fund_resolve', {'secuCode': '510300'}, None)]
    row = db.query(ExternalIdMapping).one()
    assert (row.platform, row.entity_type, row.name, row.company) == ('htbr', 'fund', '510300', '')
    assert row.external_id == '16930'
    assert row.source == 'resolve'

    def fail_if_called(*a, **k):
        raise AssertionError('缓存命中后不应再调上游')

    assert ext.resolve_fund_inner_code(db, '510300', invoke=fail_if_called) == '16930'


def test_fund_resolve_ambiguous_or_zero_does_not_guess(db):
    assert ext.resolve_fund_inner_code(db, '510300', invoke=lambda *a, **k: _fund_resp('1', '2')) is None
    assert ext.resolve_fund_inner_code(db, '510300', invoke=lambda *a, **k: _fund_resp()) is None
    assert db.query(ExternalIdMapping).count() == 0


def test_fund_resolve_seed_fallback_only_when_upstream_fails(db):
    def boom(*a, **k):
        raise RuntimeError('华泰柏瑞ETF调用失败（HTTP 400 PARAM_INVALID）')

    inner = ext.resolve_fund_inner_code(db, '510300', invoke=boom, fallback='16930')
    assert inner == '16930'
    row = db.query(ExternalIdMapping).one()
    assert row.source == 'seed'
    assert row.external_id == '16930'
