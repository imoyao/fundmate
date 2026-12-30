# -*- coding: utf-8 -*-
"""上市公司财务红旗只读服务（#1946）：用户触达范围 → 东财三表 → 红旗清单。

数据准入（``conventions.md`` §16.2）：抓取目标池**必须显式来自用户触达范围**——
``positions``（active 持仓）∪ ``watchlist`` 的 A 股，加上**持仓穿透后的重仓股**，
或调用方显式传入的 ``codes``；**禁止空目标池退化成全市场扫描**。

与 ``stock_valuation_service``（#2944）同款纪律：

- **按需抓 + TTL 缓存 + 不落库**：TTL 6h（财务披露按季变动，日频刷新是浪费）；
- 纯判定在 ``services/analytics/financial_flags.py``（零 IO，可单测）；
- 上游失败 → ``degraded=True`` + ``warning``，``items`` 为空；
  **绝不把「没取到」写成「没有红旗」**（那是两条完全不同的结论）；
- 单只票失败只让**那一只**降级，不影响同批其余（逐只 result 里带 reason）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from app.core.cache import CacheService
from app.services.adapters import eastmoney_financials as adapter
from app.services.analytics.financial_flags import DISCLAIMER, build_financial_flags
from app.services.analytics.financial_flags import SOURCE as FLAGS_SOURCE
from app.services.stock import stock_valuation_service as valuation

#: 单一来源：上限与代码归一都复用估值端点那份（同一目标池、同一 50 只闸门）
MAX_CODES = valuation.MAX_CODES

SOURCE = FLAGS_SOURCE
_CACHE = CacheService(namespace='stock_financials')
_TTL_SECONDS = 6 * 3600

#: 穿透重仓股最多补多少个（只取最重的前 N，不进全量清单）
PENETRATION_TOP_N = 10


def _penetrated_stock_codes(db: Any, family_id: int) -> List[str]:
    """持仓穿透后的重仓股代码（东财代码口径）；失败返回空表（不阻断估值那条路径）。"""
    try:
        from app.services.penetration import build_penetration

        payload = build_penetration(db, family_id, top_n=PENETRATION_TOP_N)
    except Exception as exc:  # noqa: BLE001 - 穿透失败只是少一块目标池
        logger.warning(f'[#1946] 穿透重仓股取数失败 family_id={family_id}: {type(exc).__name__}')
        return []
    out: List[str] = []
    for row in payload.get('stocks') or []:
        raw = str(row.get('code') or '').strip()
        if not raw or raw.startswith('__'):
            continue
        code = valuation._to_wind_code(raw)
        if code and code not in out:
            out.append(code)
    return out


def resolve_codes(db: Any, family_id: int, codes_param: Optional[str] = None) -> Tuple[List[str], bool]:
    """目标池：显式 ``codes`` 优先；否则持仓 ∪ 自选 ∪ 穿透重仓股（去重，按上限截断）。"""
    if codes_param is not None and str(codes_param).strip():
        return valuation.resolve_codes(db, family_id, codes_param)
    codes, _truncated = valuation.resolve_codes(db, family_id)
    for code in _penetrated_stock_codes(db, family_id):
        if code not in codes:
            codes.append(code)
    codes.sort()
    truncated = len(codes) > MAX_CODES
    return codes[:MAX_CODES], truncated


def _item_for_code(secucode: str) -> Dict[str, Any]:
    """单只票：带缓存取数 + 组装红旗。异常/空数据都在返回里说清楚。"""

    def _compute() -> Dict[str, Any]:
        payload = adapter.fetch_financials(secucode)
        if not payload.get('available'):
            return {
                'secucode': secucode,
                'display_symbol': secucode,
                'available': False,
                'reason': payload.get('reason') or '暂无可用的财务披露数据',
                'as_of': None,
                'latest_report_name': None,
                'flags': build_financial_flags([]),
                'source': SOURCE,
                'disclaimer': DISCLAIMER,
            }
        flags = build_financial_flags(payload.get('records') or [])
        return {
            'secucode': secucode,
            'display_symbol': secucode,
            'available': flags['available'],
            'reason': flags['reason'],
            'as_of': flags['as_of'],
            'latest_report_name': flags.get('latest_report_name'),
            'flags': flags,
            'source': SOURCE,
            'disclaimer': DISCLAIMER,
        }

    try:
        return _CACHE.get_or_set(f'fin:{secucode}', _compute, ttl=_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001 - 单只失败降级，不影响同批其它
        logger.warning(f'[#1946] 财务红旗组装失败 secucode={secucode}: {type(exc).__name__}')
        return {
            'secucode': secucode,
            'display_symbol': secucode,
            'available': False,
            'reason': '财务数据暂时不可用',
            'as_of': None,
            'latest_report_name': None,
            'flags': build_financial_flags([]),
            'source': SOURCE,
            'disclaimer': DISCLAIMER,
        }


def get_stock_financials(db: Any, family_id: int, codes_param: Optional[str] = None) -> Dict[str, Any]:
    """只读端点数据出口：返回 ``items``（每只票一份红旗清单）+ 信封元信息。"""
    codes, truncated = resolve_codes(db, family_id, codes_param)
    result: Dict[str, Any] = {
        'items': [],
        'source': SOURCE,
        'disclaimer': DISCLAIMER,
        'count': 0,
        'requested': len(codes),
        'truncated': truncated,
        'degraded': False,
        'warning': None,
    }
    if not codes:
        return result
    items = [_item_for_code(code) for code in codes]
    result['items'] = items
    result['count'] = len(items)
    if items and all(not item.get('available') for item in items):
        # 全部不可用：这是「数据源没给数」，不是「这批票没有红旗」
        result['degraded'] = True
        result['warning'] = '财务数据源暂时不可用或暂无披露'
    return result


__all__ = ['MAX_CODES', 'SOURCE', 'get_stock_financials', 'resolve_codes']
