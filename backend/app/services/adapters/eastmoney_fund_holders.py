# -*- coding: utf-8 -*-
"""东财「个股 → 持股基金」适配器（#2504 · 设计 §3.8 层 4 新增数据源）。

数据源：东方财富数据中心「主力数据 / 基金持仓明细」
（`RPT_MAINDATA_MAIN_POSITIONDETAILS`，`datacenter-web.eastmoney.com/api/data/v1/get`）。
**2026-12-26 实测**（backend/invest.db 同机网络）：

- 按 `SECURITY_CODE` + `REPORT_DATE` + `ORG_TYPE_CODE="1"`（基金）过滤、按 `HOLD_MARKET_CAP` 降序，
  一次返回该股**全部持股基金**（2026-06-30 贵州茅台 1697 只基金；2026-09-30 季报口径亦有数据）；
- akshare 的 `stock_report_fund_hold` 是「股票维度汇总（持有基金家数）」且日期拼接有 bug（会发出
  `date=2026--0-9-30` 报 `TypeError`）；`stock_report_fund_hold_detail` 只按**基金代码**查——
  两者都不是「个股 → 基金清单」，故直接走东财 datacenter 接口（请求形态与 akshare 同源）。

设计取舍（L4「按需取 + 缓存 + 可降级」）：

- **只取前 N 只**（按持股市值降序，`pageSize=limit`，一次请求）——贵州茅台有 1697 只基金在持，
  全部铺进 `channel_links` 既无展示价值也撑爆详情页；前 20 已覆盖主要持有人；
- **报告期不猜**：按季末日期倒序逐个试，取第一个有数据的报告期（最多试 `MAX_PERIOD_ATTEMPTS` 期）；
- **失败返回 None**（不是空列表）：调用方据此与「确实无人持有」区分，避免把拿不到写成「没有」。
"""

from __future__ import annotations

import threading
from datetime import date
from typing import Dict, List, Optional

import requests
from loguru import logger

_DATACENTER_URL = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
_REPORT_NAME = 'RPT_MAINDATA_MAIN_POSITIONDETAILS'
_ORG_TYPE_FUND = '1'  # ORG_TYPE_CODE="1" = 基金（实测 1697 只 vs 含股东的 1721 只）
_DEFAULT_TIMEOUT = 6
_DEFAULT_LIMIT = 20
#: 倒序试几期季末报告期（披露滞后通常 1~2 期）
MAX_PERIOD_ATTEMPTS = 4

_session: Optional[requests.Session] = None
_session_lock = threading.Lock()


def _get_session() -> requests.Session:
    """模块级 Session（惰性建 + 双检锁）；连接复用对详情页按需取数很关键。"""
    global _session
    if _session is None:
        with _session_lock:
            if _session is None:
                # requests_patch（app 启动时安装）会给 Session 挂重试适配器与东财友好头
                _session = requests.Session()
    return _session


def _quarter_ends(today: Optional[date] = None, count: int = MAX_PERIOD_ATTEMPTS) -> List[str]:
    """从 today 起**倒序**的 count 个季末日期（YYYY-MM-DD，含当期未结束的季末不算）。"""
    today = today or date.today()
    ends = [(3, 31), (6, 30), (9, 30), (12, 31)]
    out: List[str] = []
    year = today.year
    while len(out) < count:
        for month, day in reversed(ends):
            d = date(year, month, day)
            if d < today:
                out.append(d.isoformat())
                if len(out) == count:
                    break
        year -= 1
    return out


def _parse_holder(item: dict) -> Optional[Dict[str, object]]:
    """一条东财记录 → `{fund_code, fund_name, ratio, market_value}`；非 6 位基金代码丢弃。"""
    code = str(item.get('HOLDER_CODE') or '').strip()
    name = str(item.get('HOLDER_NAME') or '').strip()
    if not code.isdigit() or len(code) != 6 or not name:
        return None
    ratio = item.get('NETASSET_RATIO')
    market_value = item.get('HOLD_MARKET_CAP')
    return {
        'fund_code': code,
        'fund_name': name,
        'ratio': ratio if isinstance(ratio, (int, float)) else None,
        'market_value': market_value if isinstance(market_value, (int, float)) else None,
    }


def _fetch_one_period(stock_code: str, report_date: str, limit: int, timeout: int) -> Optional[List[dict]]:
    """查一期报告期；网络/解析失败返回 None，查到（哪怕 0 条）返回列表。"""
    params = {
        'sortColumns': 'HOLD_MARKET_CAP',
        'sortTypes': '-1',
        'pageSize': str(limit),
        'pageNumber': '1',
        'reportName': _REPORT_NAME,
        'columns': 'ALL',
        'quoteColumns': '',
        'filter': f'(SECURITY_CODE="{stock_code}")(REPORT_DATE=\'{report_date}\')(ORG_TYPE_CODE="{_ORG_TYPE_FUND}")',
        'source': 'WEB',
        'client': 'WEB',
    }
    try:
        session = _get_session()
        with _session_lock:  # Session 非线程安全，请求期间独占
            resp = session.get(_DATACENTER_URL, params=params, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as e:  # noqa: BLE001 - 上游失败交由调用方降级
        logger.warning(f'东财个股持股基金取数失败（{stock_code} / {report_date}）: {e}')
        return None
    result = payload.get('result') if isinstance(payload, dict) else None
    if not result:
        # 该报告期无记录（success=true 但 result 为 null）——不是失败，换上一期再试
        return []
    data = result.get('data') or []
    return data if isinstance(data, list) else []


def fetch_stock_fund_holders(
    stock_code: str,
    report_date: Optional[str] = None,
    limit: int = _DEFAULT_LIMIT,
    timeout: int = _DEFAULT_TIMEOUT,
) -> Optional[Dict[str, object]]:
    """查一只股票的持股基金（按持股市值降序前 `limit` 只）。

    Args:
        stock_code: 6 位 A 股代码（5 位港股/其他非 A 股直接返回 None——该接口按 A 股口径）。
        report_date: 指定报告期（YYYY-MM-DD）；缺省按季末倒序自动发现最近有数据的一期。
        limit: 最多返回多少只基金（一次请求，不做翻页）。
        timeout: 单次请求超时（秒）。

    Returns:
        ``{'report_date': 'YYYY-MM-DD', 'holders': [{fund_code, fund_name, ratio, market_value}, ...]}``；
        **上游失败返回 None**；最近几期都查不到数据时返回 ``{'report_date': None, 'holders': []}``。
    """
    code = str(stock_code or '').strip()
    if not code.isdigit() or len(code) != 6:
        return None
    periods = [report_date] if report_date else _quarter_ends()
    had_failure = False
    for period in periods[:MAX_PERIOD_ATTEMPTS]:
        raw = _fetch_one_period(code, period, limit, timeout)
        if raw is None:
            had_failure = True
            continue
        if not raw:
            continue
        holders = [h for h in (_parse_holder(item) for item in raw) if h is not None]
        if holders:
            stock_name = str(raw[0].get('SECURITY_NAME_ABBR') or '').strip() or None
            return {'report_date': period, 'stock_name': stock_name, 'holders': holders}
    if had_failure:
        return None
    return {'report_date': None, 'holders': []}
