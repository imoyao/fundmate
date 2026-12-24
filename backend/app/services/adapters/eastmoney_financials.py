# -*- coding: utf-8 -*-
"""东财 datacenter 财务三表（按需抓、不落库）：#1946 财报红旗的取数层。

## 为什么不用万得 MCP 兜底

东财 datacenter-web 对**零鉴权**开放（本机 2026-12-23 实测），一次请求就能拿到
全历史报告期的三张表；Wind MCP 需要用户自己配 Token 且按自然语言问句取数、字段
形态不稳。本模块因此是**默认通道**，且与 ``etf_compare`` / ``stock_valuation_service``
同款纪律：**按需抓 + TTL 缓存 + 不落库 + 可降级**（用户打开股票详情页才打外部源，
缓存内零外部请求）。

## 边界（数据合规）

- **目标池 = 用户触达范围**（持仓穿透重仓股 ∪ 自选 A 股），由调用方给出代码，
  本模块**不做任何全市场扫描**（``conventions.md`` §16.2）；
- 不落库、不建表、不新增 job：财务报表随报告期变动，且尚无历史序列消费方；
- **字段缺失即 None**，不用 0 兜底（银行 / 保险没有 `INVENTORY` / `XSMLL`，
  把它们当 0 会被红旗判成「存货异常」）；
- 上游报「返回数据为空」是**合法空结果**（该票没有三表），不抛错。

## 上游字段（实测，2026-12-23）

| 表 | reportName | 本题关心的列 |
|---|---|---|
| 主要指标 | ``RPT_F10_FINANCE_MAINFINADATA`` | ``TOTALOPERATEREVE`` / ``TOTALOPERATEREVETZ`` / ``PARENTNETPROFIT`` / ``PARENTNETPROFITTZ`` / ``KCFJCXSYJLR`` / ``ROEJQ`` / ``XSMLL`` / ``NCO_NETPROFIT`` |
| 资产负债表 | ``RPT_F10_FINANCE_GBALANCE`` | ``GOODWILL`` / ``TOTAL_PARENT_EQUITY`` / ``ACCOUNTS_RECE`` / ``ACCOUNTS_RECE_YOY`` / ``INVENTORY`` / ``INVENTORY_YOY`` / ``OPINION_TYPE`` |
| 现金流量表 | ``RPT_F10_FINANCE_GCASHFLOW`` | ``NETCASH_OPERATE`` / ``CONSTRUCT_LONG_ASSET`` |

⚠️ ``pageSize >= 50`` 时上游会回 ``服务器繁忙``（本机实测 100/200/500 全部失败，
10~50 正常）。故固定 ``pageSize=12``（足够覆盖 3 年报告期）且**不分页**。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import requests
from loguru import logger

from app.core.constants import DEFAULT_REQUEST_TIMEOUT, USER_AGENT

_URL = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
SOURCE = 'eastmoney_datacenter_financials'

#: 每张表取的报告期条数（12 = 3 年报告期，够算连续为负与同比）
PAGE_SIZE = 12

#: 三张表 → 落库前的统一报告期键（``YYYY-MM-DD`` 截 10 位）
_TABLES = (
    ('main', 'RPT_F10_FINANCE_MAINFINADATA'),
    ('balance', 'RPT_F10_FINANCE_GBALANCE'),
    ('cashflow', 'RPT_F10_FINANCE_GCASHFLOW'),
)

#: 报告期 → 该期是「年报」的判据（只有年报有审计意见）
_ANNUAL_SUFFIX = '年报'


def _num(value: Any) -> Optional[float]:
    """上游数值 → float；None / NaN / 非数值一律 None（**不补 0**）。"""
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    # NaN 既不 > 0 也不 < 0：用自反判等拦下
    if out != out:  # noqa: PLR0124
        return None
    return out


def _report_date_of(row: Dict[str, Any]) -> Optional[str]:
    raw = str(row.get('REPORT_DATE') or '')[:10]
    return raw or None


def _to_records(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """上游行 → 统一形状（报告期 + 报告期名 + 各项数值），保持上游倒序。"""
    out: List[Dict[str, Any]] = []
    for row in rows or []:
        day = _report_date_of(row)
        if not day:
            continue
        name = str(row.get('REPORT_DATE_NAME') or '').strip()
        out.append(
            {
                'report_date': day,
                'report_name': name,
                'is_annual': name.endswith(_ANNUAL_SUFFIX),
                'revenue': _num(row.get('TOTALOPERATEREVE')),
                'revenue_yoy_pct': _num(row.get('TOTALOPERATEREVETZ')),
                'net_profit': _num(row.get('PARENTNETPROFIT')),
                'net_profit_yoy_pct': _num(row.get('PARENTNETPROFITTZ')),
                'deducted_net_profit': _num(row.get('KCFJCXSYJLR')),
                'roe_pct': _num(row.get('ROEJQ')),
                'gross_margin_pct': _num(row.get('XSMLL')),
                'nco_to_np': _num(row.get('NCO_NETPROFIT')),
                'goodwill': _num(row.get('GOODWILL')),
                'parent_equity': _num(row.get('TOTAL_PARENT_EQUITY')),
                'accounts_receivable': _num(row.get('ACCOUNTS_RECE')),
                'accounts_receivable_yoy_pct': _num(row.get('ACCOUNTS_RECE_YOY')),
                'inventory': _num(row.get('INVENTORY')),
                'inventory_yoy_pct': _num(row.get('INVENTORY_YOY')),
                'operate_cash_flow': _num(row.get('NETCASH_OPERATE')),
                'capex': _num(row.get('CONSTRUCT_LONG_ASSET')),
                'audit_opinion': (str(row.get('OPINION_TYPE')).strip() if row.get('OPINION_TYPE') else None),
            }
        )
    return out


def _fetch_table(report_name: str, secucode: str, timeout: float) -> List[Dict[str, Any]]:
    """单张表：**不重试、不分页**（见模块 docstring 的 pageSize 实测）。"""
    params = {
        'reportName': report_name,
        'columns': 'ALL',
        'pageSize': PAGE_SIZE,
        'pageNumber': 1,
        'source': 'WEB',
        'client': 'WEB',
        'sortColumns': 'REPORT_DATE',
        'sortTypes': '-1',
        'filter': f'(SECUCODE="{secucode}")',
    }
    resp = requests.get(
        _URL,
        params=params,
        timeout=timeout,
        headers={'User-Agent': USER_AGENT, 'Referer': 'https://data.eastmoney.com/'},
    )
    resp.raise_for_status()
    payload = resp.json()
    result = payload.get('result') or {}
    return list(result.get('data') or [])


def to_secucode(symbol: str) -> Optional[str]:
    """``SH600519`` / ``600519`` / ``600519.SH`` → ``600519.SH``；认不出返回 None。"""
    from app.services.adapters.wind_stock import to_wind_code

    raw = (symbol or '').strip().upper()
    if raw.startswith(('SH', 'SZ', 'BJ')) and len(raw) == 8:
        raw = raw[2:]
    return to_wind_code(raw)


def fetch_financials(symbol: str, timeout: float = DEFAULT_REQUEST_TIMEOUT) -> Dict[str, Any]:
    """取一只票的三表（合并成一个列表，按 report_date 倒序）。

    返回 ``{'secucode': ..., 'records': [...], 'available': bool, 'reason': str|None}``。

    合并口径：三张表按 ``report_date`` 内连接——任一表缺该期（银行没有 ``INVENTORY``
    那类是**字段 None**、不是**行缺失**）就只保留有行的那期并把缺失字段留 None；
    行缺失（如银行没有现金流量表）不会让整块失败，只让相关红旗变「数据不足」。
    """
    secucode = to_secucode(symbol)
    if not secucode:
        return {'secucode': None, 'records': [], 'available': False, 'reason': '无法识别的 A 股代码'}
    merged: Dict[str, Dict[str, Any]] = {}
    reason: Optional[str] = None
    for key, report_name in _TABLES:
        try:
            rows = _fetch_table(report_name, secucode, timeout)
        except Exception as exc:  # noqa: BLE001 - 单表失败不炸整块
            logger.warning(f'[#1946] 东财 {report_name} 取数失败 secucode={secucode}: {type(exc).__name__}')
            reason = reason or '财务数据源暂时不可用'
            continue
        for rec in _to_records(rows):
            day = rec['report_date']
            target = merged.setdefault(day, {'report_date': day, 'report_name': rec['report_name']})
            target['report_name'] = target.get('report_name') or rec['report_name']
            target['is_annual'] = bool(rec['is_annual'])
            for field, value in rec.items():
                if field in ('report_date', 'report_name', 'is_annual'):
                    continue
                if value is not None:
                    target[field] = value
            # 审计意见只在年报有；带上年报标记供红旗判断「非标」
    records = sorted(merged.values(), key=lambda r: r['report_date'], reverse=True)
    if not records and reason is None:
        reason = '该标的暂无财务披露数据'
    return {
        'secucode': secucode,
        'records': records,
        'available': bool(records),
        'reason': None if records else reason,
    }


__all__ = ['PAGE_SIZE', 'SOURCE', 'fetch_financials', 'to_secucode']
