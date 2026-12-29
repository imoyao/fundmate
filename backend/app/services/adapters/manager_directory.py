# -*- coding: utf-8 -*-
"""天天基金全量现任经理名录抓取（#4197 身份层外部 ID，方案 A）。

## 为什么需要它

``managers`` 以 ``sha256(name_company)[:12]`` 为 ``mgr_code``，同名跨公司会裂成多行；
身份层原本只能靠「同名候选 + 人工确认」。天天基金官方经理页有**稳定数字 ID**
（``fund.eastmoney.com/manager/30189744.html``，张坤），同一人跳槽前后 ID 不变
（实测傅鹏博 ``30048332`` 同时挂着睿远 007119/007120 与兴全 340007 的任职记录），
同名不同人各有各的 ID（实测「吴昊」6 个 ID / 6 家公司）。拿它对齐本地 ``managers``
即可实现**同名天然区分**，不必靠用户维护。

## 接口实测（2026-12-29）

``GET https://fund.eastmoney.com/Data/FundDataPortfolio_Interface.aspx``
参数 ``dt=14&mc=returnjson&ft=all&pn=500&pi=<页码>&sc=abbname&st=asc``
返回 JS 文本（非严格 JSON，键无引号）::

    var returnjson= {data:[["30777698","艾邦妮","80000222","华夏基金",...]],record:4431,pages:9,curpage:1}

每行前 4 列即 ``[天天经理ID, 姓名, 天天公司内码, 公司简称]``，其后是在管基金等字段
（本模块不消费）。**只覆盖现任公募经理**——实测搜索董承非 / 周应波 / 蔡嵩松 / 但斌
``record=0``（已离任或转私募），离任 / 私募经理仍走同名候选 + 人工。

## 三个硬口径

1. 固定按 UTF-8 解码（``resp.content.decode('utf-8')``）：东财页面会被 requests 误判
   成 latin-1，中文全乱；
2. 失败重试耗尽抛 ``SBException``，**不得**与合法空结果同形（#3600）；
3. 按 ``em_manager_id`` 去重，原样返回姓名 / 公司简称，**不做模糊匹配**（匹配在
   ``services/manager/manager_em_id.py`` 里按精确键做，匹配不上的显式报告）。
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List

import requests
from loguru import logger

from app.core.exceptions import ErrorCode, SBException
from app.services.adapters.manager_tenure import _BACKOFF_BASE, _HEADERS, _RETRIES, _TIMEOUT

_DIRECTORY_URL = 'https://fund.eastmoney.com/Data/FundDataPortfolio_Interface.aspx'
_DEFAULT_PAGE_SIZE = 500
_MAX_PAGES = 50
#: 行前缀：["<7~9位经理ID>","<姓名>","<公司内码>","<公司简称>"  （其后字段跳过）
_ROW_RE = re.compile(r'\["(\d{7,9})","([^"]+)","(\d+)","([^"]+)"')
_RECORD_RE = re.compile(r'record:(\d+)')
_PAGES_RE = re.compile(r'pages:(\d+)')
_CURPAGE_RE = re.compile(r'curpage:(\d+)')


def parse_directory_page(text: str) -> Dict[str, Any]:
    """单页 JS 文本 → ``{records, record, pages, curpage}``（纯函数，测试直接喂夹具）。"""
    records: List[Dict[str, Any]] = []
    seen = set()
    for em_id, name, em_company_id, company_name in _ROW_RE.findall(text or ''):
        if em_id in seen:
            continue
        seen.add(em_id)
        records.append(
            {
                'em_manager_id': em_id,
                'name': name.strip(),
                'em_company_id': em_company_id.strip(),
                'company_name': company_name.strip(),
            }
        )
    record_m = _RECORD_RE.search(text or '')
    pages_m = _PAGES_RE.search(text or '')
    curpage_m = _CURPAGE_RE.search(text or '')
    return {
        'records': records,
        'record': int(record_m.group(1)) if record_m else len(records),
        'pages': int(pages_m.group(1)) if pages_m else 1,
        'curpage': int(curpage_m.group(1)) if curpage_m else 1,
    }


def _fetch_page(page: int, page_size: int) -> Dict[str, Any]:
    params = {
        'dt': '14',
        'mc': 'returnjson',
        'ft': 'all',
        'pn': str(page_size),
        'pi': str(page),
        'sc': 'abbname',
        'st': 'asc',
    }
    last_error: Exception | None = None
    for attempt in range(_RETRIES + 1):
        try:
            resp = requests.get(_DIRECTORY_URL, params=params, headers=_HEADERS, timeout=_TIMEOUT)
            if resp.status_code != 200:
                raise RuntimeError(f'HTTP {resp.status_code}')
            return parse_directory_page(resp.content.decode('utf-8', errors='replace'))
        except Exception as e:  # noqa: BLE001 - 失败按 #3600 契约抛 SBException
            last_error = e
            if attempt < _RETRIES:
                time.sleep(_BACKOFF_BASE * (attempt + 1))
    logger.warning(f'抓取天天基金经理名录第 {page} 页失败（已重试 {_RETRIES} 次）: {last_error}')
    raise SBException(
        code=ErrorCode.DATA_SOURCE_ERROR.code,
        message=f'抓取天天基金经理名录第 {page} 页失败（已重试 {_RETRIES} 次）: {last_error}',
        status_code=503,
    ) from last_error


def fetch_manager_directory(page_size: int = _DEFAULT_PAGE_SIZE) -> List[Dict[str, Any]]:
    """抓全量现任经理名录，按 ``em_manager_id`` 去重返回。

    首页拿到 ``pages``，逐页拉取；单页失败重试耗尽抛 ``SBException``（不返回半截结果）。
    """
    first = _fetch_page(1, page_size)
    pages = max(1, min(int(first.get('pages') or 1), _MAX_PAGES))
    by_id: Dict[str, Dict[str, Any]] = {r['em_manager_id']: r for r in first['records']}
    for page in range(2, pages + 1):
        parsed = _fetch_page(page, page_size)
        for rec in parsed['records']:
            by_id.setdefault(rec['em_manager_id'], rec)
    return list(by_id.values())


__all__ = [
    'fetch_manager_directory',
    'parse_directory_page',
]
