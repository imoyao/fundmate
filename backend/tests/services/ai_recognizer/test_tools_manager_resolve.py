# -*- coding: utf-8 -*-
"""华泰经理解析工具（htbr_manager_resolve）判据（2026-12-19）。

事故闭环：模型不再猜 personalCode——先按姓名调本工具拿华泰内码（缓存优先），
再续调 htbr_manager_image / viewpoint。未经身份不得回退系统 Key。
"""

import json

from app.services.ai_recognizer import capability_catalog as cc
from app.services.ai_recognizer import tools
from app.services.ai_recognizer.tool_visibility import ToolVisibility, visibility_of
from app.services.ai_recognizer.tools import ToolExecutor


def _unique_payload():
    return {
        'matchCount': 1,
        'candidates': [
            {
                'personalCode': '101001615',
                'chineseName': '张坤',
                'companyAbbrName': '易方达基金',
                'gender': '男',
                'education': '硕士',
                'experienceTime': 12,
            }
        ],
    }


def test_manager_resolve_is_public_and_requires_manager_name():
    assert visibility_of('htbr_manager_resolve') is ToolVisibility.PUBLIC
    registered = {m['name']: m for m in tools.TOOLS_METADATA}
    meta = registered['htbr_manager_resolve']
    assert meta['parameters']['required'] == ['managerName']
    assert 'managerName' in meta['parameters']['properties']

    caps = {c['key']: c for c in cc.build_capability_catalog()}
    cap = caps['htbr_manager_resolve']
    assert cap['requires_connection'] == 'htbr'
    assert cap['group'] == cc.GROUP_EXTERNAL
    assert cap['arg_mode'] == 'inline'
    assert cap['connected'] is False


def test_manager_resolve_resolves_and_reuses_cache(db, monkeypatch):
    import app.services.etf_connectors.service as svc

    calls = []

    def fake(capability, params, *, user_id=None, scope=None):
        calls.append((capability, params, user_id))
        return _unique_payload()

    monkeypatch.setattr(svc, 'invoke_etf', fake)

    first = ToolExecutor.run('htbr_manager_resolve', {'managerName': '张坤'}, server_ctx={'user_id': 7})
    assert first['status'] == 'success', first
    payload = json.loads(first['data'])
    assert payload['resolved'] == '101001615'
    assert payload['resolvedPersonalCodes'] == ['101001615']
    assert payload['fromCache'] is False
    assert calls == [('htbr_manager_resolve', {'managerName': '张坤'}, '7')]

    second = ToolExecutor.run('htbr_manager_resolve', {'managerName': '张坤'}, server_ctx={'user_id': 7})
    assert second['status'] == 'success', second
    cached = json.loads(second['data'])
    assert cached['fromCache'] is True
    assert cached['resolved'] == '101001615'
    assert len(calls) == 1


def test_manager_resolve_duplicate_returns_candidates_without_picking(db, monkeypatch):
    import app.services.etf_connectors.service as svc

    def fake(capability, params, *, user_id=None, scope=None):
        return {
            'matchCount': 2,
            'candidates': [
                {'personalCode': '101', 'chineseName': '张坤', 'companyAbbrName': '易方达基金'},
                {'personalCode': '202', 'chineseName': '张坤', 'companyAbbrName': '华夏基金'},
            ],
        }

    monkeypatch.setattr(svc, 'invoke_etf', fake)
    out = ToolExecutor.run('htbr_manager_resolve', {'managerName': '张坤'}, server_ctx={'user_id': 7})
    assert out['status'] == 'success', out
    payload = json.loads(out['data'])
    assert payload['resolved'] is None
    assert payload['matchCount'] == 2
    assert len(payload['candidates']) == 2
    assert '不要自动挑' in payload['note']


def test_manager_resolve_missing_name_is_param_error():
    out = ToolExecutor.run('htbr_manager_resolve', {}, server_ctx={'user_id': 7})
    assert out['status'] == 'error'
    assert 'managerName' in out['msg']


def test_manager_resolve_without_user_never_calls_upstream(db, monkeypatch):
    import app.services.etf_connectors.service as svc

    def fail_if_called(*a, **k):
        raise AssertionError('无 user_id 时不应触达上游')

    monkeypatch.setattr(svc, 'invoke_etf', fail_if_called)
    out = ToolExecutor.run('htbr_manager_resolve', {'managerName': '张坤'}, server_ctx={})
    assert out['status'] == 'error'


def test_manager_resolve_missing_credential_returns_named_guidance(db, monkeypatch):
    import app.services.etf_connectors.service as svc
    from app.services.mcp.errors import McpUserTokenMissing

    def missing(*a, **k):
        raise McpUserTokenMissing('用户尚未连接华泰柏瑞', provider='htbr')

    monkeypatch.setattr(svc, 'invoke_etf', missing)
    out = ToolExecutor.run('htbr_manager_resolve', {'managerName': '张坤'}, server_ctx={'user_id': 7})
    assert out['status'] == 'success', out
    payload = json.loads(out['data'])
    assert payload['success'] is False
    assert '华泰柏瑞ETF' in payload['guidance']
