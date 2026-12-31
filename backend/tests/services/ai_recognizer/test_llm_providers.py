# -*- coding: utf-8 -*-
# File : test_llm_providers.py
"""``llm_providers`` 回归网：路由、能力矩阵、错误归类三条判据。

设计约束（能力矩阵 2026-12-18 按官方文档校准）：
- DeepSeek 旧别名 ``deepseek-chat`` 静默忽略 thinking，现用 ``deepseek-flash`` 支持；
  该模型缺省开思考 ⇒ 未带参数时必须显式补 disabled，保证默认关；
- OCR 档要图片输入，DeepSeek 不支持 ⇒ OCR/显式模型永远 ARK；
- 配置了 deepseek 却缺 key 必须 fail-loud——静默回落到已知 429 停摆的 ARK 是藏故障。
"""

import pytest

from app.core.exceptions import SBException
from app.services.ai_recognizer import llm_providers as prov


def _ark(key='ark-key'):
    return prov.ark_spec('https://ark.example/chat', key, 'ark-default-model')


# ── 路由 ──


def test_ocr_and_explicit_model_stay_on_ark(monkeypatch):
    """图片硬约束：model=None（OCR 档）与显式模型（如 vision 档）都不得被路由走。"""
    monkeypatch.setenv('AGENT_LLM_PROVIDER', 'deepseek')
    monkeypatch.setenv('DEEPSEEK_CHAT_API_KEY', 'sk-ds')

    spec, used = prov.route(None, agent_default='glm-5-2', ark=_ark())
    assert spec.name == 'ark' and used == 'ark-default-model'

    spec, used = prov.route('doubao-vision-x', agent_default='glm-5-2', ark=_ark())
    assert spec.name == 'ark' and used == 'doubao-vision-x'


def test_agent_routes_to_deepseek_when_configured(monkeypatch):
    monkeypatch.setenv('AGENT_LLM_PROVIDER', 'deepseek')
    monkeypatch.setenv('DEEPSEEK_CHAT_API_KEY', 'sk-ds')

    spec, used = prov.route('glm-5-2', agent_default='glm-5-2', ark=_ark())

    assert spec.name == 'deepseek'
    assert spec.endpoint == prov.DEEPSEEK_ENDPOINT
    assert used == 'deepseek-flash'
    assert spec.strip_thinking is False and spec.supports_image is False


def test_default_provider_is_ark(monkeypatch):
    """不设 AGENT_LLM_PROVIDER = 现网行为零变化（含模型名原样直传）。"""
    monkeypatch.delenv('AGENT_LLM_PROVIDER', raising=False)

    spec, used = prov.route('glm-5-2', agent_default='glm-5-2', ark=_ark('k2'))
    assert spec.name == 'ark' and used == 'glm-5-2' and spec.api_key == 'k2'


def test_deepseek_without_key_fails_loud(monkeypatch):
    """配置了 deepseek 却缺 key：抛错，而不是静默回落到已知停摆的 ARK。"""
    monkeypatch.setenv('AGENT_LLM_PROVIDER', 'deepseek')
    monkeypatch.delenv('DEEPSEEK_CHAT_API_KEY', raising=False)

    with pytest.raises(SBException) as e:
        prov.route('glm-5-2', agent_default='glm-5-2', ark=_ark())
    assert 'DEEPSEEK_CHAT_API_KEY' in str(e.value.message)


def test_ark_without_key_keeps_legacy_message(monkeypatch):
    """既有测试 / 报警都钉着这句话术：key 缺失的文案必须逐字不变。"""
    monkeypatch.delenv('AGENT_LLM_PROVIDER', raising=False)

    with pytest.raises(SBException) as e:
        prov.route(None, agent_default='glm-5-2', ark=_ark(key=''))
    assert e.value.message == '服务端未配置 ARK_API_KEY，AI 识别功能暂不可用'


# ── 能力矩阵 ──


def test_adapt_payload_keeps_explicit_thinking_and_pins_deepseek_default_off():
    deepseek = prov.deepseek_spec('sk-ds')
    ark = prov.ark_spec('https://ark.example/chat', 'k', 'm')

    enabled = {'model': 'deepseek-flash', 'thinking': {'type': 'enabled'}}
    prov.adapt_payload(enabled, deepseek)
    assert enabled['thinking'] == {'type': 'enabled'}, '用户点开深度思考必须真的下发'

    absent = {'model': 'deepseek-flash'}
    prov.adapt_payload(absent, deepseek)
    assert absent['thinking'] == {'type': 'disabled'}, '上游缺省开思考，不显式补关会反转默认'

    payload_ark = {'model': 'm', 'thinking': {'type': 'disabled'}}
    prov.adapt_payload(payload_ark, ark)
    assert payload_ark['thinking'] == {'type': 'disabled'}


def test_adapt_payload_sets_ark_max_tokens_for_long_json(monkeypatch):
    ark = prov.ark_spec('https://ark.example/chat', 'k', 'm')
    monkeypatch.delenv('ARK_MAX_TOKENS', raising=False)
    payload = {'model': 'm'}
    prov.adapt_payload(payload, ark)
    assert payload['max_tokens'] >= 8192, '长 JSON 输出不能落在上游默认 4096 上限被截断'

    monkeypatch.setenv('ARK_MAX_TOKENS', '0')
    disabled = {'model': 'm'}
    prov.adapt_payload(disabled, ark)
    assert 'max_tokens' not in disabled


# ── 错误归类 ──


def test_classify_error_maps_status_codes():
    assert prov.classify_error(401, 'authentication_error: key 的后 4 位 0000') == 'auth'
    assert prov.classify_error(402, 'Insufficient Balance') == 'balance'
    assert prov.classify_error(429, 'rate limited') == 'quota'
    assert prov.classify_error(400, 'invalid_request_error: model not found') == 'bad_request'
    assert prov.classify_error(503, 'overloaded') == 'server'
    assert prov.classify_error(403, 'forbidden') == 'other'


def test_every_kind_has_user_message():
    """归类键与话术表必须集合相等——新增归类漏话术 = 用户看到英文原文。"""
    for kind in {'auth', 'balance', 'quota', 'bad_request', 'server', 'other'}:
        assert prov.USER_MESSAGES.get(kind), f'归类 {kind} 缺用户话术'
