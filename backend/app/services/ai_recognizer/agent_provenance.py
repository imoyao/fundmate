# -*- coding: utf-8 -*-
"""回答溯源（D208）：把「这次到底查了什么」变成可渲染的结构化字段。

背景（2026-12-18 用户反馈）：图里看不出数据来自工具还是模型口述，也无法从
回答跳到已有的基金详情页。agent_trace 表虽有工具名/脱敏参数，但**没有 API
暴露、也不记返回值**，前端拿不到。本模块在结果信封里补一份最小溯源信息，
让「数据从哪来」在 UI 上可见、可复核。

边界（刻意不做）：
- **不回传工具返回原文**：`result['data']` 可能含账户/持仓等隐私，信封里只给
  从中提取出的公开基金代码；完整数据仍在 `data` 与 agent_trace 的既有路径里。
- **不推断没查到的东西**：代码只从工具出参的明确键里取，不从叙事文本里抓
  6 位数字——模型口述的代码不等于查过的基金，不能拿来做详情跳转的依据。
- **旁路**：任何形态异常都降级为空列表，绝不让溯源把一轮正常回答弄失败。
"""

import re
from typing import Any, Iterator, Optional

# 只认这些键里的代码：避免把金额、日期、比例误当基金代码
_CODE_KEYS = frozenset(
    {
        'code',
        'symbol',
        'fund_code',
        'fundcode',
        'fundCode',
        'fund_symbol',
        'sec_code',
    }
)
_CODE_RE = re.compile(r'^\d{6}$')

_SENSITIVE_KEYS = frozenset(
    {
        'password',
        'token',
        'secret',
        'api_key',
        'apikey',
        'authorization',
        'credential',
    }
)
_VALUE_CAP = 60
_MAX_TOOLS = 8
_MAX_FUNDS = 6
_MAX_DEPTH = 8


def _redact(params: Any) -> dict:
    """与 agent_loop._redact_params 同口径的展示脱敏（不落库，仅前端可见）。"""
    if not isinstance(params, dict):
        return {}
    out: dict = {}
    for key, value in list(params.items())[:_MAX_TOOLS]:
        name = str(key)
        if name.lower() in _SENSITIVE_KEYS:
            out[name] = '***'
        elif isinstance(value, (str, int, float, bool)) or value is None:
            out[name] = str(value)[:_VALUE_CAP]
        else:
            out[name] = str(value)[:_VALUE_CAP]
    return out


def _iter_fund_codes(node: Any, depth: int = 0) -> Iterator[str]:
    """深度遍历工具出参，只产出明确键下的 6 位基金代码。"""
    if depth > _MAX_DEPTH:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _CODE_KEYS and isinstance(value, str) and _CODE_RE.match(value):
                yield value
            else:
                yield from _iter_fund_codes(value, depth + 1)
    elif isinstance(node, list):
        for item in node[:_MAX_TOOLS]:
            yield from _iter_fund_codes(item, depth + 1)


def collect_provenance(result: Optional[dict], tool_name: Optional[str] = None) -> dict:
    """从一轮工具结果里提取溯源信息；异常形态一律降级为空。

    返回 ``{'tool_calls': [...], 'related_funds': [...]}``：
    - tool_calls：逐步工具名 + 脱敏参数 + 状态；多步 plan 用 `_plan.trace_steps`，
      单工具回退到顶层 tool_name，避免「查了但面板空白」。
    - related_funds：去重后的 6 位基金代码，最多 6 个，顺序即工具出参顺序。
    """
    empty = {'tool_calls': [], 'related_funds': []}
    if not isinstance(result, dict):
        return empty

    steps = (result.get('_plan') or {}).get('trace_steps')
    calls: list = []
    if isinstance(steps, list) and steps:
        for step in steps[:_MAX_TOOLS]:
            if not isinstance(step, dict):
                continue
            calls.append(
                {
                    'name': str(step.get('tool') or tool_name or ''),
                    'params': _redact(step.get('params')),
                    'status': str(step.get('status') or ''),
                }
            )
    elif tool_name:
        calls.append({'name': str(tool_name), 'params': {}, 'status': 'result'})

    funds: list = []
    try:
        for code in _iter_fund_codes(result.get('data')):
            if code not in funds:
                funds.append(code)
            if len(funds) >= _MAX_FUNDS:
                break
    except Exception:  # noqa: BLE001 — 溯源是旁路，遍历失败不留半截数据
        funds = []

    return {'tool_calls': calls, 'related_funds': funds}
