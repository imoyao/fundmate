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

FINGERPRINT = 'a' * 64
MGR_CODE = 'abcdef123456'

BUNDLE = {
    'mgr_code': MGR_CODE,
    'legs': {'key': 'default', 'label': '默认因子腿', 'style_label': '成长', 'size_label': '小盘'},
    'window': {'start': '2022-11-01', 'end': '2026-12-22', 'years': 4},
    'subject': {'fund_code': '005827', 'fund_name': '测试基金'},
    'conclusion': {
        'tier': 'watch',
        'summary': '值得跟踪：4 条判据满足 3 条',
        'rules': [
            {
                'key': 'alpha_significance',
                'observed': 'α 年化 12.34%，t = 2.56',
                'passed': True,
                'criterion': 't ≥ 2.0',
            }
        ],
    },
    'attribution': {'alpha_annual': 12.34, 'alpha_t': 2.56, 'ratio': 0.1234},
    'drawdown': {'max_drawdown': -21.5},
    'review_conditions': {
        'downgrade': {'signals': [{'key': 'underperform', 'criterion': '连续两季跑输基准 5%'}]},
    },
    'manager_funds': {
        'active_codes': ['005827', '008261'],
        'known_codes': ['005827', '008261', '000001'],
        'classic_codes': ['005827'],
    },
    'fact_fingerprint': FINGERPRINT,
}


def _payload(fingerprint=FINGERPRINT, prompt_version=None):
    return {
        'contract_version': 'v1',
        'prompt_version': prompt_version or manager_narrative.PROMPT_VERSION,
        'mgr_code': MGR_CODE,
        'legs': 'default',
        'fact_fingerprint': fingerprint,
        'summary': {
            'text': '任职以来年化 α 12.34%，统计显著（t = 2.56），最大回撤 -21.5%。',
            'fact_refs': ['attribution.alpha_annual', 'attribution.alpha_t', 'drawdown.max_drawdown'],
        },
        'sections': [
            {
                'id': 'verdict',
                'text': '确定性结论为「值得跟踪」，核心依据是 α 显著。',
                'fact_refs': ['conclusion.tier', 'conclusion.rules.0.observed'],
            }
        ],
        'positioning': [
            {
                'key': 'offense',
                'label': '进攻仓',
                'fit_for': '能承受较大回撤的长期资金',
                'not_fit_for': '需要稳健底仓体验的人',
                'fact_refs': ['drawdown.max_drawdown', 'legs.label'],
            }
        ],
        'falsifiable_conditions': [
            {
                'key': 'underperform_two_quarters',
                'condition': '连续两季跑输基准 5%',
                'invalidates': '「超额来自风格轮动」判断作废，需要重看',
                'fact_refs': ['review_conditions.downgrade.signals.0.criterion'],
            }
        ],
        'representative_products': {
            'by_direction': [
                {
                    'direction': 'offense',
                    'primary': {
                        'fund_code': '005827',
                        'reason': '经理任职最久的在管产品',
                        'fact_refs': ['subject.fund_code'],
                    },
                    'backup': {'fund_code': '008261', 'reason': '同方向备选', 'fact_refs': ['subject.fund_code']},
                }
            ],
            'excluded': [],
        },
        'caveats': ['不构成投资建议'],
    }


@pytest.fixture
def wiring(monkeypatch, db_env):
    """隔离事实层、配额与 LLM 作用域；只让叙事缓存落真实测试库。"""
    user_engine, market_engine = db_env
    calls = {'facts': 0, 'consume': 0, 'refund': 0, 'llm': 0, 'scope': []}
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

            def invoke(content, system_prompt, thinking='disabled'):
                calls['llm'] += 1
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
    assert first['narrative']['summary']['text'].startswith('任职以来')
    assert first['narrative']['representative_products'] is None  # public 裁剪
    assert first['narrative']['positioning'][0]['key'] == 'offense'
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
    bad['summary']['text'] = '建议买入 005827，年化 α 99.9%。'

    def reply(content, system_prompt):
        return json.dumps(bad, ensure_ascii=False)

    result = _run(wiring, call=reply)
    assert result['status'] == 'degraded'
    assert result['narrative'] is None
    assert result['qc_violations']
    assert _cache_count(wiring) == 0

    # 变异探针：放行 QC → 判据必须转红
    monkeypatch.setattr(
        gen.manager_narrative,
        'validate_narrative',
        lambda *a, **kw: type('Q', (), {'ok': True, 'violations': []})(),
    )
    leaked = _run(wiring, call=reply)
    assert leaked['status'] == 'ok' and leaked['narrative'] is not None
    assert '建议买入' in leaked['narrative']['summary']['text']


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
