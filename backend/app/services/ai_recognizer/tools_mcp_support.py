# -*- coding: utf-8 -*-
"""MCP 工具桥的**用户 Token 记账**配套（2026-12-18，源 issue #1679）。

三个小函数，读者都只有 ``tools_mcp`` 一处；单独成文件是因为 ``tools_mcp.py`` 是体量
守卫冻结的存量文件（只减不增）。

- :func:`credential_possible` —— 该 provider 是否**有可能**拿到凭据（平台已配 或
  用户可自己连）。工具面是进程级共享缓存（不按用户），故这里只能判「可不可能」：
  用户可连接的服务即使平台没配也要上工具面（用户连了就能用），取不到时由执行器
  给出可照做的引导。
- :func:`user_guidance` —— 用户没连 / 授权失效时给模型的引导（**成功信封**，与
  ``tools_connector`` 同款口径）：用户要的是「去哪连」，不是「分析失败」。
- :func:`internal_ctx_keys` —— 服务端上下文内部键（``user_id`` / ``visible_ledger_ids``），
  它们**不进上游入参**（模型也伪造不了，由 ``apply_server_context`` 权威注入）。
"""

import json
from typing import Any, Dict

from app.services.mcp.credentials import is_configured
from app.services.mcp.token_policy import card_name, is_user_connectable


def credential_possible(provider: str) -> bool:
    """该 provider 是否有可能拿到凭据（平台已配 或 用户可自己连）。"""
    return is_configured(provider) or is_user_connectable(provider)


def user_guidance(provider: str) -> str:
    """用户没连 / 授权失效时的引导文案（成功信封，叙事轮转述给用户）。"""
    name = card_name(provider)
    return json.dumps(
        {
            'success': False,
            'guidance': f'这项能力需要先连接你自己的{name}账号（使用你自己的额度），请到「数据连接」页连接后再问一次。',
        },
        ensure_ascii=False,
    )


def internal_ctx_keys() -> frozenset:
    """服务端上下文内部键（局部取 ``tools`` 模块，避免 import 环）。"""
    from app.services.ai_recognizer.tools import _INTERNAL_CTX_KEYS

    return frozenset(_INTERNAL_CTX_KEYS)


def strip_internal_ctx(merged: Dict[str, Any]) -> Dict[str, Any]:
    """剔除服务端上下文内部键后的上游入参（内部键不是上游参数）。"""
    internal = internal_ctx_keys()
    return {k: v for k, v in merged.items() if k not in internal}


__all__ = ['credential_possible', 'internal_ctx_keys', 'strip_internal_ctx', 'user_guidance']
