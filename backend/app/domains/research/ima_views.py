# -*- coding: utf-8 -*-
"""IMA 授权连接与白名单读取/镜像 API（#4133，设计稿 §9.12）。

- ``GET/POST/DELETE /api/research/ima/connection/``：用户独立静态令牌连接；
- ``GET /api/research/ima/knowledge-bases/``：列账号下可选知识库（仅元数据）；
- ``PUT/DELETE /api/research/ima/target/``：用户自选 / 更换 / 移除目标知识库；
- ``GET /api/research/ima/knowledge/``：只列用户目标库内容；
- ``POST /api/research/ima/import/``：从用户目标库取原文落 ``research_material``；
- ``POST /api/research/ima/mirror/``：显式 opt-in 后仅把原始 URL 单向镜像到 IMA。
"""

from apiflask import APIBlueprint
from flask import g, jsonify, request

from app.core.database import get_db
from app.core.exceptions import ErrorCode, SBException
from app.services.research import ima_bridge, ima_client

ima_bp = APIBlueprint('ima', __name__, url_prefix='/api/research/ima')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=1005, message='未授权，请先登录', status_code=401)
    return user.id


def _call(fn):
    """把适配层异常统一转成不带凭证明文的错误信封。"""
    try:
        return fn()
    except ima_client.ImaError as exc:
        raise SBException(
            code=ErrorCode.INVALID_PARAMS.value[0],
            message=exc.message,
            status_code=exc.status_code,
        ) from exc


@ima_bp.get('/connection/')
def ima_connection_status():
    return jsonify({'data': _call(lambda: ima_bridge.connection_status(_current_user_id())), 'message': 'ok'})


@ima_bp.post('/connection/')
def ima_connect():
    payload = request.get_json(silent=True) or {}
    data = _call(
        lambda: ima_bridge.save_connection(
            _current_user_id(), str(payload.get('client_id') or ''), str(payload.get('api_key') or '')
        )
    )
    return jsonify({'data': data, 'message': 'ok'})


@ima_bp.delete('/connection/')
def ima_disconnect():
    return jsonify({'data': _call(lambda: ima_bridge.disconnect(_current_user_id())), 'message': 'ok'})


@ima_bp.get('/knowledge-bases/')
def ima_list_knowledge_bases():
    return jsonify(
        {'data': _call(lambda: ima_bridge.list_account_knowledge_bases(_current_user_id())), 'message': 'ok'}
    )


@ima_bp.put('/target/')
def ima_select_target():
    payload = request.get_json(silent=True) or {}
    return jsonify(
        {
            'data': _call(
                lambda: ima_bridge.select_target_kb(_current_user_id(), str(payload.get('knowledge_base_id') or ''))
            ),
            'message': 'ok',
        }
    )


@ima_bp.delete('/target/')
def ima_clear_target():
    return jsonify({'data': _call(lambda: ima_bridge.clear_target_kb(_current_user_id())), 'message': 'ok'})


@ima_bp.get('/knowledge/')
def ima_list_knowledge():
    data = _call(
        lambda: ima_bridge.list_knowledge(_current_user_id(), str(request.args.get('knowledge_base_id') or ''))
    )
    return jsonify({'data': data, 'message': 'ok'})


@ima_bp.post('/import/')
def ima_import_material():
    payload = request.get_json(silent=True) or {}
    with get_db() as db:
        data = _call(
            lambda: ima_bridge.import_media(
                db,
                _current_user_id(),
                media_id=str(payload.get('media_id') or ''),
                knowledge_base_id=str(payload.get('knowledge_base_id') or ''),
                subject_key=str(payload.get('subject_key') or ''),
                title=str(payload.get('title') or ''),
                visibility=str(payload.get('visibility') or 'private'),
                storage_backend=str(payload.get('storage_backend') or 'default'),
            )
        )
    return jsonify({'data': data, 'message': 'ok'})


@ima_bp.post('/mirror/')
def ima_mirror_material():
    payload = request.get_json(silent=True) or {}
    with get_db() as db:
        data = _call(
            lambda: ima_bridge.mirror_material(
                db,
                _current_user_id(),
                material_id=int(payload.get('material_id') or 0),
                knowledge_base_id=str(payload.get('knowledge_base_id') or ''),
                sync_opt_in=bool(payload.get('sync_opt_in')),
            )
        )
    return jsonify({'data': data, 'message': 'ok'})
