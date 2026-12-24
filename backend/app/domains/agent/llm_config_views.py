# -*- coding: utf-8 -*-
"""AI 模型设置端点：模型目录 / 每轮选择 / BYOK 自定义配置 / 探查测试.

路由（均在 /api/agent 下，尾斜杠）：
  GET  /api/agent/models/              模型目录（系统默认 + OpenRouter 免费 + 我的自定义 + 当前选择 + 免费额度）
  PUT  /api/agent/model-selection/     校验并保存本轮模型选择（system / openrouter_free / custom）
  GET/POST /api/agent/llm-configs/     自定义配置列表 / 新建
  PUT/DELETE /api/agent/llm-configs/<id>/  更新 / 删除
  POST /api/agent/llm-configs/probe/   用厂商 /models 探查可填模型 ID
  POST /api/agent/llm-configs/test/    最小对话请求验证 Base URL / 模型 / Key

所有响应只回 Key 末 4 位掩码；不落日志、不回显明文（加密与 SSRF 校验在服务层）。
"""

from apiflask import APIBlueprint
from flask import g, jsonify
from loguru import logger

from app.core import database
from app.core.exceptions import SBException
from app.core.validation import parse_body
from app.domains.agent.llm_schemas import (
    AgentModelSelectionRequest,
    LlmConfigCreateRequest,
    LlmConfigUpdateRequest,
    LlmProbeRequest,
    LlmTestRequest,
)
from app.services.ai_recognizer import llm_credentials, llm_free_quota, llm_openrouter, llm_user_config

llm_config_bp = APIBlueprint('agent_llm_config', __name__, url_prefix='/api/agent')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=1005, message='未授权，请先登录', status_code=401)
    return user.id


@llm_config_bp.get('/models/', strict_slashes=False)
def agent_models_catalog():
    """一次取齐「AI 模型」设置页与输入区选择器需要的数据。"""
    user_id = _current_user_id()
    with database.user_session() as db:
        selection_error = None
        try:
            selection = llm_user_config.resolve_selection(db, user_id)
            selection_data = llm_user_config.selection_to_dict(selection)
        except SBException as exc:
            selection_error = exc.message
            selection_data = llm_user_config.load_selection_raw(db, user_id) or {'kind': 'system'}
        configs = llm_user_config.list_configs(db, user_id)
    catalog = llm_openrouter.free_models()
    payload = {
        'selection': selection_data,
        'selection_error': selection_error,
        'system': {'kind': 'system', 'label': '系统默认'},
        'free': {
            'configured': bool(llm_openrouter.api_key()),
            'models': catalog['models'],
            'updated_at': catalog['updated_at'],
            'stale': catalog['stale'],
            'available': catalog['available'],
        },
        'custom': configs,
        'free_quota': llm_free_quota.free_quota_status(user_id),
    }
    return jsonify({'data': payload, 'message': 'ok'})


@llm_config_bp.put('/model-selection/', strict_slashes=False)
def agent_model_selection_set():
    """校验并保存模型选择（无效选择不写库，下一轮不会静默回落系统 Key）。"""
    user_id = _current_user_id()
    payload = parse_body(AgentModelSelectionRequest)
    data = payload.model_dump()
    with database.user_session() as db:
        selection = llm_user_config.save_selection(db, user_id, data)
        db.commit()
        out = llm_user_config.selection_to_dict(selection)
    return jsonify({'data': out, 'message': 'ok'})


@llm_config_bp.get('/llm-configs/', strict_slashes=False)
def llm_config_list():
    user_id = _current_user_id()
    with database.user_session() as db:
        items = llm_user_config.list_configs(db, user_id)
    return jsonify({'data': items, 'message': 'ok'})


@llm_config_bp.post('/llm-configs/', strict_slashes=False)
def llm_config_create():
    user_id = _current_user_id()
    payload = parse_body(LlmConfigCreateRequest)
    data = payload.model_dump()
    with database.user_session() as db:
        row = llm_user_config.create_config(db, user_id, data)
        db.commit()
        out = llm_user_config.config_to_dict(row, llm_credentials.mask_key(data['api_key']))
    logger.info('[llm.config] created user={} config_id={} model={}', user_id, out['id'], out['model_id'])
    return jsonify({'data': out, 'message': 'ok'})


@llm_config_bp.put('/llm-configs/<int:config_id>/', strict_slashes=False)
def llm_config_update(config_id: int):
    user_id = _current_user_id()
    payload = parse_body(LlmConfigUpdateRequest)
    data = payload.model_dump(exclude_none=True)
    with database.user_session() as db:
        row = llm_user_config.update_config(db, user_id, config_id, data)
        db.commit()
        hint = llm_credentials.mask_key(data.get('api_key')) if data.get('api_key') else ''
        out = llm_user_config.config_to_dict(row, hint)
    return jsonify({'data': out, 'message': 'ok'})


@llm_config_bp.delete('/llm-configs/<int:config_id>/', strict_slashes=False)
def llm_config_delete(config_id: int):
    user_id = _current_user_id()
    with database.user_session() as db:
        llm_user_config.delete_config(db, user_id, config_id)
        db.commit()
    return jsonify({'data': {'config_id': config_id, 'deleted': True}, 'message': 'ok'})


@llm_config_bp.post('/llm-configs/probe/', strict_slashes=False)
def llm_config_probe():
    """探查厂商 /models 清单；可用已保存配置的 Key（config_id），也可直接给 Key。"""
    user_id = _current_user_id()
    payload = parse_body(LlmProbeRequest)
    with database.user_session() as db:
        base, _model, key = llm_user_config.resolve_test_target(
            db, user_id, payload.base_url, None, payload.api_key, payload.config_id
        )
    models = llm_user_config.probe_vendor_models(base, key)
    return jsonify({'data': {'models': models, 'count': len(models)}, 'message': 'ok'})


@llm_config_bp.post('/llm-configs/test/', strict_slashes=False)
def llm_config_test():
    """最小对话测试：Base URL / 模型 ID / Key 三者可用才返回 ok。"""
    user_id = _current_user_id()
    payload = parse_body(LlmTestRequest)
    with database.user_session() as db:
        base, model, key = llm_user_config.resolve_test_target(
            db, user_id, payload.base_url, payload.model_id, payload.api_key, payload.config_id
        )
    result = llm_user_config.test_vendor_connection(base, model, key)
    return jsonify({'data': result, 'message': 'ok'})
