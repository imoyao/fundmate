# -*- coding: utf-8 -*-
"""基金定期报告持有人结构与利润表（天天基金 F10 `cyrjg` / `lrfpb`）取数 + 解析（#4181）。

与 `em_f10_scale.py` 同一纪律：**取数与解析分离**。上游返回的是 JS 变量里包一段 HTML
表格，解析规则最容易在改版时静默错位；纯函数才能用固定夹具钉住列序与单位。

    FundArchivesDatas.aspx?type=cyrjg&code=<6位码>
      → 公告日期 / 机构持有比例 / 个人持有比例 / 内部持有比例 / 总份额（亿份）
    FundArchivesDatas.aspx?type=lrfpb&code=<6位码>&showtype=1&year=<年份>
      → 表头是报告期列，行是利润表科目（金额单位：元）

`cyrjg` 一次请求给全史；`lrfpb` 按年份给 4 个半年报/年报期，调用方按需要取最近若干年。
**按表头/科目文案匹配，不按列序号猜**：上游新增列或调整顺序时要么忽略、要么返回空，
绝不把「交易费用」读成「托管费」。
"""

import re
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

_F10_URL = 'https://fundf10.eastmoney.com/FundArchivesDatas.aspx'
_F10_REFERER = 'https://fundf10.eastmoney.com/{page}_{code}.html'
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
_TIMEOUT = 15

_HOLDER_HEADER_MAP = {
    '公告日期': 'report_date',
    '机构持有比例': 'institution_ratio',
    '个人持有比例': 'retail_ratio',
    '内部持有比例': 'employee_holding_ratio',
    '总份额（亿份）': 'total_shares_yi',
}
#: 利润表科目（去掉中文括号说明后的精确文案）→ 字段
_PROFIT_LABEL_MAP = {
    '一、收入': 'total_income',
    '2.投资收益': 'investment_income',
    '3.公允价值变动收益': 'fair_value_change',
    '减：二、费用': 'total_expenses',
    '1.管理人报酬': 'management_fee',
    '2.托管费': 'custody_fee',
    '3.销售服务费': 'sales_service_fee',
    '4.交易费用': 'trading_fee',
    '三、利润总额': 'total_profit',
    '减：所得税费用': 'income_tax',
    '四、净利润': 'net_profit',
}

_ROW_RE = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S)
_CELL_RE = re.compile(r'<t[dh][^>]*>(.*?)</t[dh]>', re.S)
_TAG_RE = re.compile(r'<[^>]+>')
_PAREN_RE = re.compile(r'[（(][^）)]*[）)]')
_DATE_RE = re.compile(r'\d{4}-\d{2}-\d{2}')


def _text(html: str) -> str:
    return _TAG_RE.sub('', html).replace('&nbsp;', ' ').replace('\n', ' ').strip()


def _number(raw: str) -> Optional[float]:
    cleaned = raw.replace('%', '').replace(',', '').strip()
    if not cleaned or cleaned in ('--', '-', '—', '---'):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _content_html(text: str, next_key: str) -> str:
    """从 `var apidata={ content:"...",summary:"..." }` 取出表格 HTML。"""
    match = re.search(r'content:"(.*?)",' + next_key + r':', text or '', re.S)
    if not match:
        return ''
    return match.group(1).replace('\\"', '"').replace('\\n', '\n')


def _rows(text: str) -> List[List[str]]:
    return [[_text(c) for c in _CELL_RE.findall(row)] for row in _ROW_RE.findall(text or '') if _CELL_RE.search(row)]


def parse_holder_structure(text: str) -> List[Dict[str, Any]]:
    """F10 `cyrjg` 响应 → 按公告日期降序的持有人结构行。表头不认则空列表。"""
    rows = _rows(_content_html(text, 'summary'))
    if not rows:
        return []
    header: Dict[int, str] = {}
    for idx, name in enumerate(rows[0]):
        key = _HOLDER_HEADER_MAP.get(name)
        if key:
            header[idx] = key
    if 'report_date' not in header.values():
        logger.warning(f'F10 cyrjg 表头无法识别（可能已改版）：{rows[0]}')
        return []
    out: List[Dict[str, Any]] = []
    for cells in rows[1:]:
        item: Dict[str, Any] = {}
        for idx, key in header.items():
            if idx < len(cells):
                item[key] = cells[idx] if key == 'report_date' else _number(cells[idx])
        date = (item.get('report_date') or '').strip()
        if not _DATE_RE.fullmatch(date):
            continue
        item['report_date'] = date
        out.append(item)
    return out


def parse_profit_statement(text: str) -> List[Dict[str, Any]]:
    """F10 `lrfpb` 响应 → 每个报告期一行（金额单位：元）。科目不认则空列表。"""
    rows = _rows(_content_html(text, 'arryear'))
    if not rows:
        return []
    periods = [c for c in rows[0] if _DATE_RE.fullmatch(c)]
    if not periods:
        logger.warning(f'F10 lrfpb 报告期表头无法识别（可能已改版）：{rows[0]}')
        return []
    by_period: Dict[str, Dict[str, Any]] = {
        p: {'report_date': p, **{field: None for field in _PROFIT_LABEL_MAP.values()}} for p in periods
    }
    for cells in rows[1:]:
        if len(cells) < 2:
            continue
        label = _PAREN_RE.sub('', cells[0]).strip()
        field = _PROFIT_LABEL_MAP.get(label)
        if not field:
            continue
        for idx, period in enumerate(periods, start=1):
            if idx < len(cells):
                by_period[period][field] = _number(cells[idx])
    return [by_period[p] for p in periods]


def _get(params: Dict[str, Any], page: str, code: str, timeout: int) -> str:
    try:
        resp = requests.get(
            _F10_URL,
            params=params,
            headers={'User-Agent': _UA, 'Referer': _F10_REFERER.format(page=page, code=code)},
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.text
    except Exception as e:  # noqa: BLE001 - 单只失败由调用方计数，不打断整批
        logger.warning(f'F10 {params.get("type")} 取数失败 {code}: {e}')
        return ''


def fetch_holder_structure(code: str, timeout: int = _TIMEOUT) -> List[Dict[str, Any]]:
    """取单只基金持有人结构全史；失败或无数据返回 `[]`。"""
    return parse_holder_structure(_get({'type': 'cyrjg', 'code': code}, 'cyrjg', code, timeout))


def fetch_profit_statement(code: str, year: int, timeout: int = _TIMEOUT) -> List[Dict[str, Any]]:
    """取单只基金指定年份的利润表；失败或无数据返回 `[]`。"""
    return parse_profit_statement(
        _get({'type': 'lrfpb', 'code': code, 'showtype': 1, 'year': year}, 'lrfpb', code, timeout)
    )


class HolderProfitAdapter:
    """把 F10 `cyrjg` / `lrfpb` 包成 SyncJob 认的「数据源」形状（同 `ScaleHistoryAdapter`）。"""

    #: 上游页面结构版本：改动解析假设时必须 +1
    PAGE_FORMAT = 'f10-cyrjg-lrfpb-v1'

    def get_name(self) -> str:
        return 'tiantian_f10'

    def get_version(self) -> str:
        return self.PAGE_FORMAT

    @staticmethod
    def fetch_holder_structure(code: str) -> List[Dict[str, Any]]:
        return fetch_holder_structure(code)

    @staticmethod
    def fetch_profit_statement(code: str, year: int) -> List[Dict[str, Any]]:
        return fetch_profit_statement(code, year)


__all__ = [
    'HolderProfitAdapter',
    'fetch_holder_structure',
    'fetch_profit_statement',
    'parse_holder_structure',
    'parse_profit_statement',
]
