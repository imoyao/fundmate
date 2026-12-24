# -*- coding: utf-8 -*-
"""扫码登录类连接器 API（cli_login）：发起 / 轮询 / 回调应答。

与 ``services/mcp/views.py`` 的 OAuth 编排分工：这里只处理「设备密钥 + 上游会话
二维码 + 轮询换 token」，凭据加密与归属校验都在连接器服务层。
"""

import os

from apiflask import APIBlueprint
from flask import abort, g, jsonify, request

from app.services.connectors import (
    ConnectorAuthError,
    ConnectorError,
    LoginSessionNotFound,
    get_connector,
    is_connector,
)
from app.services.mcp.errors import McpAuthError, McpUserTokenMissing

mcp_connector_bp = APIBlueprint('mcp-connector', __name__, url_prefix='/api/mcp')

_CALLBACK_PATH = '/api/mcp/connectors/cli-callback/'


def _user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        abort(401, description='未登录')
    return user.id


def _require_connector(provider: str):
    if not is_connector(provider):
        abort(422, description='不支持的服务')
    connector = get_connector(provider)
    if connector.auth_kind != 'cli_login':
        abort(422, description='该服务不支持扫码登录')
    return connector


def _callback_url() -> str:
    override = (os.getenv('CONNECTOR_CLI_CALLBACK_URL') or '').strip()
    if override:
        return override
    return request.host_url.rstrip('/') + _CALLBACK_PATH


@mcp_connector_bp.post('/connections/<provider>/cli-login/')
def start_cli_login(provider: str):
    """发起扫码登录：返回二维码 URL / 会话 ID / 过期时间（不含设备私钥）。"""
    connector = _require_connector(provider)
    try:
        data = connector.start_login(_user_id(), callback_url=_callback_url())
    except ConnectorError as exc:
        abort(400, description=exc.user_message)
    return jsonify({'data': data, 'message': 'ok'})


@mcp_connector_bp.get('/connections/<provider>/cli-login/<session_id>/')
def poll_cli_login(provider: str, session_id: str):
    """轮询扫码状态；批准后服务端换 token 并落加密凭据。"""
    connector = _require_connector(provider)
    try:
        data = connector.poll_login(_user_id(), session_id)
    except LoginSessionNotFound as exc:
        abort(404, description=exc.user_message)
    except ConnectorAuthError as exc:
        abort(400, description=exc.user_message)
    except ConnectorError as exc:
        abort(400, description=exc.user_message)
    return jsonify({'data': data, 'message': 'ok'})


@mcp_connector_bp.route('/connectors/cli-callback/', methods=['POST', 'OPTIONS'])
def cli_login_callback():
    """扫码确认页的跨域回调应答（免登录，只回执不落任何数据）。

    真正取 token 靠服务端轮询 ``session/detail`` + 设备签名换 token，回调只负责
    让上游授权页的 ``fetch`` 成功结束（失败会显示本地回调不可达并阻断确认）。
    """
    response = jsonify({'ok': True}) if request.method == 'POST' else jsonify({})
    if request.method == 'OPTIONS':
        response.status_code = 204
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    response.headers['Access-Control-Allow-Private-Network'] = 'true'
    return response


def connector_verify(provider: str, user_id: int):
    """供 ``views.verify_connection`` 分派的连接器校验（返回 None 表示不是连接器）。"""
    if not is_connector(provider):
        return None
    try:
        return get_connector(provider).verify(user_id)
    except McpUserTokenMissing as exc:
        abort(422, description=exc.user_message)
    except (ConnectorAuthError, McpAuthError) as exc:
        abort(400, description=getattr(exc, 'user_message', str(exc)))
    except ConnectorError as exc:
        abort(502, description=exc.user_message)
