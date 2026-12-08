# -*- coding: utf-8 -*-
"""MCP 应用市场目录 API（只读）。

单独蓝图而不是塞进 ``domains/mcp/views.py``：那边是连接编排（写凭据 / OAuth
回调），这边是服务级元数据展示，两者职责不同；独立文件也不会推高存量视图
的体量基线。所有数据来自 ``services/mcp/provider_catalog``，视图只组信封。
"""

from apiflask import APIBlueprint
from flask import jsonify

from app.services.mcp.provider_catalog import list_provider_catalog

mcp_catalog_bp = APIBlueprint('mcp-catalog', __name__, url_prefix='/api/mcp')


@mcp_catalog_bp.get('/providers/')
def list_providers():
    """上架服务 + 能力分组 + 动作清单（含可用认证方式与采样标记）。"""
    return jsonify({'data': list_provider_catalog(), 'message': 'ok'})
