# -*- coding: utf-8 -*-
"""fundfof 基金健康度事实快照（第三方只读源，2026-12-17 实测）。

只取两类可验证事实，不做买入/卖出建议：

- ``GET /api/funds/<code>.OF/max-drawdown?period=1y``：近一年最大回撤与当前回撤；
- ``GET /api/funds/<code>.OF/scale-history``：最新披露净资产（亿元）与环比变化。

所有失败都返回 ``None``，由调用方展示为「暂无数据」；开关
``FUNDOF_FUND_HEALTH_ENABLED=0`` 可一键停，默认跟随
``BLACKHORSE_FUNDOF_ENABLED``。此模块只供**预计算/低频 job**调用，
请求路径只读落库后的快照，不直连外部源。
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Optional

import requests
from loguru import logger

BASE_URL = 'https://www.fundfof.com/api/funds'
TIMEOUT = 15
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}
_DIGITS_RE = re.compile(r'(\d{6})')

#: 相对上一期净资产降幅超过此值，才标注「规模下降」关注项。
SCALE_DROP_WARN = 0.20
#: 近一年最大回撤绝对值超过此值，才标注「回撤较大」关注项。
DRAWDOWN_WARN = 0.30


def enabled() -> bool:
    """一键开关；优先读专用变量，未设置时跟随黑马 fundfof 开关。"""
    explicit = os.getenv('FUNDOF_FUND_HEALTH_ENABLED')
    if explicit is not None and explicit.strip():
        return explicit.strip().lower() not in _TRUTHY_OFF
    return os.getenv('BLACKHORSE_FUNDOF_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def of_code(symbol: str) -> str:
    """任意 fundfof 基金代码 → ``xxxxxx.OF``；无法解析返回空串。"""
    match = _DIGITS_RE.search((symbol or '').strip())
    return f'{match.group(1)}.OF' if match else ''


def _number(value: object) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if result == result and abs(result) != float('inf') else None


def parse_drawdown_payload(payload: object) -> Dict[str, Optional[float]]:
    """解析 max-drawdown 响应；无效输入全返回 None（不是 0）。"""
    empty = {'max_drawdown': None, 'current_drawdown': None}
    if not isinstance(payload, dict) or payload.get('success') is not True:
        return empty
    data = payload.get('data')
    if not isinstance(data, dict):
        return empty
    raw_max = _number(data.get('max_drawdown'))
    raw_current = _number(data.get('current_drawdown'))
    return {
        # 源端为负数（如 -0.308659）；对外统一存绝对值，便于阈值比较与展示。
        'max_drawdown': abs(raw_max) if raw_max is not None else None,
        'current_drawdown': abs(raw_current) if raw_current is not None else None,
    }


def parse_scale_payload(payload: object) -> Dict[str, Any]:
    """解析 scale-history 响应，按报告日取最新一期与相邻上一期。"""
    empty = {'latest_report_date': None, 'latest_scale': None, 'scale_change_ratio': None}
    if not isinstance(payload, dict) or payload.get('success') is not True:
        return empty
    data = payload.get('data')
    if not isinstance(data, list) or not data:
        return empty
    ordered = sorted(
        (row for row in data if isinstance(row, dict)),
        key=lambda row: str(row.get('report_date') or ''),
    )
    if not ordered:
        return empty
    latest = ordered[-1]
    scale = _number(latest.get('total_asset'))
    result = {
        'latest_report_date': str(latest.get('report_date') or '') or None,
        'latest_scale': scale,
        'scale_change_ratio': None,
    }
    if len(ordered) >= 2:
        previous = _number(ordered[-2].get('total_asset'))
        if previous is not None and previous > 0 and scale is not None:
            result['scale_change_ratio'] = (scale - previous) / previous
    return result


def _get_json(url: str, params: Optional[Dict[str, Any]] = None) -> object:
    resp = requests.get(
        url,
        params=params,
        headers={'User-Agent': _UA, 'Accept': 'application/json, */*'},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_fund_health(fund_code: str) -> Dict[str, Any]:
    """拉取单只基金的体检事实；关停/异常/空数据返回全 None，不抛异常。"""
    empty = {
        'max_drawdown_1y': None,
        'current_drawdown': None,
        'latest_scale': None,
        'latest_report_date': None,
        'scale_change_ratio': None,
        'health_flags': [],
    }
    if not enabled():
        return empty
    code = of_code(fund_code)
    if not code:
        return empty
    facts = dict(empty)
    try:
        facts.update(parse_drawdown_payload(_get_json(f'{BASE_URL}/{code}/max-drawdown', {'period': '1y'})))
    except Exception as exc:  # noqa: BLE001 - 外部源失败必须静默降级
        logger.warning(f'fundfof 基金回撤不可达（{code}，已降级）: {str(exc)[:120]}')
    try:
        facts.update(parse_scale_payload(_get_json(f'{BASE_URL}/{code}/scale-history')))
    except Exception as exc:  # noqa: BLE001 - 外部源失败必须静默降级
        logger.warning(f'fundfof 基金规模不可达（{code}，已降级）: {str(exc)[:120]}')
    # 字段改名：drawdown 解析输出 max_drawdown → 快照列 max_drawdown_1y。
    facts['max_drawdown_1y'] = facts.pop('max_drawdown', None)
    flags: list[str] = []
    if facts['max_drawdown_1y'] is not None and facts['max_drawdown_1y'] >= DRAWDOWN_WARN:
        flags.append('近一年回撤较大')
    if facts['scale_change_ratio'] is not None and facts['scale_change_ratio'] <= -SCALE_DROP_WARN:
        flags.append('最新披露规模环比下降')
    facts['health_flags'] = flags
    return facts


__all__ = [
    'DRAWDOWN_WARN',
    'SCALE_DROP_WARN',
    'enabled',
    'fetch_fund_health',
    'of_code',
    'parse_drawdown_payload',
    'parse_scale_payload',
]
