# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/10/11
# File : index_profile.py
# app/services/index/index_profile.py
"""指数资料聚合（#2028 · 详情页指数详情区块）。

沿用 #1968 / #1969 的硬规则「拼不出首屏就在本卡内补端点」：指数的资料散在
``index_catalog``（名录 / 发布机构）、``index_valuations``（官方估值最新一期）、
``index_valuation_baselines``（乐咕月频分位基线）三张表，且三张表**都没有 API
出口**（indices 域无蓝图）。故一次查完返回，前端一次请求拿到首屏。

分位在**读路径现算**而非落库：基线是月频近 5 年，窗口是参数（见
``index_percentile``），落库会把窗口焊死在写入时刻。PE 分位口径 = 乐咕滚动
市盈率；股息率分位本期**恒为 None**（乐咕无股息率序列，自建日频积累未满 1 年），
前端降级「—」（#1407 拍板第 3 条）。**官方估值整块缺失时回落本地 Wind 缓存**
（主题/行业指数，#3804）；两条口径的取舍、0 值处理与口径元数据全部收在
``services/index/index_valuation_lookup.py``——本函数只做一次调用，不在这里各写一份。

字段缺失一律返回 ``None``，前端降级为「—」，不编造占位值（设计 §10）。
``description``（指数简介）是唯一的例外：它是散文不是指标，``None`` 时前端
**整段隐藏**而不显示「—」占位——简介抓自中证官网 ``index-basic-info``
（``indexCnDesc``，编制方案描述原文），按需取 + 进程内缓存 + 降级 ``None``。
#2278 起同一请求顺带取快照字段（publishDate / consNumber / weightingType /
currencyCn）并入本聚合，缓存与降级语义同简介（整包 None → 逐字段「—」；
官网对该码没填的键，如 931151 的 consNumber / weightingType，同样逐字段降级）。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

import requests
from loguru import logger
from sqlalchemy.orm import Session

from app.domains.indices.models import (
    INDEX_PUBLISHER_LABELS,
    IndexCatalog,
)
from app.services.index.index_valuation_lookup import latest_index_valuation


def _bare_index_code(symbol: str) -> str:
    """抽裸 6 位指数码：``SH000300`` / ``000300.SH`` / ``000300`` → ``000300``。

    详情页路径段的指数码可能带交易所前缀或后缀（``product_identity`` 已按裸码
    命中 ``index_catalog``，此处是读路径的同款归一，不信任入口形态）。
    """
    m = re.search(r'\d{6}', (symbol or '').strip().upper())
    return m.group(0) if m else ''


def _safe_int(value: Any) -> Optional[int]:
    """官网数值字段宽松转 int（实测 consNumber 可能是 int / 数字串 / None）。"""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# 中证官网「指数基础信息」接口：indexCnDesc 是官方简介正文（编制方案描述）。
# 实测覆盖（2026-10-16）：0 系、9 系(6 位)、899、H、L 有简介；399 系、4 系(CNH)、
# CES/B 系、8 位 98 系返回 data=null——只对覆盖码族发请求，省掉注定扑空的请求。
_CSI_DESC_CODE_RE = re.compile(r'^(?:[089]\d{5}|H\d+|L\d+)$')
_CSI_BASIC_INFO_URL = 'https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/{code}'

# 进程内 basic-info 缓存：code → 官网 data dict 或 None（None = 官网确认无数据的
# 负缓存，防止同一码每次打开详情页都发一遍请求）；网络异常**不写**缓存——瞬时故障
# 下次查看时重试，不把故障焊死。编制方案正文极稳定，缓存不设 TTL。
# #2278 起缓存整个 data dict：简介（indexCnDesc）与快照字段（publishDate /
# consNumber / weightingType / currencyCn）同出一请求，多取几个键边际成本≈0。
_csi_basic_cache: Dict[str, Optional[Dict[str, Any]]] = {}
# 兼容旧名（部分测试/调用方按此清缓存）：与 _csi_basic_cache 同一容器
_csi_desc_cache = _csi_basic_cache


def fetch_csi_index_basic(code: str) -> Optional[Dict[str, Any]]:
    """按需抓取中证官网「指数基础信息」整包（L3 参考数据：按需取 + 缓存 + 降级 None）。"""
    if code in _csi_basic_cache:
        return _csi_basic_cache[code]
    if not _CSI_DESC_CODE_RE.match(code):
        return None  # 未覆盖码族直接降级（不发注定扑空的请求，也不进缓存）
    try:
        resp = requests.get(_CSI_BASIC_INFO_URL.format(code=code), timeout=5)
        resp.raise_for_status()
        data = resp.json().get('data') or None
    except Exception as e:
        logger.warning(f'中证基础信息抓取失败 code={code}: {e}')
        return None  # 瞬时故障不缓存，下次查看时重试
    _csi_basic_cache[code] = data
    return data


def fetch_csi_index_desc(code: str) -> Optional[str]:
    """按需抓取中证官网指数简介（``indexCnDesc``；薄封装于 :func:`fetch_csi_index_basic`）。"""
    basic = fetch_csi_index_basic(code)
    return (basic or {}).get('indexCnDesc') or None


def build_index_profile(db: Session, symbol: str) -> Optional[Dict[str, Any]]:
    """一次拼出单只指数的资料 + 估值 + 历史分位（详情页指数区块）。

    Args:
        db: **market 域**会话（三张表均在 market 域）。
        symbol: 指数代码（裸码或带交易所前/后缀形态均可）。

    Returns:
        资料 dict；**指数不在名录时返回 None**（由调用方转 404）。
    """
    code = _bare_index_code(symbol)
    if not code:
        raise ValueError('缺少指数代码')

    catalog = db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first()
    if catalog is None:
        return None

    # 简介 + 快照字段：同一份中证官网 basic-info（缓存命中即零请求）
    basic = fetch_csi_index_basic(code)

    # 估值 + 历史分位：官方（中证 pe_1 / dividend_yield_1）优先，整块缺失才回落本地
    # Wind（#3804）。逐字段回落、口径切换与 0 值处理全部收在 services/index/index_valuation_lookup.py
    # ——那是唯一实现，别在这里再写一份（本文件在体量基线里，只减不增）。
    valuation = latest_index_valuation(db, code)

    return {
        'index_code': code,
        'name': catalog.name,
        'publisher_label': INDEX_PUBLISHER_LABELS.get(catalog.publisher or '', None),
        'is_core': bool(catalog.is_core),
        # 官方简介 + 快照字段（中证官网 index-basic-info，按需抓取 + 进程内缓存；
        # 同一请求多取几个键边际成本≈0，#2278。未收录/失败整包 None → 逐字段降级）
        'description': (basic or {}).get('indexCnDesc'),
        'publish_date': (basic or {}).get('publishDate'),
        'cons_number': _safe_int((basic or {}).get('consNumber')),
        'weighting_type': (basic or {}).get('weightingType'),
        'currency': (basic or {}).get('currencyCn'),
        # 估值（pe / dividend_yield / valuation_date）+ 来源与口径（valuation_source /
        # valuation_metric）+ 分位三件套（pe_percentile / percentile_metric /
        # percentile_date）：键集固定，缺值 None，前端降级「—」。
        **valuation,
    }
