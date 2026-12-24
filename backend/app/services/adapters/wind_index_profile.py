# -*- coding: utf-8 -*-
"""万得指数**档案**适配器（聚合网关域 `index_basicinfo`）。

取发布机构全称 / 基期 / 基点 / 成份个数——这四项详情页「发布日期 / 样本数」
需要、而中证官网 `index-basic-info` 对万得自有指数不收录。2026-12-20 真机采样：

    问「万得全A的发布机构、基期基点、成份数量」
      → 881001.WI / 万得信息技术股份有限公司 / 基点 1000 / 成份个数 5580
    问「万得偏股混合型基金指数的发布机构、基期基点、成份数量」
      → 885073.WI + 885001.WI 两行（问句重排），后者 基期 2003-12-31 / 5537

两条硬规则（都是采样结论，不是防御性猜测）
------------------------------------------
1. **按 Wind 代码精确匹配**：同一个问句可能回多个指数（885073 与 885001），
   且顺序随问句重排——取首行会把 A 的档案写到 B 上。请求侧带目标代码，
   返回行按 `Wind代码` 归一（去 `.WI` 后缀）后精确命中才认领。
2. **列名随问句变化**：采到过 `基点`（无基期）与 `基期`+`基点`（885001）两种，
   按谓词认列、缺列补 None，不写死列名，也不把缺失当 0。

与 `wind_index_valuation` 的分工：那路是指数域直连的**估值**（PE/PB/分位），
本路是聚合网关的**档案**（发布机构/基期/基点/成份数），两个 vserver 互不替代。
"""

import os
from typing import Any, Dict, Optional

import requests
from loguru import logger

from app.core.coerce import column_float as _to_float
from app.core.constants import DEFAULT_REQUEST_TIMEOUT, USER_AGENT
from app.services.mcp import get_provider
from app.services.mcp.credentials import is_configured, resolve_token
from app.services.mcp.providers.wind import WIND_MCP_URL_ENV

PROVIDER = 'wind'
CAPABILITY = 'index_basicinfo'
SOURCE = 'wind_index_profile'

#: 问句不带「加权」等歧义词；一次问一个指数，避免多实体重排（见模块 docstring 规则 1）。
_QUESTION_TMPL = '{name}的发布机构、基期、基点、成份数量'


def is_available() -> bool:
    """Wind 聚合网关是否可用（Token + 地址都配了才算，判据与 wind_index 同款）。"""
    return is_configured(PROVIDER) and bool((os.getenv(WIND_MCP_URL_ENV) or '').strip())


def _post_factory(provider: Any, token: str):
    session = requests.Session()

    def post(payload: dict, sid: Optional[str]) -> Any:
        headers: Dict[str, str] = {
            **provider.auth_headers(token),
            'Accept': 'application/json, text/event-stream',
            'Content-Type': 'application/json',
            'User-Agent': USER_AGENT,
        }
        if sid:
            headers['Mcp-Session-Id'] = sid
        import json

        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        return session.post(provider.base_url(), data=body, headers=headers, timeout=DEFAULT_REQUEST_TIMEOUT)

    return post


def _pick(record: Dict[str, Any], *predicates: str) -> Any:
    for predicate in predicates:
        for name, value in record.items():
            if predicate in str(name):
                return value
    return None


def _bare(code: Any) -> str:
    """`881001.WI` → `881001`；上游偶发带后缀，读侧一律归一后再比。"""
    return str(code or '').strip().split('.')[0]


def _parse_int(raw: Any) -> Optional[int]:
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return None


def fetch_index_profile(
    code: str, name: str, *, provider: Any = None, transport: Any = None
) -> Optional[Dict[str, Any]]:
    """取单只指数的档案，按 Wind 代码精确匹配。

    Args:
        code: 裸 6~7 位指数码（如 ``881001``），返回行按它精确命中。
        name: 上游认名称（``question`` 类工具），传名录里的中文简称。
        provider / transport: 测试注入点，生产不传。

    Returns:
        ``{'index_code', 'publisher_full_name', 'base_date', 'base_point',
        'constituent_count', 'source'}``；匹配不到或缺关键字段返回 ``None``
        ——**不返回其他指数的档案**（规则 1）。
    """
    if not code or not name:
        return None
    if provider is None:
        provider = get_provider(PROVIDER)
    if transport is None:
        token = resolve_token(provider.name, provider.scope_of(CAPABILITY))
        transport = provider.build_transport(_post_factory(provider, token))
    else:
        token = None
    question = _QUESTION_TMPL.format(name=name)
    text = transport.call_tool(
        provider.tool_for(CAPABILITY), provider.map_args(CAPABILITY, question=question), token=token
    )
    records = provider.extract(text)
    wanted = _bare(code)
    for record in records:
        if _bare(_pick(record, 'Wind代码', '指数代码')) != wanted:
            continue
        return {
            'index_code': code,
            'index_name': name,
            'publisher_full_name': str(_pick(record, '发布机构') or '').strip() or None,
            'base_date': str(_pick(record, '基期') or '').strip()[:10] or None,
            'base_point': _to_float(_pick(record, '基点')),
            'constituent_count': _parse_int(_pick(record, '成份个数', '成份数量')),
            'source': SOURCE,
        }
    logger.warning(f'[wind_index_profile] {code}({name}) 返回里无精确匹配行，跳过（不取首行）')
    return None


__all__ = ['CAPABILITY', 'PROVIDER', 'SOURCE', 'fetch_index_profile', 'is_available']
