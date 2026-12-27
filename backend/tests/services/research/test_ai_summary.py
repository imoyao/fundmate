# -*- coding: utf-8 -*-
"""#4069 验收 3 / 反收藏夹隔离：结构化摘要、独立配额、BYOK fail-loud。"""

import json

import pytest
from cryptography.fernet import Fernet

from app.core.exceptions import SBException
from app.models.research_material import ResearchMaterial
from app.models.research_snapshot import ResearchSnapshot
from app.services.ai_recognizer import guards, llm_providers, llm_user_config
from app.services.research import ai_summary

STRUCTURED = {
    'gist': '2023 年持仓集中度较高，主要配置白酒板块',
    'key_data': ['前十大持仓占比 62%', '白酒占比 38%'],
    'caliber_stated': True,
    'anchors': ['前十大持仓占比 62%'],
}


def _material(db, **kwargs):
    row = ResearchMaterial(
        user_id=1,
        subject_key='manager:110011',
        source_type='text',
        title='2023 访谈',
        content='张坤 2023 年访谈原文，前十大持仓占比 62%，白酒占比 38%，统计口径为季报前十大。',
        ai_summary='',
        note='',
        fetch_status='ok',
        visibility='private',
        storage_backend='default',
        **kwargs,
    )
    db.add(row)
    db.commit()
    return row


def _fake_success(_content, _system, **kwargs):
    return json.dumps(STRUCTURED, ensure_ascii=False)


def test_structured_summary_writes_only_ai_summary(db, monkeypatch):
    """四要素齐备、带待核对标识，绝不产生判断快照。"""
    monkeypatch.setattr(guards, 'OCR_RATE_LIMIT_MAX', 1000)
    guards._RATE_LIMIT_BUCKETS.clear()
    row = _material(db)

    result = ai_summary.summarize_material(db, 1, row.id, call_llm_fn=_fake_success)
    assert result['ai_summary_label'] == 'AI 生成 · 待核对'
    for phrase in ('主旨：', '关键数据：', '口径是否写明：写明', '原文引用锚点：'):
        assert phrase in result['ai_summary']
    assert STRUCTURED['gist'] in result['ai_summary']
    assert STRUCTURED['anchors'][0] in result['ai_summary']

    db.refresh(row)
    assert row.ai_summary == result['ai_summary']
    assert row.note == ''
    assert db.query(ResearchSnapshot).count() == 0
    guards._RATE_LIMIT_BUCKETS.clear()


def test_summary_quota_is_independent_of_ocr(db, monkeypatch):
    """独立 feature 10 次/日：第 11 次显式超限，OCR 次数配额仍为 5。"""
    monkeypatch.setattr(guards, 'OCR_RATE_LIMIT_MAX', 100000)
    guards._RATE_LIMIT_BUCKETS.clear()
    row = _material(db)
    for _ in range(ai_summary.SUMMARY_DAILY_QUOTA):
        ai_summary.summarize_material(db, 1, row.id, call_llm_fn=_fake_success)
    assert guards.check_usage(1, 'research_summary')['used'] == 10
    assert guards.check_usage(1, 'ocr_import')['used'] == 0
    assert guards.check_usage(1, 'ocr_import')['quota'] == 5

    with pytest.raises(SBException, match='research_summary'):
        ai_summary.summarize_material(db, 1, row.id, call_llm_fn=_fake_success)
    guards._RATE_LIMIT_BUCKETS.clear()


def test_byok_failure_is_loud_refunds_quota_and_never_uses_system(db, monkeypatch):
    """BYOK 下失败显性报错、返还配额、系统模型调用次数为 0。"""
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )
    monkeypatch.setattr(guards, 'OCR_RATE_LIMIT_MAX', 100000)
    monkeypatch.setattr(guards, 'check_token_budget', lambda: pytest.fail('BYOK 不得触发系统预算'))
    guards._RATE_LIMIT_BUCKETS.clear()

    cfg = llm_user_config.create_config(
        db,
        1,
        {'name': 'Mine', 'base_url': 'https://api.example.com/v1', 'model_id': 'my-model', 'api_key': 'sk-user-1'},
    )
    db.commit()
    llm_user_config.save_selection(db, 1, {'kind': 'custom', 'config_id': cfg.id})
    db.commit()
    row = _material(db)

    route_calls = []
    ark = llm_providers.ark_spec('https://ark.example/chat', 'ark-key', 'ark-agent')

    def _fake_byok_fail(_content, _system, **kwargs):
        spec, _ = llm_providers.route(None, agent_default='ark-agent', ark=ark)
        assert spec.charge == 'user'
        route_calls.append('user')
        raise RuntimeError('BYOK upstream 401')

    with pytest.raises(RuntimeError, match='BYOK upstream 401'):
        ai_summary.summarize_material(db, 1, row.id, call_llm_fn=_fake_byok_fail)
    assert route_calls == ['user']
    assert guards.check_usage(1, 'research_summary')['used'] == 0
    db.refresh(row)
    assert row.ai_summary == ''
    assert db.query(ResearchSnapshot).count() == 0
    guards._RATE_LIMIT_BUCKETS.clear()
