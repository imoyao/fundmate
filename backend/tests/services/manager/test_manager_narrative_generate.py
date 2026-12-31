# -*- coding: utf-8 -*-
"""#4148 判据：LM 判断层真实生成、QC 降级、缓存键与配额/BYOK 边界。"""

import contextlib
import json

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import SBException
from app.models.manager_narrative_cache import ManagerNarrativeCache
from app.services.manager import manager_narrative
from app.services.manager import manager_narrative_generate as gen
from tests.services.test_manager_narrative import BUNDLE as _BASE_BUNDLE
from tests.services.test_manager_narrative import _payload as _base_payload

FINGERPRINT = 'a' * 64
MGR_CODE = 'abcdef123456'

BUNDLE = {**_BASE_BUNDLE, 'fact_fingerprint': FINGERPRINT}


def _payload(fingerprint=FINGERPRINT, prompt_version=None):
    payload = _base_payload()
    payload['fact_fingerprint'] = fingerprint
    payload['prompt_version'] = prompt_version or manager_narrative.PROMPT_VERSION
    return payload


@pytest.fixture
def wiring(monkeypatch, db_env):
    """隔离事实层、配额与 LLM 作用域；只让叙事缓存落真实测试库。"""
    user_engine, market_engine = db_env
    calls = {'facts': 0, 'consume': 0, 'refund': 0, 'llm': 0, 'scope': [], 'models': []}
    state = {'bundle': dict(BUNDLE)}

    def fake_facts(user_db, market_db, family_id, mgr_code, refresh=False, legs=None):
        calls['facts'] += 1
        return dict(state['bundle']) if mgr_code == MGR_CODE else None

    monkeypatch.setattr(gen.manager_deep_quota, 'build_with_quota', fake_facts)
    monkeypatch.setattr(gen, '_ensure_quota_row', lambda user_id: None)
    monkeypatch.setattr(
        gen.guards,
        'consume_usage',
        lambda user_id, feature: calls.__setitem__('consume', calls['consume'] + 1),
    )
    monkeypatch.setattr(
        gen.guards,
        'refund_usage',
        lambda user_id, feature: calls.__setitem__('refund', calls['refund'] + 1),
    )

    @contextlib.contextmanager
    def fake_scope(user_id, *, db=None, require_image=False, allow_text=False):
        calls['scope'].append({'allow_text': allow_text, 'require_image': require_image})
        yield object()

    monkeypatch.setattr(gen.llm_user_scope, 'user_llm_scope', fake_scope)
    return calls, state, user_engine, market_engine


def _run(wiring, *, call=None, audience='public', legs='default', refresh=False):
    calls, _, user_engine, market_engine = wiring
    with sessionmaker(bind=user_engine)() as user_db, sessionmaker(bind=market_engine)() as market_db:
        invoke = None
        if call is not None:

            def invoke(content, system_prompt, thinking='disabled', model=None):
                calls['llm'] += 1
                calls['models'].append(model)
                return call(content, system_prompt)

        return gen.generate_narrative(
            user_id=1,
            family_id=1,
            mgr_code=MGR_CODE,
            legs=legs,
            audience=audience,
            user_db=user_db,
            market_db=market_db,
            refresh=refresh,
            call_llm_fn=invoke,
        )


def _cache_count(wiring):
    _, _, _, market_engine = wiring
    with sessionmaker(bind=market_engine)() as market_db:
        return market_db.query(ManagerNarrativeCache).count()


def test_ok_generation_public_strips_products_and_caches(wiring):
    calls, _, _, _ = wiring

    def reply(content, system_prompt):
        assert manager_narrative.PROMPT_VERSION in system_prompt
        assert FINGERPRINT in content[0]['text']
        assert 'fact_fingerprint' not in json.loads(content[0]['text'])['fact_bundle']
        return json.dumps(_payload(), ensure_ascii=False)

    first = _run(wiring, call=reply)
    assert first['status'] == 'ok'
    assert first['cached'] is False
    assert first['narrative']['verdict']['manager_ability']['text'].startswith('任职以来')
    assert first['narrative']['representative_products'] is None  # public 裁剪
    assert first['narrative']['dimension_judgements'][0]['key'] == 'core_holding'
    assert first['narrative']['falsifiable_conditions'][0]['condition']
    assert calls['consume'] == 1
    assert calls['scope'] == [{'allow_text': True, 'require_image': False}]
    assert _cache_count(wiring) == 1

    second = _run(wiring, call=reply)
    assert second['status'] == 'ok' and second['cached'] is True
    assert calls['llm'] == 1  # 命中缓存：不再调用模型，也不重复扣叙事配额
    assert calls['consume'] == 1


def test_qc_failure_degrades_without_half_render_or_cache(wiring, monkeypatch):
    bad = _payload()
    bad['thesis']['text'] = '建议买入 005827，年化 α 99.9%。'

    def reply(content, system_prompt):
        return json.dumps(bad, ensure_ascii=False)

    result = _run(wiring, call=reply)
    assert result['status'] == 'degraded'
    assert result['narrative'] is None
    assert result['qc_violations']
    assert '更换 LLM 源' in result['message']
    assert _cache_count(wiring) == 0

    # 变异探针：放行 QC → 判据必须转红
    monkeypatch.setattr(
        gen.manager_narrative,
        'validate_narrative',
        lambda *a, **kw: type('Q', (), {'ok': True, 'violations': []})(),
    )
    leaked = _run(wiring, call=reply)
    assert leaked['status'] == 'ok' and leaked['narrative'] is not None
    assert '建议买入' in leaked['narrative']['thesis']['text']


def test_cache_key_isolated_from_fact_cache(wiring, monkeypatch):
    calls, state, _, _ = wiring

    def reply(content, system_prompt):
        return json.dumps(_payload(), ensure_ascii=False)

    assert _run(wiring, call=reply)['status'] == 'ok'
    assert calls['facts'] == 1

    # 改 prompt_version 只失效叙事缓存，不重算事实层、不重复扣事实额度
    bumped_version = f'{manager_narrative.PROMPT_VERSION}-next'
    monkeypatch.setattr(gen.manager_narrative, 'PROMPT_VERSION', bumped_version)
    payload = _payload(prompt_version=bumped_version)
    again = _run(wiring, call=lambda content, sp: json.dumps(payload, ensure_ascii=False))
    assert again['status'] == 'ok' and again['cached'] is False
    assert again['prompt_version'] == bumped_version
    assert calls['facts'] == 2  # 每轮只读一次事实层，叙事缓存 miss 不触发额外重算
    assert _cache_count(wiring) == 2

    # 事实指纹变化也失效叙事缓存
    state['bundle']['fact_fingerprint'] = 'b' * 64
    payload = _payload(fingerprint='b' * 64, prompt_version=bumped_version)
    newer = _run(wiring, call=lambda content, sp: json.dumps(payload, ensure_ascii=False))
    assert newer['status'] == 'ok' and newer['cached'] is False
    assert _cache_count(wiring) == 3


def test_byok_failure_refunds_and_private_audience_rejected(wiring):
    calls, _, _, _ = wiring

    def explode(content, system_prompt):
        raise RuntimeError('upstream down')

    with pytest.raises(RuntimeError, match='upstream down'):
        _run(wiring, call=explode)
    assert calls['consume'] == 1 and calls['refund'] == 1
    assert calls['llm'] == 1  # 发起了调用但上游失败，配额已退回

    before = calls['llm']
    with pytest.raises(SBException) as exc:
        _run(wiring, audience='private')
    assert exc.value.status_code == 403
    assert calls['llm'] == before  # 未开放档位不触发任何模型调用


# ── 报告专用模型档（2026-12-28 测试阶段）─────────────────────────────────
def test_system_report_call_uses_report_model(wiring, monkeypatch):
    """系统档（无 BYOK）→ 报告调用显式传报告专用档 ARK_MODEL_MANAGER_REPORT。"""
    calls, _, _, _ = wiring
    monkeypatch.setattr(gen, 'ARK_MODEL_MANAGER_REPORT', 'test-report-model')

    def reply(content, sp):
        return json.dumps(_payload(), ensure_ascii=False)

    assert _run(wiring, call=reply)['status'] == 'ok'
    assert calls['models'] == ['test-report-model']


def test_byok_override_wins_over_report_model(wiring, monkeypatch):
    """用户绑定了 BYOK / 免费档时传 None，让 route 走用户模型（不被专用档顶掉）。"""
    calls, _, _, _ = wiring
    monkeypatch.setattr(gen, 'ARK_MODEL_MANAGER_REPORT', 'test-report-model')
    monkeypatch.setattr(gen.llm_selection, 'active_provider', lambda: object())

    def reply(content, sp):
        return json.dumps(_payload(), ensure_ascii=False)

    assert _run(wiring, call=reply)['status'] == 'ok'
    assert calls['models'] == [None]


def test_hotset_invoke_without_user_scope_uses_report_model(monkeypatch):
    """热集离线预生成（无 user_id / 无 scope）同样走报告专用档，且带 thinking=disabled。"""
    seen = {}

    def fake_invoke(content, system_prompt, **kwargs):
        seen.update(kwargs)
        return json.dumps(_payload(), ensure_ascii=False)

    monkeypatch.setattr(gen, 'ARK_MODEL_MANAGER_REPORT', 'test-report-model')
    payload = gen.invoke_and_parse(
        dict(BUNDLE),
        fact_fingerprint=FINGERPRINT,
        legs='default',
        prompt_version=manager_narrative.PROMPT_VERSION,
        invoke=fake_invoke,
    )
    assert payload['fact_fingerprint'] == FINGERPRINT
    assert seen == {'thinking': 'disabled', 'model': 'test-report-model'}


@pytest.mark.parametrize('empty', [None, '', '   '])
def test_empty_upstream_response_is_not_qc_failure_and_refunds(wiring, empty):
    """上游 HTTP 200 但正文为空：不是模型输出违规，也不该白扣配额。"""
    calls, _, _, _ = wiring
    with pytest.raises(SBException) as exc:
        _run(wiring, call=lambda content, sp: empty)
    assert exc.value.status_code == 503
    assert '未返回正文' in exc.value.message
    assert '质量核对' not in exc.value.message
    assert calls['consume'] == 1 and calls['refund'] == 1
    assert _cache_count(wiring) == 0


def test_qc_revision_repairs_once_and_charges_single_quota(wiring):
    """QC 带理由修订成功即写缓存，配额仍按一次任务计，第二轮确实收到违规理由。"""
    calls, _, _, market_engine = wiring
    bad = _payload()
    bad['thesis']['text'] = '建议加仓，年化 α 99.88%。'
    bad = json.dumps(bad, ensure_ascii=False)
    ok = json.dumps(_payload(), ensure_ascii=False)
    seen = []

    def reply(content, system_prompt):
        seen.append(content[0]['text'])
        return bad if len(seen) == 1 else ok

    result = _run(wiring, call=reply)
    assert result['status'] == 'ok'
    assert result['cached'] is False
    assert calls['llm'] == 2
    assert '违规理由' in seen[1] and '加仓' in seen[1]
    assert calls['consume'] == 1
    assert _cache_count(wiring) == 1
