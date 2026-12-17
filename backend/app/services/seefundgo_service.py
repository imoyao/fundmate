# -*- coding: utf-8 -*-
"""见基行事（seefundgo）MCP **代码直调** service（2026-12-17）。

与 ``ai_recognizer.tools_mcp`` 的分工
--------------------------------------
那条是 **LLM 工具面**：上游 tools/list 采样进目录 → 白名单 → 模型按签名选工具，
服务于「用户用自然语言问 Agent」。本模块是 **固定入口直调**：代码里写死能力→工具
映射，不经 LLM，服务于详情页「问 Agent」按钮、定时体检等确定性场景——省 token、
输出可控、便于按能力名缓存。两者共用同一个 provider 与传输层，不重复握手实现。

为什么单独做缓存层（而不是依赖 transport 的会话缓存）
--------------------------------------------------------
会话缓存只省握手，不省积分。见基行事按「成功调用 1 次扣 1 分」计费，故结果缓存
才是省钱关键：
* **FOF 穿透 / 风格暴露 / 归因 / 情景**：标的结构低频变化 → 按天缓存（用户拍板「当天
  第一次请求后不重复请求」）；FOF 底层持仓季度更新，用 7 天更稳。
* 缓存键含 user_id 与规范化参数，避免跨用户串数据 / 参数顺序漂移导致缓存失效。

所有调用都带 ``question``（provider._wire 注入），产出统一附 :data:`ATTRIBUTION_LINE`。
"""

from __future__ import annotations

import json
from typing import Any, Dict

from loguru import logger

from app.core.cache import CacheService
from app.services.mcp.connection_check import _post_factory
from app.services.mcp.credentials import resolve_token
from app.services.mcp.errors import McpError
from app.services.mcp.providers.seefundgo import ATTRIBUTION_LINE
from app.services.mcp.registry import get_provider

#: provider 名（同时用于凭据表隔离与审计归属）
PROVIDER = 'seefundgo'
#: 按能力分的缓存 TTL（秒）。FOF 底层季度更新取 7 天；其余结构分析按天。
_CACHE_TTL: Dict[str, int] = {
    'fof_underlying': 7 * 24 * 3600,
    'style_exposure': 24 * 3600,
    'style_attribution': 24 * 3600,
    'optimize_scenarios': 24 * 3600,
    'manager': 7 * 24 * 3600,
    'manager_history': 7 * 24 * 3600,
    'manager_institution': 7 * 24 * 3600,
    'manager_opinion': 7 * 24 * 3600,
}
_DEFAULT_TTL = 24 * 3600

_CACHE = CacheService(namespace='seefundgo')

# transport 实例缓存：同一进程内复用会话（token 变化需重建，与 tools_mcp 同款）
_transports: Dict[str, Any] = {}


def _transport(user_id: str):
    """取（或建）该用户的 transport。token 是缓存键的一部分：换 token 必须重握手。"""
    token = resolve_token(PROVIDER, 'user_private', user_id=user_id)
    cached = _transports.get(user_id)
    if cached is not None and cached[0] == token:
        return cached[1], token
    provider = get_provider(PROVIDER)
    transport = provider.build_transport(_post_factory(provider, token, None))
    _transports[user_id] = (token, transport)
    return transport, token


def _cache_key(capability: str, arguments: Dict[str, Any]) -> str:
    """能力 + 规范化参数 → 缓存键（参数排序，消除字段顺序漂移）。"""
    payload = json.dumps(arguments or {}, ensure_ascii=False, sort_keys=True, default=str)
    return f'{capability}:{payload}'


def call(capability: str, arguments: Dict[str, Any], *, user_id: str, question: str = '') -> Dict[str, Any]:
    """按能力直调一次见基行事工具，返回统一信封。

    Args:
        capability: :mod:`providers.seefundgo` 白名单里的能力名（如 ``fof_underlying``）。
        arguments: 上游工具入参（``question`` 由 provider 注入，调用方无需传）。
        user_id: 用户标识（凭据隔离 + 缓存键隔离）。
        question: 用户原问题，透传给上游做消费记录；缺省用能力名。

    Returns:
        ``{'ok': bool, 'data': ..., 'error': ..., 'source': 'seefundgo',
        'attribution': ..., 'cached': bool}``。**失败不抛异常**，由调用方决定降级。
    """
    envelope = {
        'ok': False,
        'data': None,
        'error': None,
        'source': PROVIDER,
        'attribution': ATTRIBUTION_LINE,
        'cached': False,
    }
    provider = get_provider(PROVIDER)
    try:
        tool = provider.tool_for(capability)  # 未知能力抛 KeyError（响亮失败，不猜工具名）
    except KeyError as exc:
        envelope['error'] = str(exc)
        return envelope

    key = _cache_key(capability, arguments)
    if capability in _CACHE_TTL:
        hit = _CACHE.get(key)
        if hit is not None:
            logger.debug('[seefundgo] 缓存命中：{}', key)
            return {**hit, 'cached': True}

    # 固定入参（method/path）由 provider 锁死，调用方只补 params；防止能力名
    # 沦为任意上游接口的透传后门。dict 合并：固定项优先，调用方覆盖不了。
    fixed = provider.fixed_args_for(capability) if hasattr(provider, 'fixed_args_for') else {}
    args = {**(arguments or {}), **fixed}
    args.setdefault('question', question or capability)
    try:
        transport, token = _transport(str(user_id))
        text = transport.call_tool(
            tool,
            args,
            token=token,
            capability=capability,  # 落 mcp_call_logs 审计（成功失败都记）
        )
        payload = json.loads(text)
        result = {**envelope, 'ok': True, 'data': payload}
    except McpError as exc:
        result = {**envelope, 'error': exc.user_message}
    except (ValueError, json.JSONDecodeError) as exc:
        logger.warning('[seefundgo] 返回非 JSON（能力 {}）: {}', capability, exc)
        result = {**envelope, 'error': f'上游返回解析失败：{exc}'}
    except Exception as exc:  # noqa: BLE001 - 外部源任何异常都降级，不烧穿调用方
        logger.warning('[seefundgo] 调用失败（能力 {}）: {}: {}', capability, type(exc).__name__, exc)
        result = {**envelope, 'error': f'{type(exc).__name__}: {exc}'}

    if capability in _CACHE_TTL and result['ok']:
        _CACHE.set(key, result, ttl=_CACHE_TTL[capability])
    return result


def invalidate_cache(capability: str, arguments: Dict[str, Any]) -> None:
    """精确失效一条结果缓存（测试用；也供标的数据变更后手动刷新）。

    ``CacheService`` 提供的是 ``invalidate(key)`` 而非 ``clear()``：按能力 + 参数
    精确失效，不误伤同命名空间下其它结果。
    """
    _CACHE.invalidate(_cache_key(capability, arguments))


__all__ = ['PROVIDER', 'call', 'invalidate_cache']
