# -*- coding: utf-8 -*-
"""基金经理历任基金页抓取（天天基金 F10 经理页「表 B」，#4197）。

## 与 ``manager_tenure.py`` 的关系

``manager_tenure.py`` 只消费页面上的 **5 列表 A**（本基金 × 各经理 × 各任期）。
本模块补的是同页上的 **9 列表 B**：每位**当前在任**经理的「历任基金一览」，
列序为::

    基金代码 | 基金名称 | 基金类型 | 起始时间 | 截止时间 | 任职天数 | 任职回报 | 同类平均 | 同类排名

另附页头「管理人：<公司简称>」，用于把该页经理归到正确的公司。

独立成模块而不是改 ``manager_tenure.py``：后者已有测试与 ``PAGE_FORMAT``
（``f10-jjjl-v1``）语义，混进表 B 会让「表 A 解析变了」和「表 B 新能力」
在同一个版本号下不可分辨；两者共用 ``_clean`` / ``_to_date`` / ``_parse_page``
仍保持单一实现。

## 实测结构（2026-12 抽样 10 只热基金）

- 每个经理一个 ``<div class="jl_office">`` 段，段内 ``<div class="w782 jloff_tit">``
  含 ``<label><a>姓名</a>历任基金一览</label>``，紧跟 ``<table class="w782 comm jloff">``；
- 只有**当前在任经理**才有 ``jl_office`` 段（已离任经理不在页面上）——因此表 B
  的行必须按页面当前经理身份归因，不能当成「历史经理也覆盖」；
- 表 B 的基金码含新份额类（C/E/T 等）与 ETF，其中约 1/3 不在本地 ``funds``；
  **本模块只解析，不解释**：基金 → 公司归属由写入器解析，解析不到留 NULL。
"""

from __future__ import annotations

import html as _html
import re
import time
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

from app.core.exceptions import ErrorCode, SBException
from app.services.adapters.manager_tenure import (
    _BACKOFF_BASE,
    _HEADERS,
    _JJJL_URL,
    _RETRIES,
    _TIMEOUT,
    _clean,
    _parse_page,
    _to_date,
)

_TABLE_B_COLS = 9
_FUND_CODE_RE = re.compile(r'^\d{6}$')
_TAG_RE = re.compile(r'<[^>]+>')
_WS_RE = re.compile(r'\s+')
_MANAGER_LINE_RE = re.compile(r'管理人[：:]\s*([^\s]+)')
_TITLE_RE = re.compile(r'jloff_tit.*?<a[^>]*>(.*?)</a>', re.S)


def _flat_text(html: str) -> str:
    """整页 HTML → 单行文本（剥标签 + 反转义 + 折叠空白），用于抽「管理人」。"""
    return _WS_RE.sub(' ', _html.unescape(_TAG_RE.sub(' ', html))).strip()


def _parse_company_name(html: str) -> Optional[str]:
    """页头 ``管理人：易方达基金`` → ``易方达基金``；缺失返回 ``None``（不猜）。"""
    m = _MANAGER_LINE_RE.search(_flat_text(html))
    if not m:
        return None
    name = m.group(1).strip()
    # 「管理人：」后面紧跟的往往是链接文字；折叠后可能带尾部标点
    return name.rstrip('，,。.;；') or None


def _clean_cell(cell: str) -> str:
    return _html.unescape(_clean(cell)).replace('\xa0', ' ').strip()


def _parse_table_b(html: str) -> List[Dict[str, Any]]:
    """抽 9 列表 B：返回逐行 dict，已带所属经理名（``manager_name``）。

    **不依赖整页文字锚点**：按 ``jl_office`` 段切分，每段标题里的第一个 ``<a>``
    即经理名；行判据是「9 列且首列是 6 位基金码」。取不到标题的段整段跳过
    （宁缺勿错，不把行挂到错的人头上）。
    """
    out: List[Dict[str, Any]] = []
    parts = html.split('<div class="jl_office">')[1:]
    for part in parts:
        body = part.split('</table>', 1)[0]
        title = _TITLE_RE.search(body)
        if not title:
            continue
        manager_name = _clean_cell(title.group(1))
        if not manager_name:
            continue
        for row in re.findall(r'<tr[^>]*>(.*?)</tr>', body, re.S):
            cells = [_clean_cell(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)]
            if len(cells) != _TABLE_B_COLS or not _FUND_CODE_RE.match(cells[0] or ''):
                continue
            start = _to_date(cells[3])
            if start is None:
                continue
            end_text = cells[4].strip()
            is_current = end_text in ('', '至今', '-', '--')
            end_date = None if is_current else _to_date(end_text)
            out.append(
                {
                    'manager_name': manager_name,
                    'fund_code': cells[0].strip(),
                    'fund_name': cells[1].strip(),
                    'fund_type': cells[2].strip(),
                    'start_date': start,
                    'end_date': end_date,
                    'is_current': is_current,
                    'days_text': cells[5].strip(),
                    'return_text': cells[6].strip(),
                    'peer_avg_text': cells[7].strip(),
                    'peer_rank_text': cells[8].strip(),
                }
            )
    return out


def parse_history_page(html: str) -> Dict[str, Any]:
    """整页 HTML → ``{company_name, table_a, table_b}``（纯函数，测试直接喂夹具）。"""
    return {
        'company_name': _parse_company_name(html),
        'table_a': _parse_page(html),
        'table_b': _parse_table_b(html),
    }


def fetch_manager_history_page(fund_code: str) -> Dict[str, Any]:
    """抓某只基金 F10 经理页并同时解析表 A / 表 B / 管理人。

    Returns:
        ``{'fund_code', 'company_name', 'table_a', 'table_b'}``；上游 200 但两张表
        都为空时是合法空（调用方记 skipped），网络失败 / 重试耗尽抛 ``SBException``
        （#3600：失败不得与合法空同形）。
    """
    code = (fund_code or '').strip()
    if not code:
        return {'fund_code': '', 'company_name': None, 'table_a': [], 'table_b': []}

    url = _JJJL_URL.format(code=code)
    last_error: Optional[Exception] = None
    for attempt in range(_RETRIES + 1):
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=_TIMEOUT)
            if resp.status_code != 200:
                raise RuntimeError(f'HTTP {resp.status_code}')
            parsed = parse_history_page(resp.content.decode('utf-8', errors='replace'))
            parsed['fund_code'] = code
            return parsed
        except Exception as e:  # noqa: BLE001 - 失败按 #3600 契约抛 SBException
            last_error = e
            if attempt < _RETRIES:
                time.sleep(_BACKOFF_BASE * (attempt + 1))

    logger.warning(f'抓取 {code} 历任基金页失败（已重试 {_RETRIES} 次）: {last_error}')
    raise SBException(
        code=ErrorCode.DATA_SOURCE_ERROR.code,
        message=f'抓取 {code} 历任基金页失败（已重试 {_RETRIES} 次）: {last_error}',
        status_code=503,
    ) from last_error


class ManagerHistoryAdapter:
    """把本模块包成 SyncJob 认的数据源形状（同 ``ManagerTenureAdapter`` 的取舍）。"""

    #: 上游页面结构版本：表 B 解析假设变更时 +1
    PAGE_FORMAT = 'f10-jjjl-history-v1'

    def get_name(self) -> str:
        return 'tiantian_f10'

    def get_version(self) -> str:
        return self.PAGE_FORMAT

    @staticmethod
    def fetch_history(fund_code: str) -> Dict[str, Any]:
        return fetch_manager_history_page(fund_code)


__all__ = [
    'ManagerHistoryAdapter',
    'fetch_manager_history_page',
    'parse_history_page',
]
