# -*- coding: utf-8 -*-
"""证监会电子披露站定期报告 PDF **不落盘**取数适配器（#4222）。

取数链路（与东财 `em_f10_periodic_report` 同一解析口径，共用 `PARSE_VERSION`）：

    POST https://eid.csrc.gov.cn/fund/disclose/validate_fund.do  cFundCode=<基金代码>
      → {"fundId": <N>, "isSuccess": true}
    GET  https://eid.csrc.gov.cn/fund/disclose/fund_detail_search.do?cFundCode=<fundId>
      → 公告索引 `<a href="...instance_show_pdf_id.do?instanceid=N">标题</a>` + 发布日期
    GET  https://eid.csrc.gov.cn/fund/disclose/instance_show_pdf_id.do?instanceid=<N>
      → 整份原生文本 PDF（application/pdf）

**核心约束（2026-12-30 拍板）：PDF 绝不落盘**。响应字节只在内存 `io.BytesIO`
中交给 `pdfplumber` 抽取文本、交给 `parse_periodic_report` 解析，随后全部释放；
不写 PDF 文件、不写文本缓存、不进 R2/内容寻址 blob 库。数据库
`fund_periodic_report_metrics` 中的结构化指标是唯一留存物。

字段单位与定期报告原文一致：比例 %、区间 万份、份额与金额 元/份；未披露字段
保持 `None`，不估算、不填 0。
"""

from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Optional, Tuple

import pdfplumber
import requests
from bs4 import BeautifulSoup

from app.services.adapters.em_f10_periodic_report import parse_periodic_report

SOURCE = 'csrc_eid_pdf'

_VALIDATE_URL = 'https://eid.csrc.gov.cn/fund/disclose/validate_fund.do'
_LIST_URL = 'https://eid.csrc.gov.cn/fund/disclose/fund_detail_search.do'
_PDF_URL = 'https://eid.csrc.gov.cn/fund/disclose/instance_show_pdf_id.do'
_REFERER = 'https://eid.csrc.gov.cn/fund/disclose/index.html'
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'
_TIMEOUT = 30
_PDF_LINK_RE = re.compile(r'instance_show_pdf_id\.do\?instanceid=(\d+)')
_TITLE_PERIOD_RE = re.compile(r'(\d{4})\s*(中期报告|年度报告)')
_PERIODIC_TITLE_RE = re.compile(r'(\d{4})\s*年?\s*(中期报告|年度报告)')
_DATE_RE = re.compile(r'\d{4}-\d{2}-\d{2}')

#: 份额代码在证监会索引中挂在主代码下时的显式映射（005491 兴全合宜 C → 163417 / fundId=5007）。
#: 正文含 A/C 双列，按 fund_code 幂等写入，仅索引键需要映射。
_FUND_ID_OVERRIDES: Dict[str, int] = {'005491': 5007}


def headers() -> Dict[str, str]:
    return {'User-Agent': _UA, 'Referer': _REFERER, 'Accept': '*/*'}


def normalize_notice_title(title: str) -> str:
    """把证监会索引标题「2026中期报告」归一为解析器可识别的「2026年中期报告」。"""
    cleaned = ' '.join((title or '').split())
    return _TITLE_PERIOD_RE.sub(r'\1年\2', cleaned)


def parse_notice_index(html: str) -> List[Dict[str, Any]]:
    """公告索引 HTML → 半年报/年报条目，按发布日期降序。"""
    soup = BeautifulSoup(html or '', 'html.parser')
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for link in soup.find_all('a', href=_PDF_LINK_RE):
        raw_title = ' '.join(link.get_text(' ', strip=True).split())
        title = normalize_notice_title(raw_title)
        if not _PERIODIC_TITLE_RE.search(title):
            continue
        m = _PDF_LINK_RE.search(link.get('href') or '')
        if m is None:
            continue
        instanceid = m.group(1)
        if instanceid in seen:
            continue
        seen.add(instanceid)
        td = link.find_parent('td')
        sibling = td.find_next_sibling('td') if td else None
        date_text = ' '.join(sibling.get_text(' ', strip=True).split()) if sibling else ''
        date_match = _DATE_RE.search(date_text)
        out.append(
            {
                'instanceid': instanceid,
                'art_code': f'CSRC{instanceid}',
                'title': title,
                'publish_date': date_match.group(0) if date_match else '',
            }
        )
    return sorted(out, key=lambda item: (item['publish_date'], item['instanceid']), reverse=True)


def resolve_fund_id(session: requests.Session, fund_code: str) -> Optional[int]:
    """基金代码 → 证监会 fundId；未收录或映射失败返回 `None`。"""
    if fund_code in _FUND_ID_OVERRIDES:
        return _FUND_ID_OVERRIDES[fund_code]
    resp = session.post(_VALIDATE_URL, data={'cFundCode': fund_code}, headers=headers(), timeout=_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get('isSuccess'):
        return None
    raw = payload.get('fundId')
    return int(raw) if raw is not None else None


def fetch_notice_index(session: requests.Session, fund_id: int) -> List[Dict[str, Any]]:
    resp = session.get(_LIST_URL, params={'cFundCode': fund_id}, headers=headers(), timeout=_TIMEOUT)
    resp.raise_for_status()
    return parse_notice_index(resp.text)


def extract_text_from_pdf_bytes(raw: bytes) -> Optional[str]:
    """内存 PDF 字节 → 抽取文本；非 PDF 或无文本层返回 `None`。**不写任何文件**。"""
    if not raw or not raw.startswith(b'%PDF'):
        return None
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            parts = [(page.extract_text() or '') for page in pdf.pages]
    except Exception:  # noqa: BLE001 - 损坏 PDF / pdfminer 解析异常一律视为取数失败
        return None
    text = '\n'.join(parts).strip()
    return text or None


def fetch_report_row(
    session: requests.Session, notice: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """一份公告 → `(解析行, 错误原因)`；任一步失败均不落盘、不返回半截行。"""
    instanceid = str(notice.get('instanceid') or '')
    if not instanceid.isdigit():
        return None, 'invalid_instanceid'
    resp = session.get(_PDF_URL, params={'instanceid': instanceid}, headers=headers(), timeout=_TIMEOUT)
    resp.raise_for_status()
    text = extract_text_from_pdf_bytes(resp.content)
    if text is None:
        return None, 'empty_or_invalid_pdf'
    row = parse_periodic_report(text, notice.get('title') or '', notice.get('art_code') or f'CSRC{instanceid}')
    if row is None:
        return None, 'parse_failed'
    return row, None


def fetch_fund_reports(
    session: requests.Session, fund_code: str, *, max_reports: int = 2
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """单只基金最新 N 期报告 → `(解析行列表, 诊断信息列表)`。"""
    errors: List[str] = []
    try:
        fund_id = resolve_fund_id(session, fund_code)
    except Exception as exc:  # noqa: BLE001 - 单只失败不拖垮整批
        return [], [f'validate_error:{type(exc).__name__}']
    if fund_id is None:
        return [], ['not_indexed']
    try:
        notices = fetch_notice_index(session, fund_id)
    except Exception as exc:  # noqa: BLE001
        return [], [f'index_error:{type(exc).__name__}']
    if not notices:
        return [], ['no_periodic_notice']
    rows: List[Dict[str, Any]] = []
    for notice in notices[: max(0, max_reports)]:
        try:
            row, err = fetch_report_row(session, notice)
        except Exception as exc:  # noqa: BLE001
            errors.append(f'{notice["instanceid"]}:{type(exc).__name__}')
            continue
        if err is not None:
            errors.append(f'{notice["instanceid"]}:{err}')
            continue
        rows.append(row)
    return rows, errors


__all__ = [
    'SOURCE',
    'extract_text_from_pdf_bytes',
    'fetch_fund_reports',
    'fetch_notice_index',
    'fetch_report_row',
    'normalize_notice_title',
    'parse_notice_index',
    'resolve_fund_id',
]
